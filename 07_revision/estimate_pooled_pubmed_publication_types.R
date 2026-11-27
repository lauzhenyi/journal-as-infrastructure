#!/usr/bin/env Rscript
# Fit the context-adjusted models from Figure 2b to the rebuilt citation counts.
suppressPackageStartupMessages({
  library(arrow)
  library(data.table)
  library(fixest)
})
setFixest_nthreads(5)
setDTthreads(5)

panel_dir <- commandArgs(trailingOnly = TRUE)[1]
if (is.na(panel_dir)) stop("Run build_pubmed_main_panels.py to supply the input panels.")
archive_dir <- "results/direct_outcome_gap"
archive_files <- c(
  subfield_year = "temporal_coordination_fe_results.csv",
  author_institution = "temporal_researcher_coordination_fe_results.csv"
)
specifications <- c("Original sample", "PubMed types observed for both papers",
                    "Remove non-research publication types")
formula <- tie_count ~ is_cross_journal +
  is_cross_journal:log_eff_j + is_cross_journal:log_cell_n +
  is_cross_journal:top1_journal_share + is_cross_journal:oa_share +
  is_cross_journal:mean_log_authors + is_cross_journal:mean_log_sjr |
  panel_id + topic_id^pair_type + field_year_id^pair_type
term <- "is_cross_journal:log_eff_j"
results <- list()
for (design in names(archive_files)) {
  wide <- as.data.table(read_parquet(file.path(panel_dir, paste0(design, ".parquet"))))
  wide[, panel_id := .I]
  long <- melt(
    wide,
    measure.vars = list(c("within_ties", "cross_ties"),
                        c("within_possible_pairs", "cross_possible_pairs")),
    variable.name = "pair_type", value.name = c("tie_count", "possible_pairs")
  )
  long[, is_cross_journal := as.integer(pair_type) - 1L]
  long[, pair_type := c("within", "cross")[is_cross_journal + 1L]]
  long[, log_possible_pairs := log(possible_pairs)]
  stopifnot(all(long$tie_count <= long$possible_pairs))
  archive <- fread(file.path(archive_dir, archive_files[[design]]))
  cluster <- if (design == "subfield_year") ~ topic_id else ~ author_id
  for (scope in c("pooled", "medicine")) {
    for (index in seq_along(specifications)) {
      x <- long[specification == index - 1L &
                  (scope == "pooled" | analytic_field == "medicine")]
      message(design, " | ", scope, " | ", specifications[index])
      model <- fepois(
        formula, data = x[!is.na(mean_log_sjr)], offset = ~ log_possible_pairs,
        vcov = cluster, fixef.rm = "singleton", notes = FALSE
      )
      b <- unname(coef(model)[term])
      s <- unname(se(model)[term])
      effect <- 100 * expm1(b * log(2))
      stopifnot(is.finite(b), is.finite(s), !isFALSE(model$convStatus))
      if (index == 1L) {
        reference <- archive[universe == "full" & analytic_field == scope &
                               specification == "context_controls"]
        stopifnot(nrow(reference) == 1L, nobs(model) == reference$observations,
                  abs(effect - reference$percent_change_for_effj_doubling) < 1e-5,
                  abs(s * log(2) - reference$standard_error_log_rate_doubling) < 1e-6)
      }
      results[[length(results) + 1L]] <- data.table(
        universe = "full", design = design, scope = scope,
        specification = specifications[index], coefficient = b, standard_error = s,
        effect_percent = effect, confidence_low = 100 * expm1((b - 1.96 * s) * log(2)),
        confidence_high = 100 * expm1((b + 1.96 * s) * log(2)),
        p_value = unname(pvalue(model)[term]), observations = nobs(model),
        eligible_opportunities = sum(x$possible_pairs),
        medicine_opportunities = sum(x[analytic_field == "medicine", possible_pairs])
      )
    }
  }
}
fwrite(rbindlist(results), "revision/analysis/pubmed_pooled_type_results.csv")
