#!/usr/bin/env Rscript
# R1 C13: rerun the main subfield-year model with bias-corrected EffJ.
# Run from the project root after build_unbiased_effj.py.
source("revision/analysis/claim_audit/main_model_helpers.R")
out_dir <- "revision/analysis/claim_audit"
panel <- prepare_panel(read_parquet(
  "results/direct_outcome_gap/temporal_coordination_topic_year.parquet"))
effj <- as.data.table(read_parquet(file.path(out_dir, "r2_c13_effj_by_cell.parquet")))
panel <- merge(panel, effj[, .(universe, analytic_field, publication_year, topic_id,
                               log_eff_j_plugin, log_eff_j_unbiased, n_articles)],
               by = c("universe", "analytic_field", "publication_year", "topic_id"),
               all.x = TRUE)
stopifnot(max(abs(panel$log_eff_j_plugin - panel$log_eff_j)) < 1e-9)
# Cells where every journal publishes one article have sum n(n-1) = 0, so the
# unbiased estimator is undefined (infinite). Variant (b) assigns EffJ_corr = N
# (the maximum possible number of equally sized journals).
panel[, log_eff_j_unbiased_capped := fifelse(is.na(log_eff_j_unbiased),
                                             log(n_articles), log_eff_j_unbiased)]
defined <- panel[!is.na(log_eff_j_unbiased)]
results <- list()
for (u in c("full", "scimago")) {
  results[[length(results) + 1]] <- fit_main(panel, "log_eff_j",
    "Original plug-in log EffJ, all cells (replication)", u)
  results[[length(results) + 1]] <- fit_main(defined, "log_eff_j",
    "Original plug-in log EffJ, cells with defined corrected EffJ", u)
  results[[length(results) + 1]] <- fit_main(defined, "log_eff_j_unbiased",
    "Bias-corrected log EffJ, cells with defined corrected EffJ (primary)", u)
  results[[length(results) + 1]] <- fit_main(panel, "log_eff_j_unbiased_capped",
    "Bias-corrected log EffJ, undefined cells set to EffJ = N", u)
}
res <- rbindlist(results)
cells <- unique(panel[, .(universe, panel_id, log_eff_j, log_eff_j_unbiased)])
cors <- cells[!is.na(log_eff_j_unbiased), .(
  cells_defined = .N,
  corr_log_effj = cor(log_eff_j, log_eff_j_unbiased),
  corr_effj_level = cor(exp(log_eff_j), exp(log_eff_j_unbiased)),
  spearman = cor(log_eff_j, log_eff_j_unbiased, method = "spearman"),
  mean_log_difference = mean(log_eff_j_unbiased - log_eff_j)), by = universe]
cors <- merge(cors, cells[is.na(log_eff_j_unbiased), .(cells_undefined = .N), by = universe],
              by = "universe", all.x = TRUE)
res <- merge(res, cors, by = "universe", all.x = TRUE, sort = FALSE)
fwrite(res, file.path(out_dir, "r2_c13_unbiased_effj.csv"))
print(res[, .(universe, label, percent_change_per_effj_doubling, ci_low, ci_high,
              observations, corr_log_effj)])
print(gc())
