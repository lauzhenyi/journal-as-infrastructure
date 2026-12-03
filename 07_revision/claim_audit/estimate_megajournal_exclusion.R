#!/usr/bin/env Rscript
# R1 C33: estimate the mega-journal exclusion exactly as 07_08 does for MDPI
# (fit_topic: no main is_cross_journal term, fixef.rm = 'perfect_fit',
# rows with possible_pairs > 0, SE clustered by topic). The archived MDPI panel
# is refit first as a check (expected -8.408%, N = 20,376 Full OpenAlex).
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(4)
setDTthreads(4)
out <- "revision/analysis/claim_audit"
ctx <- paste("is_cross_journal:log_cell_n+is_cross_journal:top1_journal_share+is_cross_journal:oa_share",
             "+is_cross_journal:mean_log_authors+is_cross_journal:mean_log_sjr")
prep <- function(path) {
  d <- as.data.table(read_parquet(path))
  d[, `:=`(is_cross_journal = 1 - as.integer(same_journal), pair_type = ifelse(same_journal, "within", "cross"))]
  d <- d[possible_pairs > 0]
  d[, `:=`(field_year_id = paste(analytic_field, publication_year),
           panel_id = paste(analytic_field, publication_year, topic_id), log_possible_pairs = log(possible_pairs))]
  d
}
fit <- function(d, u, label) {
  x <- d[universe == u]
  m <- fepois(as.formula(paste("tie_count ~ is_cross_journal:log_eff_j +", ctx,
                               "| panel_id + topic_id^pair_type + field_year_id^pair_type")),
              data = x, offset = ~log_possible_pairs, vcov = ~topic_id, fixef.rm = "perfect_fit", notes = FALSE)
  b <- coef(m)[["is_cross_journal:log_eff_j"]]; s <- se(m)[["is_cross_journal:log_eff_j"]]
  e <- 100 * expm1(log(2) * (b + c(0, -1.96, 1.96) * s))
  k <- x[obs(m)]
  data.table(universe = u, specification = label, coefficient = b, standard_error = s,
             percent_change_per_effj_doubling = e[1], ci_low = e[2], ci_high = e[3],
             p_value = pvalue(m)[["is_cross_journal:log_eff_j"]], raw_rows = nrow(x), observations = nobs(m),
             focal_lineages_within_rows = sum(k[is_cross_journal == 0, focal_families]),
             opportunities = sum(k$possible_pairs), citations = sum(k$tie_count), converged = isTRUE(m$convStatus))
}
mdpi <- prep("revision/analysis/data/exclude_mdpi_panel.parquet")
mega <- prep(file.path(out, "r2_c33_exclude_megajournals_panel.parquet"))
res <- rbindlist(lapply(c("full", "scimago"), function(u) rbind(
  fit(mdpi, u, "Exclude MDPI (archived panel, replication check)"),
  fit(mega, u, "Exclude 16 OA mega-journals"))))
fwrite(res, file.path(out, "r2_c33_megajournal_exclusion.csv"))
print(res[, .(universe, specification, percent_change_per_effj_doubling, ci_low, ci_high, observations)])
