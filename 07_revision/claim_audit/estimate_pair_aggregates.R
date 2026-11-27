#!/usr/bin/env Rscript
# Compare the aggregate CJR model on the full panel and on the direct-pair opportunities.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(3)
setDTthreads(3)
directory <- "revision/analysis/claim_audit"
panel <- as.data.table(read_parquet("results/direct_outcome_gap/temporal_coordination_topic_year.parquet"))
keys <- c("universe", "analytic_field", "publication_year", "topic_id", "is_cross_journal")
pairs <- open_dataset("results/direct_outcome_gap/pair_level_boundary_pairs.parquet")
common_counts <- pairs |>
  dplyr::group_by(universe, analytic_field, publication_year = focal_publication_year,
                  topic_id = focal_topic_id, is_cross_journal = 1L - same_journal) |>
  dplyr::summarise(possible_pairs = dplyr::n(), tie_count = sum(tie_count), .groups = "drop") |>
  dplyr::collect() |>
  as.data.table()
exposure <- "is_cross_journal:log_eff_j"
controls <- paste("is_cross_journal:log_cell_n + is_cross_journal:top1_journal_share",
                  "+ is_cross_journal:oa_share + is_cross_journal:mean_log_authors + is_cross_journal:mean_log_sjr")
fit <- function(d, adjusted) {
  formula <- as.formula(paste("tie_count ~", exposure, if (adjusted) paste("+", controls) else "",
                              "| panel_id + topic_id^pair_type + field_year_id^pair_type"))
  fepois(formula, data = d, offset = ~log(possible_pairs), vcov = ~topic_id, fixef.rm = "perfect_fit", notes = FALSE)
}
results <- list()
for (u in unique(panel$universe)) {
  original <- panel[universe == u]
  matched <- merge(original, common_counts[universe == u], by = keys, suffixes = c("", "_pairs"))
  stopifnot(nrow(matched) == nrow(original[possible_pairs > 0]),
            all(matched$possible_pairs == matched$possible_pairs_pairs),
            all(matched$tie_count == matched$tie_count_pairs))
  matched <- matched[, if (.N == 2) .SD, by = panel_id]
  matched <- matched[obs(fit(copy(matched)[, `:=`(possible_pairs = possible_pairs_pairs, tie_count = tie_count_pairs)], TRUE))]
  on_pairs <- copy(matched)[, `:=`(possible_pairs = possible_pairs_pairs, tie_count = tie_count_pairs)]
  samples <- list("Full original outcomes" = original, "Original outcomes in common topic-years" = matched,
                  "Direct-pair opportunities in common topic-years" = on_pairs)
  for (label in names(samples)) {
    for (adjusted in c(FALSE, TRUE)) {
      m <- fit(samples[[label]], adjusted)
      b <- coef(m)[[exposure]]
      s <- se(m)[[exposure]]
      effects <- 100 * expm1(log(2) * (b + c(0, -1.96, 1.96) * s))
      stopifnot(!isFALSE(m$convStatus), all(is.finite(effects)))
      results[[length(results) + 1L]] <- data.table(
        universe = u, specification = label, adjusted, effect_percent = effects[1],
        confidence_low = effects[2], confidence_high = effects[3], observations = nobs(m),
        opportunities = sum(samples[[label]][obs(m), possible_pairs])
      )
    }
  }
}
fwrite(rbindlist(results), file.path(directory, "pair_aggregate_sensitivity.csv"))
