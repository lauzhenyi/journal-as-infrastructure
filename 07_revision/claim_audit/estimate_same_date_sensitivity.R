#!/usr/bin/env Rscript
# Refit CJR after retaining same-date pairs as unlinked opportunities.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(4)
setDTthreads(4)
directory <- "revision/analysis/claim_audit"
d <- as.data.table(read_parquet("results/direct_outcome_gap/temporal_coordination_topic_year.parquet"))
counts <- fread(file.path(directory, "same_date_counts.csv"))
keys <- c("universe", "analytic_field", "publication_year", "topic_id")
d <- merge(d, counts, by = keys, all.x = TRUE)
d[, same_date := fcoalesce(fifelse(is_cross_journal == 1, same_date_cross, same_date_within), 0)]
formula <- tie_count ~ is_cross_journal:log_eff_j + is_cross_journal:log_cell_n +
  is_cross_journal:top1_journal_share + is_cross_journal:oa_share +
  is_cross_journal:mean_log_authors + is_cross_journal:mean_log_sjr |
  panel_id + topic_id^pair_type + field_year_id^pair_type
results <- list()
for (u in unique(d$universe)) {
  x <- d[universe == u]
  for (include in c(FALSE, TRUE)) {
    x[, opportunities := possible_pairs + as.integer(include) * same_date]
    model <- fepois(formula, x, offset = ~log(opportunities), vcov = ~topic_id,
                    fixef.rm = "perfect_fit", notes = FALSE)
    b <- coef(model)[["is_cross_journal:log_eff_j"]]
    s <- se(model)[["is_cross_journal:log_eff_j"]]
    effects <- 100 * expm1(log(2) * (b + c(0, -1.96, 1.96) * s))
    stopifnot(!isFALSE(model$convStatus), all(is.finite(effects)))
    results[[length(results) + 1L]] <- data.table(
      universe = u, same_date_opportunities_included = include, effect_percent = effects[1],
      confidence_low = effects[2], confidence_high = effects[3], observations = nobs(model),
      within_added = sum(x[is_cross_journal == 0, same_date]),
      cross_added = sum(x[is_cross_journal == 1, same_date])
    )
  }
}
fwrite(rbindlist(results), file.path(directory, "same_date_sensitivity.csv"))
