#!/usr/bin/env Rscript
# Test whether the topic-year EffJ association varies across the six fields.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(3)
d <- as.data.table(read_parquet("results/direct_outcome_gap/temporal_coordination_topic_year.parquet"))
d[, cross_log_eff_j := is_cross_journal * log_eff_j]
d[, panel_id := paste(analytic_field, publication_year, topic_id)]
fields <- sort(unique(d$analytic_field))
controls <- c("log_cell_n", "top1_journal_share", "oa_share", "mean_log_authors", "mean_log_sjr")
for (name in controls) {
  d[, (paste0("cross_", name)) := is_cross_journal * get(name)]
}
interactions <- paste0("i(analytic_field, cross_", controls, ")", collapse = " + ")
formula <- as.formula(paste("tie_count ~ i(analytic_field, cross_log_eff_j) +",
                           interactions, "| panel_id + topic_id^pair_type + field_year_id^pair_type"))
results <- list()
for (u in unique(d$universe)) {
  x <- d[universe == u]
  model <- fepois(formula, x, offset = ~log(possible_pairs), vcov = ~topic_id,
                  fixef.rm = "perfect_fit", notes = FALSE)
  term <- paste0("analytic_field::", fields, ":cross_log_eff_j")
  coefficients <- coef(model)[term]
  errors <- se(model)[term]
  difference <- cbind(-1, diag(length(fields) - 1L))
  b <- difference %*% coefficients
  covariance <- difference %*% vcov(model)[term, term] %*% t(difference)
  statistic <- drop(t(b) %*% solve(covariance, b))
  p_value <- pchisq(statistic, df = nrow(difference), lower.tail = FALSE)
  stopifnot(!isFALSE(model$convStatus), all(is.finite(coefficients)), is.finite(p_value))
  results[[length(results) + 1L]] <- data.table(
    universe = u, field = fields, effect_percent = 100 * expm1(log(2) * coefficients),
    confidence_low = 100 * expm1(log(2) * (coefficients - 1.96 * errors)),
    confidence_high = 100 * expm1(log(2) * (coefficients + 1.96 * errors)),
    p_equal_field_slopes = p_value, observations = nobs(model)
  )
}
fwrite(rbindlist(results), "revision/analysis/claim_audit/field_heterogeneity.csv")
