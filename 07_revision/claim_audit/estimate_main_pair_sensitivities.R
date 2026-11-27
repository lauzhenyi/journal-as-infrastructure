#!/usr/bin/env Rscript
# Apply the primary topic-year model to reconstructed citation opportunities.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(4)
setDTthreads(4)
directory <- "revision/analysis/claim_audit"
u <- commandArgs(TRUE)[1]
stopifnot(u %in% c("full", "scimago"))
d <- as.data.table(read_parquet("results/direct_outcome_gap/temporal_coordination_topic_year.parquet"))[universe == u]
keys <- c("analytic_field", "publication_year", "topic_id", "is_cross_journal")
d[, panel_id := paste(analytic_field, publication_year, topic_id)]
term <- "is_cross_journal:log_eff_j"
formula <- tie_count ~ is_cross_journal:log_eff_j + is_cross_journal:log_cell_n +
  is_cross_journal:top1_journal_share + is_cross_journal:oa_share +
  is_cross_journal:mean_log_authors + is_cross_journal:mean_log_sjr |
  panel_id + topic_id^pair_type + field_year_id^pair_type
fit <- function(x) {
  m <- fepois(formula, x, offset = ~log(possible_pairs), vcov = ~topic_id,
              fixef.rm = "perfect_fit", notes = FALSE)
  stopifnot(!isFALSE(m$convStatus))
  m
}
record <- function(label, b, s, n, opportunities = NA_real_) {
  e <- 100 * expm1(log(2) * (b + c(0, -1.96, 1.96) * s))
  data.table(universe = u, specification = label, coefficient = b, standard_error = s,
             effect_percent = e[1], confidence_low = e[2], confidence_high = e[3],
             p_value = 2 * pnorm(-abs(b / s)), observations = n, opportunities = opportunities)
}
summarize <- function(label, x, m = fit(x)) {
  record(label, coef(m)[[term]], se(m)[[term]], nobs(m), sum(x[obs(m), possible_pairs]))
}
result <- list(summarize("Original main topic-year model", d))
counts <- as.data.table(read_parquet(file.path(directory, paste0("main_unique_dyad_counts_", u, ".parquet"))))
dyads <- merge(d, counts, by = keys)
stopifnot(nrow(dyads) == nrow(d), all(dyads$tie_count == dyads$original_ties),
          all(dyads$possible_pairs == dyads$original_pairs))
for (method in c("weighted", "unique")) {
  x <- copy(dyads)[, `:=`(possible_pairs = get(paste0(method, "_pairs")), tie_count = get(paste0(method, "_ties")))]
  x <- x[possible_pairs > 0 & !is.na(tie_count)]
  m <- fit(x)
  result <- c(result, list(summarize(paste(method, "directed dyads"), x, m),
                           summarize(paste("Original on", method, "dyad model rows"), dyads[x[obs(m), ..keys], on = keys])))
}
strata <- as.data.table(read_parquet(file.path(directory, paste0("main_focal_strata_counts_", u, ".parquet"))))
stopifnot(!anyNA(strata$stratum))
context <- d[, !c("tie_count", "possible_pairs"), with = FALSE]
both_away <- strata[stratum == 0L & later_shares_focal_journal == 0L]
away <- merge(context, both_away, by = keys)
result <- c(result, list(summarize("Neither follow-on shares the focal journal", away)))
strata <- strata[, .(possible_pairs = sum(possible_pairs), tie_count = sum(tie_count)),
                 by = c(keys, "stratum")]
z <- merge(context, strata, by = keys)
overlap <- z[, .N, by = panel_id][N == 4, panel_id]
common <- z[panel_id %chin% overlap]
repeat {
  retained <- lapply(0:1, function(level) {
    x <- common[stratum == level]
    x[obs(fit(x)), panel_id]
  })
  next_common <- common[panel_id %chin% intersect(retained[[1]], retained[[2]])]
  if (nrow(next_common) == nrow(common)) break
  common <- next_common
}
for (scope in c("All eligible cells", "Common topic-year cells")) {
  x <- if (scope == "All eligible cells") z else common
  slope <- numeric(2)
  scores <- list()
  for (level in 0:1) {
    a <- x[stratum == level]
    m <- fit(a)
    if (scope == "Common topic-year cells") stopifnot(nobs(m) == nrow(a))
    i <- level + 1L
    slope[i] <- coef(m)[[term]]
    j <- match(term, names(coef(m)))
    scores[[i]] <- data.table(topic_id = a[obs(m), topic_id],
                              score = drop(m$scores %*% m$cov.iid[, j]))
    result <- c(result, list(summarize(paste(scope, "| earlier shares focal journal =", level), a, m)))
  }
  contrast <- rbindlist(list(copy(scores[[1]])[, score := -score], scores[[2]]))
  s <- sqrt(sum(contrast[, .(total_score = sum(score)), by = topic_id]$total_score^2))
  result <- c(result, list(record(paste(scope, "| ratio of slope multipliers, same focal journal vs different"),
                                  diff(slope), s, nrow(contrast))))
}
fwrite(rbindlist(result), file.path(directory, paste0("main_pair_sensitivities_", u, ".csv")))
