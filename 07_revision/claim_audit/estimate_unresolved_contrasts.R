#!/usr/bin/env Rscript
# Compare temporal slopes and later cross-journal uptake on common scales.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(4)
setDTthreads(4)
directory <- "revision/analysis/claim_audit"
base <- "results/direct_outcome_gap"
d <- as.data.table(read_parquet(file.path(base, "temporal_coordination_topic_year.parquet")))
controls <- c("log_cell_n", "top1_journal_share", "oa_share", "mean_log_authors", "mean_log_sjr")
contrasts <- function(m, weights, multiplier = log(2)) {
  b <- sum(coef(m)[names(weights)] * weights)
  v <- vcov(m)[names(weights), names(weights), drop = FALSE]
  s <- sqrt(drop(weights %*% v %*% weights))
  e <- 100 * expm1(multiplier * (b + c(0, -1.96, 1.96) * s))
  stopifnot(!isFALSE(m$convStatus), all(is.finite(e)))
  data.table(coefficient = b, standard_error = s, effect_percent = e[1], confidence_low = e[2],
             confidence_high = e[3], p_value = 2 * pnorm(-abs(b / s)), observations = nobs(m))
}
timing <- list()
for (u in unique(d$universe)) {
  x <- d[universe == u]
  ex <- unique(x[, .(analytic_field, publication_year, topic_id, log_eff_j)])
  years <- c(1, 3, 4, 5)
  for (h in years) {
    lead <- copy(ex)[, publication_year := publication_year - h]
    setnames(lead, "log_eff_j", paste0("lead_", h))
    x <- merge(x, lead, by = c("analytic_field", "publication_year", "topic_id"))
  }
  lead_terms <- paste0("lead_", years)
  vars <- c("log_eff_j", lead_terms, controls)
  for (v in vars) x[, (paste0("cross_", v)) := is_cross_journal * get(v)]
  formula <- as.formula(paste("tie_count ~", paste0("cross_", vars, collapse = " + "),
                              "| panel_id + topic_id^pair_type + field_year_id^pair_type"))
  m <- fepois(formula, x, offset = ~log(possible_pairs), vcov = ~topic_id, fixef.rm = "perfect_fit", notes = FALSE)
  for (h in years) {
    term <- paste0("cross_lead_", h)
    timing <- c(timing, list(cbind(universe = u, contrast = paste0("Lead t+", h),
                                  contrasts(m, setNames(1, term)))))
    if (h > 1L) {
      timing <- c(timing, list(cbind(universe = u, contrast = paste0("Lead t+1 relative to t+", h),
                                    contrasts(m, setNames(c(1, -1), c("cross_lead_1", term))))))
    }
  }
}
fwrite(rbindlist(timing), file.path(directory, "placebo_lead_contrasts.csv"))

d <- as.data.table(read_parquet("results/cumulative_handoff/cumulative_handoff_subfield_panel.parquet"))
d[, cross_early_gap := is_cross * early_coordination_gap]
fields <- sort(unique(d$analytic_field))
formula <- late_citers_with_handoff ~ i(analytic_field, cross_early_gap) +
  i(analytic_field, log_early_options_per_late_citer) | topic_year_id + topic_pair_id + field_year_pair_id
uptake <- list()
for (u in unique(d$universe)) {
  x <- d[universe == u]
  m <- fepois(formula, x, offset = ~log_eligible_late_citers, vcov = ~topic_id,
              fixef.rm = "singleton", notes = FALSE)
  terms <- paste0("analytic_field::", fields, ":cross_early_gap")
  difference <- cbind(-1, diag(length(fields) - 1L))
  b <- difference %*% coef(m)[terms]
  covariance <- difference %*% vcov(m)[terms, terms] %*% t(difference)
  p <- pchisq(drop(t(b) %*% solve(covariance, b)), df = nrow(difference), lower.tail = FALSE)
  for (i in seq_along(fields)) {
    uptake <- c(uptake, list(cbind(universe = u, field = fields[i], p_equal_field_slopes = p,
                                  contrasts(m, setNames(1, terms[i])))))
  }
  comparison <- c("analytic_field::physics:cross_early_gap", "analytic_field::medicine:cross_early_gap")
  uptake <- c(uptake, list(cbind(universe = u, field = "physics relative to medicine", p_equal_field_slopes = p,
                                contrasts(m, setNames(c(1, -1), comparison)))))
}
fwrite(rbindlist(uptake), file.path(directory, "later_cross_journal_field_contrasts.csv"))
