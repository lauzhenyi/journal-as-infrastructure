#!/usr/bin/env Rscript

# Estimate pair-level PPML specifications for realized citation exchange.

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

setFixest_nthreads(8)

input_path <-
  "results/direct_outcome_gap/pair_level_boundary_pairs.parquet"
output_path <-
  "results/direct_outcome_gap/pair_level_boundary_ppml_results.csv"

source(file.path(helper_dir, "read_pair_sample.R"))
load_pairs <- function(universe_name) {
  data <- read_pair_sample(universe_name, input_path,
    columns = c(pair_model_columns, "focal_text_cluster_id", "text_log_eff_j"))
  data[, `:=`(later_publication_year = year(later_date),
              log_date_distance = log1p(publication_date_distance_days))]
  data
}

fit_one <- function(
  data,
  universe_name,
  exposure_name,
  specification,
  field_name = "pooled",
  exclude_field = NA_character_
) {
  subset_data <- data
  if (field_name != "pooled") {
    subset_data <- subset_data[analytic_field == field_name]
  }
  if (!is.na(exclude_field)) {
    subset_data <- subset_data[analytic_field != exclude_field]
  }
  cluster_name <- if (exposure_name == "text_log_eff_j") {
    "focal_text_cluster_id"
  } else {
    "focal_topic_id"
  }
  if (specification == "baseline") {
    model_formula <- as.formula(paste0(
      "tie_count ~ same_journal + same_journal:", exposure_name,
      " | focal_work_id + later_publication_year"
    ))
  } else {
    model_formula <- as.formula(paste0(
      "tie_count ~ same_journal + same_journal:", exposure_name,
      " + ns(cosine_similarity, df = 4)",
      " + bibliographic_coupling_cosine + shared_topic_jaccard",
      " + author_overlap + institution_overlap + country_overlap",
      " + ns(log_date_distance, df = 3)",
      " | focal_work_id + later_publication_year"
    ))
  }
  model <- fepois(
    model_formula,
    data = subset_data,
    vcov = as.formula(paste0("~", cluster_name)),
    fixef.rm = "perfect_fit",
    mem.clean = TRUE,
    fixef.iter = 3000,
    notes = FALSE
  )
  coefficient_names <- names(coef(model))
  candidate_names <- c(
    paste0("same_journal:", exposure_name),
    paste0(exposure_name, ":same_journal")
  )
  coefficient_name <- intersect(candidate_names, coefficient_names)
  if (length(coefficient_name) != 1L) {
    stop(paste("Could not identify interaction for", exposure_name))
  }
  coefficient <- coef(model)[[coefficient_name]]
  standard_error <- se(model)[[coefficient_name]]
  data.table(
    universe = universe_name,
    exposure = exposure_name,
    specification = specification,
    field = field_name,
    excluded_field = exclude_field,
    coefficient = coefficient,
    standard_error = standard_error,
    rate_ratio_change_percent_for_effj_doubling =
      100 * (exp(coefficient * log(2)) - 1),
    standard_error_log_rate_doubling = standard_error * log(2),
    p_value = pvalue(model)[[coefficient_name]],
    observations = nobs(model)
  )
}


results <- list()
result_index <- 1L
for (universe_name in c("scimago", "full")) {
  data <- load_pairs(universe_name)
  for (exposure_name in c("openalex_log_eff_j", "text_log_eff_j")) {
    for (specification in c("baseline", "controlled")) {
      results[[result_index]] <- fit_one(
        data,
        universe_name,
        exposure_name,
        specification
      )
      result_index <- result_index + 1L
    }
  }
}
result_table <- rbindlist(results)
fwrite(result_table, output_path)
print(result_table)

fields <- sort(unique(data$analytic_field))
field_results <- list()
result_index <- 1L
for (exposure_name in c("openalex_log_eff_j", "text_log_eff_j")) {
  for (field_name in fields) {
    field_results[[result_index]] <- fit_one(
      data,
      "full",
      exposure_name,
      "controlled",
      field_name = field_name
    )
    result_index <- result_index + 1L
  }
}
field_table <- rbindlist(field_results, fill = TRUE)
fwrite(
  field_table,
  "results/direct_outcome_gap/pair_level_boundary_ppml_field_results.csv"
)
print(field_table)

leave_one_out_results <- list()
result_index <- 1L
for (exposure_name in c("openalex_log_eff_j", "text_log_eff_j")) {
  for (field_index in seq_along(fields)) {
    leave_one_out_results[[result_index]] <- fit_one(
      data,
      "full",
      exposure_name,
      "controlled",
      exclude_field = fields[[field_index]]
    )
    result_index <- result_index + 1L
  }
}
leave_one_out_table <- rbindlist(leave_one_out_results, fill = TRUE)
fwrite(
  leave_one_out_table,
  "results/direct_outcome_gap/pair_level_boundary_ppml_leave_one_out.csv"
)
print(leave_one_out_table)
