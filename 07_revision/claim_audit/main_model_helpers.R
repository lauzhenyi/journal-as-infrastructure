# Shared helpers for the second-round revision scripts in claim_audit.
# fit_main() reproduces the "context_controls" specification of
# source_code/03_main_analysis/03_02_estimate_topic_year_models.R
# (fepois, offset log possible pairs, FE panel_id + topic_id^pair_type +
# field_year_id^pair_type, five controls interacted with across-journal status,
# SE clustered by topic, singleton FE removed).
suppressPackageStartupMessages({
  library(arrow)
  library(data.table)
  library(fixest)
})
setFixest_nthreads(4)
setDTthreads(4)

prepare_panel <- function(data) {
  data <- as.data.table(data)
  data[, panel_id := as.character(panel_id)]
  data[, topic_id := as.character(topic_id)]
  data[, field_year_id := as.character(field_year_id)]
  data[, log_possible_pairs := log(possible_pairs)]
  data
}

fit_main <- function(data, exposure = "log_eff_j", label = "",
                     universe_name = "full") {
  subset_data <- data[universe == universe_name & !is.na(mean_log_sjr)]
  subset_data[, exposure_value := get(exposure)]
  model <- fepois(
    tie_count ~ is_cross_journal +
      is_cross_journal:exposure_value +
      is_cross_journal:log_cell_n +
      is_cross_journal:top1_journal_share +
      is_cross_journal:oa_share +
      is_cross_journal:mean_log_authors +
      is_cross_journal:mean_log_sjr |
      panel_id + topic_id^pair_type + field_year_id^pair_type,
    offset = ~log_possible_pairs,
    data = subset_data,
    vcov = ~topic_id,
    fixef.rm = "singleton",
    notes = FALSE
  )
  name <- grep("exposure_value", names(coef(model)), value = TRUE)
  b <- coef(model)[[name]]
  s <- se(model)[[name]]
  kept <- subset_data[obs(model)]
  effects <- 100 * (exp(log(2) * (b + c(0, -1.96, 1.96) * s)) - 1)
  data.table(
    label = label,
    universe = universe_name,
    exposure = exposure,
    coefficient = b,
    standard_error = s,
    percent_change_per_effj_doubling = effects[1],
    ci_low = effects[2],
    ci_high = effects[3],
    p_value = pvalue(model)[[name]],
    observations = nobs(model),
    subfield_years = uniqueN(kept$panel_id),
    focal_lineages = sum(kept[is_cross_journal == 0, focal_families]),
    opportunities = sum(kept$possible_pairs),
    citations = sum(kept$tie_count),
    converged = isTRUE(model$convStatus)
  )
}
