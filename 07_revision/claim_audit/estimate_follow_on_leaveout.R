#!/usr/bin/env Rscript
# Compare focal-year, follow-on-year, and leave-out follow-on-year exposures on identical families.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(4)
setDTthreads(4)
directory <- "revision/analysis/claim_audit"
data_directory <- "revision/analysis/data"
f <- as.data.table(read_parquet(file.path(data_directory, "family_timing.parquet"),
                              col_select = all_of(c("universe", "focal_work_id", "analytic_field", "publication_year",
                                "topic_id", "log_eff_j", "cell_n", "top1_journal_share", "oa_share", "mean_log_authors",
                                "mean_log_sjr", "within_possible_pairs", "cross_possible_pairs", "within_ties",
                                "cross_ties", "member_count"))))
f <- f[universe == "full" & within_possible_pairs > 0 & cross_possible_pairs > 0]
leaveout <- as.data.table(read_parquet(file.path(directory, "follow_on_leaveout.parquet")))
original <- as.data.table(read_parquet(file.path(data_directory, "followon_timing.parquet")))
original <- original[universe == "full", .(focal_work_id, followon_log_eff_j, original_exposure_observed = exposure_observed)]
x <- merge(merge(f, leaveout, by = "focal_work_id"), original, by = "focal_work_id")
stopifnot(all(x$exposure_observed == x$original_exposure_observed),
          max(abs(x$original_followon_log_eff_j - x$followon_log_eff_j)) < 1e-9)
focal_topic <- as.data.table(read_parquet(file.path(directory, "follow_on_focal_topic.parquet")))
x <- merge(x, focal_topic, by = "focal_work_id")
x <- x[exposure_observed == member_count & leaveout_observed == member_count &
         focal_topic_exposure_observed == member_count]
d <- melt(x, measure.vars = list(c("within_ties", "cross_ties"), c("within_possible_pairs", "cross_possible_pairs")),
          variable.name = "pair_type", value.name = c("tie_count", "possible_pairs"))
d[, `:=`(field_year_id = paste(analytic_field, publication_year), log_cell_n = log(cell_n),
         is_cross_journal = as.integer(pair_type) - 1L)]
formula <- tie_count ~ is_cross_journal:exposure + is_cross_journal:log_cell_n +
  is_cross_journal:top1_journal_share + is_cross_journal:oa_share +
  is_cross_journal:mean_log_authors + is_cross_journal:mean_log_sjr |
  focal_work_id + topic_id^pair_type + field_year_id^pair_type
results <- lapply(c("log_eff_j", "focal_topic_followon_year_log_eff_j", "followon_log_eff_j", "leaveout_followon_log_eff_j"), function(label) {
  d[, exposure := get(label)]
  model <- fepois(formula, d, offset = ~log(possible_pairs), vcov = ~topic_id,
                  fixef.rm = "perfect_fit", notes = FALSE)
  b <- coef(model)[["is_cross_journal:exposure"]]
  s <- se(model)[["is_cross_journal:exposure"]]
  effects <- 100 * expm1(log(2) * (b + c(0, -1.96, 1.96) * s))
  stopifnot(!isFALSE(model$convStatus), all(is.finite(effects)))
  data.table(exposure = label, effect_percent = effects[1], confidence_low = effects[2],
             confidence_high = effects[3], observations = nobs(model))
})
results <- rbindlist(results)
stopifnot(uniqueN(results$observations) == 1L)
fwrite(results, file.path(directory, "follow_on_timing_and_topic.csv"))
