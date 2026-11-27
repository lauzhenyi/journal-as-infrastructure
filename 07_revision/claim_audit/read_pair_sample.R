# Read one complete journal universe without materializing the other universe.
read_pair_sample <- function(universe_name, path="results/direct_outcome_gap/pair_level_boundary_pairs.parquet",
                             columns=NULL, field_name=NULL) {
  dataset <- arrow::open_dataset(path)
  selected <- dplyr::filter(dataset, universe == universe_name)
  if (!is.null(field_name)) selected <- dplyr::filter(selected, analytic_field == field_name)
  if (!is.null(columns)) selected <- dplyr::select(selected, dplyr::all_of(columns))
  data.table::setDT(as.data.frame(selected))
}

write_pair_results <- function(results, path) {
  staged <- sub("\\.csv$", ".partial.csv", path)
  data.table::fwrite(results, staged)
  stopifnot(file.rename(staged, path))
}

pair_model_columns <- c(
  "universe", "focal_work_id", "focal_topic_id", "focal_publication_year", "analytic_field",
  "later_date", "same_journal", "tie_count", "openalex_log_eff_j", "cosine_similarity",
  "bibliographic_coupling_cosine", "shared_topic_jaccard", "author_overlap",
  "institution_overlap", "country_overlap", "publication_date_distance_days"
)
