#!/usr/bin/env Rscript
# Check the later-uptake association under alternative journal-composition and author restrictions.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest); library(splines)})
setFixest_nthreads(4)
setDTthreads(4)
directory <- "revision/analysis/claim_audit"
d <- as.data.table(read_parquet("revision/analysis/data/later_family.parquet", col_select = all_of(c(
  "universe", "focal_work_id", "topic_id", "publication_year", "corresponding_author_id", "member_count",
  "cross_ties", "within_ties", "cross_possible_pairs", "within_possible_pairs",
  "eligible_late_citers", "late_citers_with_handoff", "early_member_prior_citations",
  "max_early_member_prior_citations", "log_authors", "oa_value"))))
context <- as.data.table(read_parquet(file.path(directory, "later_context.parquet")))
stopifnot(!any(context$count_mismatch), !anyDuplicated(context, by = c("universe", "focal_work_id")))
d <- merge(d, context, by = c("universe", "focal_work_id"), sort = FALSE)
d[, `:=`(
  log_early_cross_within_odds = log((cross_ties + .5) / (within_ties + .5)),
  any_early_tie = as.integer(cross_ties + within_ties > 0),
  log_early_total_ties = log1p(cross_ties + within_ties),
  log_early_opportunity_odds = log(cross_possible_pairs / within_possible_pairs),
  log_early_opportunities = log(cross_possible_pairs + within_possible_pairs),
  log_late_members = log(eligible_late_citers),
  log_early_member_prior_citations = log1p(early_member_prior_citations),
  log_max_early_member_prior_citations = log1p(max_early_member_prior_citations),
  taxonomy_year = paste(topic_id, publication_year),
  early_size = as.factor(member_count)
)]
core <- paste("late_citers_with_handoff ~ log_early_cross_within_odds + any_early_tie + log_early_total_ties",
              "+ log_early_opportunity_odds + log_early_opportunities + log_late_members",
              "+ log_early_member_prior_citations + log_max_early_member_prior_citations + log_authors + oa_value")
author <- "taxonomy_year + early_size + corresponding_author_id"
fit <- function(x, include_author = TRUE, journal_controls = "", remove = "singleton") {
  fe <- if (include_author) author else "taxonomy_year + early_size"
  fepois(as.formula(paste(core, journal_controls, "|", fe)), data = x, offset = ~log_late_members,
         vcov = ~corresponding_author_id + topic_id, fixef.rm = remove, notes = FALSE)
}
record <- function(model, u, label) {
  term <- "log_early_cross_within_odds"
  b <- coef(model)[[term]]
  s <- se(model)[[term]]
  effects <- 100 * expm1(log(2) * (b + c(0, -1.96, 1.96) * s))
  stopifnot(!isFALSE(model$convStatus), all(is.finite(effects)))
  message(u, " | ", label, " | ", round(effects[1], 3), " | N=", nobs(model))
  data.table(universe = u, specification = label, coefficient = b, standard_error = s,
             effect_percent = effects[1], confidence_low = effects[2], confidence_high = effects[3],
             observations = nobs(model))
}
results <- list()
for (u in unique(d$universe)) {
  x <- d[universe == u]
  m <- fit(x)
  retained <- x[obs(m)]
  m_controls <- fit(retained, journal_controls = paste(
    "+ ns(same_source_opportunity_share, df = 3) + ns(late_share_with_early_source, df = 3)"
  ), remove = "none")
  stopifnot(nobs(m_controls) == nrow(retained))
  fits <- list("Original author FE" = m,
               "No author FE on full sample" = fit(x, FALSE),
               "No author FE on author-FE sample" = fit(retained, FALSE, remove = "none"),
               "Author FE and early-late journal overlap" = m_controls,
               "Families with no shared early and late journal" = fit(x[same_source_opportunity_share == 0]))
  results <- c(results, lapply(names(fits), function(label) record(fits[[label]], u, label)))
  fwrite(rbindlist(results), file.path(directory, "later_uptake_sensitivity.csv"))
}
