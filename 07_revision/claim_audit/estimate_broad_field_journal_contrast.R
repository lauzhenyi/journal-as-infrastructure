#!/usr/bin/env Rscript
# Compare the original pair-model slope inside and outside the broad-field journal roster.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest); library(splines)})
setFixest_nthreads(4)
setDTthreads(4)
journal_cell_path <- "results/openalex_replication/prestige_journal_cells_3y.parquet"
pair_path <- "results/direct_outcome_gap/pair_level_boundary_pairs.parquet"
six_fields <- c(
  "Agricultural and Biological Sciences",
  "Chemistry",
  "Earth and Planetary Sciences",
  "Materials Science",
  "Medicine",
  "Physics and Astronomy"
)

# These OpenAlex sources are conference publication series rather than journals.
excluded_conference_sources <- paste0(
  "https://openalex.org/",
  c("S4210187594", "S2764696622")
)

journal_cells <- as.data.table(read_parquet(
  journal_cell_path,
  col_select = c(
    primary_field_name,
    publication_year,
    source_id,
    journal_n
  )
))
journal_cells <- journal_cells[primary_field_name %in% six_fields]

field_counts <- journal_cells[, .(
  papers = sum(journal_n)
), by = .(source_id, primary_field_name)]

journal_counts <- field_counts[, .(
  total_papers = sum(papers),
  largest_field_share = max(papers / sum(papers)),
  effective_fields = 1 / sum((papers / sum(papers))^2),
  qualifying_fields = sum(papers >= 500 & papers / sum(papers) >= 0.01)
), by = source_id]

active_years <- journal_cells[, .(
  active_years = uniqueN(publication_year[journal_n > 0])
), by = source_id]
journal_counts <- merge(journal_counts, active_years, by = "source_id")

base_roster <- journal_counts[
  total_papers >= 5000 &
    active_years >= 5 &
    qualifying_fields >= 3 &
    largest_field_share <= 0.80 &
    !source_id %in% excluded_conference_sources
]

pairs <- as.data.table(read_parquet(pair_path))[universe == "full"]
pairs[, `:=`(
  later_publication_year = as.character(as.integer(format(later_date, "%Y"))),
  focal_work_id = as.character(focal_work_id),
  focal_topic_id = as.character(focal_topic_id),
  log_date_distance = log1p(publication_date_distance_days)
)]


pairs[, boundary_effj := same_journal * openalex_log_eff_j]
results <- list()
for (threshold in c(1.5, 2, 2.5, 3)) {
  roster_ids <- base_roster[effective_fields >= threshold, source_id]
  pairs[, roster := as.integer(later_source_id %chin% roster_ids | earlier_source_id %chin% roster_ids)]
  formula <- tie_count ~ i(roster, same_journal) + i(roster, boundary_effj) +
    ns(cosine_similarity, df = 4) + bibliographic_coupling_cosine + shared_topic_jaccard +
    author_overlap + institution_overlap + country_overlap + ns(log_date_distance, df = 3) |
    focal_work_id + later_publication_year
  m <- fepois(formula, data = pairs, vcov = ~focal_topic_id, fixef.rm = "perfect_fit", notes = FALSE)
  terms <- paste0("roster::", 0:1, ":boundary_effj")
  stopifnot(!isFALSE(m$convStatus), all(terms %in% names(coef(m))))
  for (label in c("Outside roster", "At least one endpoint in roster", "Ratio of multipliers, roster vs outside")) {
    weights <- switch(label, "Outside roster" = c(1, 0), "At least one endpoint in roster" = c(0, 1), c(-1, 1))
    b <- sum(weights * coef(m)[terms])
    s <- sqrt(drop(weights %*% vcov(m)[terms, terms] %*% weights))
    e <- 100 * expm1(log(2) * (-b + c(0, -1.96, 1.96) * s))
    results[[length(results) + 1L]] <- data.table(
      minimum_effective_fields = threshold, journals = length(roster_ids), comparison = label,
      effect_percent = e[1], confidence_low = e[2], confidence_high = e[3],
      observations = nobs(m), roster_observations = sum(pairs[obs(m), roster]))
  }
}
fwrite(rbindlist(results), "revision/analysis/claim_audit/broad_field_journal_contrast.csv")
