#!/usr/bin/env Rscript
# R1 C15: in the direct paper-pair model (Eq. pair-author; focal-paper and
# later-publication-year FE), separate the same-journal x log EffJ association
# into a part from differences between subfields and a part from changes within
# subfields over time (Mundlak decomposition), on all Full OpenAlex pairs.
#   pooled:  same_journal + same_journal:log EffJ
#   within:  + same_journal:(subfield mean of log EffJ over same-journal pairs)
#            + field x focal year x same_journal FE
# With the subfield mean included, the coefficient on same_journal:log EffJ is
# identified from within-subfield deviations; in a Poisson model this
# approximates, but does not reproduce, subfield x same-journal FE.
# Decomposition specs (no pair controls):
#   cell_main:            subfield-year FE + subfield x SJ + field-year x SJ FE
#                         (the main specification fitted to pairs)
#   cell_within:          subfield-year FE + Mundlak term + field-year x SJ FE
#   cell_within_later:    cell_within + later-publication-year FE
#   cell_within_later_nz: cell_within_later on lineages with at least one citation
#   exact*:               focal-paper + later-year FE + subfield x SJ FE
#                         + field-year x SJ FE (the fixed effects themselves)
#   cell_main_later, cell_main_later_nz: cell_main + later-year FE (+ cited lineages)
# Table S10 reports the direct fixed-effects fits: exact, exact_controls,
# exact_context, exact_context_controls (panel A) and cell_main, cell_main_later,
# cell_main_later_nz, exact (panel B). The Mundlak specs are kept for comparison.
# Usage: Rscript estimate_pair_within_subfield.R SPEC, with SPEC one of
#   pooled, pooled_controls, within, within_controls, within_context,
#   within_context_controls, cell_main, cell_within, cell_within_later,
#   cell_within_later_nz (_controls adds pair controls; _context adds the five
#   subfield-year controls interacted with same-journal status).
suppressPackageStartupMessages({
  library(arrow); library(data.table); library(fixest); library(splines)
})
setFixest_nthreads(4); setDTthreads(4)
spec <- commandArgs(TRUE)[1]
dir <- "revision/analysis/claim_audit"
output <- sprintf("%s/r2_c15_pair_within_subfield_%s.csv", dir, spec)

cols <- c("focal_work_id", "focal_topic_id", "focal_publication_year",
  "analytic_field", "later_date", "same_journal", "tie_count",
  "openalex_log_eff_j", "cosine_similarity", "bibliographic_coupling_cosine",
  "shared_topic_jaccard", "author_overlap", "institution_overlap",
  "country_overlap", "publication_date_distance_days")
ds <- open_dataset("results/direct_outcome_gap/pair_level_boundary_pairs.parquet")
d <- as.data.table(dplyr::collect(dplyr::select(
  dplyr::filter(ds, universe == "full"), dplyr::all_of(cols))))
d[, `:=`(later_publication_year = year(later_date),
         log_date_distance = log1p(publication_date_distance_days))]
d[, c("later_date", "publication_date_distance_days") := NULL]
for (v in c("focal_work_id", "focal_topic_id", "analytic_field"))
  set(d, j = v, value = as.integer(factor(d[[v]])))
d[, effj_subfield_mean := mean(openalex_log_eff_j[same_journal == 1]),
  by = focal_topic_id]
d[is.na(effj_subfield_mean), effj_subfield_mean := 0]  # no same-journal pairs
if (grepl("context", spec)) {
  cells <- as.data.table(read_parquet(
    "results/direct_outcome_gap/temporal_coordination_topic_year.parquet"))
  cells <- unique(cells[universe == "full", .(topic_id, publication_year,
    log_cell_n, top1_journal_share, oa_share, mean_log_authors, mean_log_sjr)])
  cells[, topic_int := match(topic_id, levels(factor(
    as.data.table(dplyr::collect(dplyr::distinct(dplyr::select(
      dplyr::filter(ds, universe == "full"), focal_topic_id))))$focal_topic_id)))]
  d <- merge(d, cells[, !"topic_id"], by.x = c("focal_topic_id", "focal_publication_year"),
             by.y = c("topic_int", "publication_year"))
  d <- d[!is.na(mean_log_sjr)]
}
if (grepl("_nz$", spec)) {
  cited <- d[, .(ties = sum(tie_count)), by = focal_work_id][ties > 0, focal_work_id]
  d <- d[focal_work_id %in% cited]
}
cat("rows:", nrow(d), "\n"); gc()

rhs <- "same_journal + same_journal:openalex_log_eff_j"
fe <- "focal_work_id + later_publication_year"
if (grepl("^cell_main", spec)) {
  fe <- paste("focal_topic_id^focal_publication_year",
              if (grepl("later", spec)) "+ later_publication_year" else "",
              "+ focal_topic_id^same_journal",
              "+ analytic_field^focal_publication_year^same_journal")
} else if (grepl("^exact", spec)) {
  # Subfield x same-journal fixed effects estimated directly (no Mundlak term).
  fe <- paste(fe, "+ focal_topic_id^same_journal",
              "+ analytic_field^focal_publication_year^same_journal")
} else if (grepl("^cell_within", spec)) {
  rhs <- paste(rhs, "+ same_journal:effj_subfield_mean")
  fe <- paste("focal_topic_id^focal_publication_year",
              if (grepl("later", spec)) "+ later_publication_year" else "",
              "+ analytic_field^focal_publication_year^same_journal")
} else if (grepl("^within", spec)) {
  rhs <- paste(rhs, "+ same_journal:effj_subfield_mean")
  fe <- paste(fe, "+ analytic_field^focal_publication_year^same_journal")
}
if (grepl("context", spec)) rhs <- paste(rhs,
  "+ same_journal:log_cell_n + same_journal:top1_journal_share",
  "+ same_journal:oa_share + same_journal:mean_log_authors",
  "+ same_journal:mean_log_sjr")
if (grepl("controls", spec)) rhs <- paste(rhs,
  "+ ns(cosine_similarity, df = 4) + bibliographic_coupling_cosine",
  "+ shared_topic_jaccard + author_overlap + institution_overlap",
  "+ country_overlap + ns(log_date_distance, df = 3)")
t0 <- Sys.time()
m <- fepois(as.formula(paste("tie_count ~", rhs, "|", fe)), data = d,
            vcov = ~focal_topic_id, fixef.rm = "perfect_fit", mem.clean = TRUE,
            fixef.iter = 3000, notes = FALSE)
k <- grep("same_journal:openalex_log_eff_j|openalex_log_eff_j:same_journal",
          names(coef(m)), value = TRUE)
b <- coef(m)[[k]]; s <- se(m)[[k]]
pct <- function(x) 100 * (exp(x * log(2)) - 1)
# CJR = across / within, so the CJR change uses the negative of the
# same-journal coefficient.
res <- data.table(specification = spec, coefficient = b, standard_error = s,
  cjr_pct_per_doubling = pct(-b), ci_low = pct(-b - 1.96 * s),
  ci_high = pct(-b + 1.96 * s), observations = nobs(m),
  converged = m$convStatus,
  minutes = round(as.numeric(difftime(Sys.time(), t0, units = "mins")), 2))
km <- grep("effj_subfield_mean", names(coef(m)), value = TRUE)
if (length(km)) res[, `:=`(between_coefficient = coef(m)[[km]],
                           between_se = se(m)[[km]])]
print(res); fwrite(res, output)
