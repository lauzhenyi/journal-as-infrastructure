#!/usr/bin/env Rscript
# Separate changes in cohorts, topic trends, and the timing of the exposure.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(3)
setDTthreads(3)
directory <- "revision/analysis/claim_audit"
base <- "results/direct_outcome_gap"
d <- as.data.table(read_parquet(file.path(base, "temporal_coordination_topic_year.parquet")))
changes <- as.data.table(read_parquet(file.path(base, "cjr_first_difference_transitions.parquet")))
exposure <- "is_cross_journal:log_eff_j"
controls <- paste("is_cross_journal:log_cell_n + is_cross_journal:top1_journal_share",
                  "+ is_cross_journal:oa_share + is_cross_journal:mean_log_authors + is_cross_journal:mean_log_sjr")
fixed_effects <- "panel_id + topic_id^pair_type + field_year_id^pair_type"
fit <- function(x, regressors = exposure) {
  formula <- as.formula(paste("tie_count ~", regressors, "+", controls, "|", fixed_effects))
  fepois(formula, data = x, offset = ~log(possible_pairs), vcov = ~topic_id, fixef.rm = "perfect_fit", notes = FALSE)
}
record <- function(model, u, label, term = exposure) {
  b <- coef(model)[[term]]
  s <- se(model)[[term]]
  effects <- 100 * expm1(log(2) * (b + c(0, -1.96, 1.96) * s))
  stopifnot(!isFALSE(model$convStatus), all(is.finite(effects)))
  data.table(universe = u, specification = label, term, coefficient = b, standard_error = s,
             effect_percent = effects[1], confidence_low = effects[2], confidence_high = effects[3],
             observations = nobs(model))
}
results <- list()
for (u in unique(d$universe)) {
  x <- d[universe == u]
  for (y in 2018:2023) {
    results[[length(results) + 1L]] <- record(fit(x[publication_year <= y]), u, paste("Last focal cohort", y))
  }
  exposure_data <- unique(x[, .(analytic_field, publication_year, topic_id, log_eff_j)])
  common <- x
  for (h in c(1, 3, 4, 5)) {
    lead <- copy(exposure_data)
    lead[, publication_year := publication_year - h]
    setnames(lead, "log_eff_j", paste0("lead_", h))
    common <- merge(common, lead, by = c("analytic_field", "publication_year", "topic_id"))
  }
  base_model <- fit(common)
  common <- common[obs(base_model)]
  for (h in c(1, 3, 4, 5)) {
    term <- paste0("is_cross_journal:lead_", h)
    model <- fit(common, paste(exposure, "+", term))
    stopifnot(nobs(model) == nrow(common))
    results[[length(results) + 1L]] <- record(model, u, paste("Shared cohort support, joint lead", h))
    results[[length(results) + 1L]] <- record(model, u, paste("Shared cohort support, joint lead", h), term)
  }
  z <- changes[universe == u & tie_count_cross > 0 & tie_count_within > 0 &
                 lag_tie_count_cross > 0 & lag_tie_count_within > 0]
  z[, `:=`(
    delta_log_cjr = log(tie_count_cross / possible_pairs_cross) - log(tie_count_within / possible_pairs_within) -
      log(lag_tie_count_cross / lag_possible_pairs_cross) + log(lag_tie_count_within / lag_possible_pairs_within),
    precision_weight = 1 / (1 / tie_count_cross + 1 / tie_count_within +
                              1 / lag_tie_count_cross + 1 / lag_tie_count_within)
  )]
  formula <- delta_log_cjr ~ delta_log_eff_j + delta_log_cell_n + delta_top1_journal_share +
    delta_oa_share + delta_mean_log_authors + delta_mean_log_sjr | field_transition_id
  trend_formula <- as.formula(paste(deparse1(formula), "+ topic_id"))
  model <- feols(trend_formula, data = z,
                 weights = ~precision_weight, vcov = ~topic_id, notes = FALSE)
  common <- z[obs(model)]
  for (w in c(FALSE, TRUE)) {
    for (trend in c(FALSE, TRUE)) {
      f <- if (trend) trend_formula else formula
      model <- feols(f, data = common, weights = if (w) ~precision_weight else NULL,
                     vcov = ~topic_id, notes = FALSE)
      stopifnot(nobs(model) == nrow(common))
      label <- paste("Annual differences on common support", if (w) "weighted" else "unweighted",
                     if (trend) "with topic trends" else "without topic trends")
      results[[length(results) + 1L]] <- record(model, u, label, "delta_log_eff_j")
    }
  }
}
fwrite(rbindlist(results), file.path(directory, "timing_common_samples.csv"))
