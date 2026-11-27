#!/usr/bin/env Rscript

# Compare the direct-pair CJR estimates using SJR in each paper's publication year.
script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- file.path(dirname(normalizePath(script_file)), "claim_audit")

suppressPackageStartupMessages({
  library(arrow)
  library(data.table)
  library(fixest)
  library(splines)
})
setFixest_nthreads(4)
setDTthreads(4)
arrow::set_cpu_count(4L)
source(file.path(helper_dir, "read_pair_sample.R"))

pair_path <- "results/direct_outcome_gap/pair_level_boundary_pairs.parquet"
output_path <- "revision/analysis/journal_pair_sjr_sensitivity.csv"
baseline_path <- "revision/analysis/claim_audit/pairs_primary_common_samples.csv"
sjr <- as.data.table(read_parquet("revision/analysis/data/sjr.parquet"))
stopifnot(!anyDuplicated(sjr, by = c("source_id", "year")), all(sjr$sjr > 0))

baseline <- fread(baseline_path)[universe == "full" & comparison == "Pair specification" &
                                 specification == "Original on full estimation sample"]
stopifnot(nrow(baseline) == 1L, file.mtime(baseline_path) >= file.mtime(pair_path))
reference_n <- baseline$observations

model_rhs <- paste(
  "same_journal + same_journal:log_eff_j + ns(cosine_similarity, df = 4)",
  "+ bibliographic_coupling_cosine + shared_topic_jaccard",
  "+ author_overlap + institution_overlap + country_overlap + ns(log_date_distance, df = 3)"
)
fit <- function(data, additional_rhs = "") {
  formula <- as.formula(paste("tie_count ~", model_rhs, additional_rhs, "| focal_work_id + later_year"))
  model <- fepois(formula, data = data, vcov = ~focal_topic_id, fixef.rm = "perfect_fit",
                  mem.clean = TRUE, lean = TRUE, glm.iter = 50, fixef.iter = 6000, notes = FALSE)
  stopifnot(isTRUE(model$convStatus))
  model
}

retained_rows <- function(data) {
  support <- fepois(tie_count ~ 1 | focal_work_id + later_year, data, fixef.rm = "perfect_fit",
                    only.env = TRUE, mem.clean = TRUE, notes = FALSE)
  rows <- seq_len(support$nobs_origin)
  for (selection in support$res$obs_selection) rows <- rows[selection]
  stopifnot(length(rows) == support$nobs)
  rows
}

summarize_model <- function(model, specification, eligible_n) {
  term <- "same_journal:log_eff_j"
  effect <- 100 * expm1(log(2) * (-coef(model)[[term]] + c(0, -1.96, 1.96) * se(model)[[term]]))
  data.table(
    sjr_timing = "Publication years", specification,
    eligible_observations = eligible_n, observations = nobs(model),
    percent_of_baseline = 100 * nobs(model) / reference_n,
    effect_percent = effect[1], confidence_low = effect[2], confidence_high = effect[3]
  )
}

columns <- c(setdiff(pair_model_columns, c("universe", "analytic_field", "focal_publication_year")),
             "earlier_date", "later_source_id", "earlier_source_id")
pairs <- read_pair_sample("full", pair_path, columns = columns)
stopifnot(nrow(pairs) == 88311686L, !any(vapply(pairs, anyNA, logical(1))))
pairs[, `:=`(later_year = year(later_date), earlier_year = year(earlier_date),
             log_eff_j = openalex_log_eff_j, log_date_distance = log1p(publication_date_distance_days))]
pairs[, c("later_date", "earlier_date", "publication_date_distance_days", "openalex_log_eff_j") := NULL]
base_rows <- retained_rows(pairs)
stopifnot(length(base_rows) == reference_n)
pairs <- pairs[base_rows]
rm(base_rows); gc()

pairs[, citing_sjr := sjr[.(later_source_id, later_year), on = .(source_id, year), sjr]]
pairs[, cited_sjr := sjr[.(earlier_source_id, earlier_year), on = .(source_id, year), sjr]]
covered <- pairs[is.finite(citing_sjr) & is.finite(cited_sjr),
                 !c("later_source_id", "earlier_source_id", "earlier_year")]
rm(pairs); gc()

eligible_n <- nrow(covered)
common_rows <- retained_rows(covered)
common_baseline <- fit(covered)
stopifnot(nobs(common_baseline) == length(common_rows))
results <- list(
  data.table(sjr_timing = "All pairs", specification = "Baseline",
             eligible_observations = reference_n, observations = reference_n, percent_of_baseline = 100,
             effect_percent = baseline$effect_percent, confidence_low = baseline$confidence_low,
             confidence_high = baseline$confidence_high),
  summarize_model(common_baseline, "Common-sample baseline", eligible_n)
)
rm(common_baseline); gc()
common <- covered[common_rows]
rm(covered, common_rows); gc()
common[, `:=`(signed_sjr_gap = citing_sjr - cited_sjr,
              signed_log_sjr_gap = log(citing_sjr) - log(cited_sjr))]
common[, c("citing_sjr", "cited_sjr") := NULL]

adjustments <- c("Signed SJR gap" = "+ signed_sjr_gap", "Signed log-SJR gap" = "+ signed_log_sjr_gap")
for (specification in names(adjustments)) {
  model <- fit(common, adjustments[[specification]])
  stopifnot(nobs(model) == nrow(common))
  results[[length(results) + 1L]] <- summarize_model(model, specification, eligible_n)
  rm(model); gc()
}

estimates <- rbindlist(results)
staged <- sub("\\.csv$", ".partial-output.csv", output_path)
fwrite(estimates, staged)
stopifnot(file.rename(staged, output_path))
print(estimates)
