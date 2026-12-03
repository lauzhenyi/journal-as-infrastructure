#!/usr/bin/env Rscript

# Estimate the within- and across-journal rates behind the subfield-year CJR.
suppressPackageStartupMessages({
  library(arrow)
  library(data.table)
  library(fixest)
})

setDTthreads(1L)
setFixest_nthreads(1L)

matched_dir <- "revision/analysis/within_field_taxonomy/data/text/k1302_seed17"
input_paths <- c(
  original_openalex = "results/direct_outcome_gap/temporal_coordination_topic_year.parquet",
  matched_openalex = file.path(matched_dir, "openalex_topic.parquet"),
  matched_text = file.path(matched_dir, "text_topic.parquet")
)
output_path <- "revision/analysis/citation_rate_components.csv"
bootstrap_draws <- 999L

ratio_formula <- tie_count ~
  is_cross_journal:(log_eff_j + log_cell_n + top1_journal_share +
    oa_share + mean_log_authors + mean_log_sjr) |
  panel_id + topic_id^pair_type + field_year_id^pair_type
total_formulas <- list(
  baseline = total_citations ~ log_eff_j + log_cell_n + top1_journal_share +
    oa_share + mean_log_authors + mean_log_sjr | topic_id + field_year_id,
  subfield_trends = total_citations ~ log_eff_j + log_cell_n + top1_journal_share +
    oa_share + mean_log_authors + mean_log_sjr | topic_id[year_centered] + field_year_id
)

estimate_components <- function(data) {
  ratio_model <- fepois(
    ratio_formula, data = data, offset = ~log(possible_pairs),
    weights = ~bootstrap_weight, fixef.rm = "perfect_fit", notes = FALSE
  )
  stopifnot(!isFALSE(ratio_model$convStatus))
  retained <- data[obs(ratio_model)]
  retained[, fitted_rate := fitted(ratio_model) / possible_pairs]
  within <- retained[pair_type == "within"][order(panel_id)]
  across <- retained[pair_type == "cross"][order(panel_id)]
  stopifnot(identical(within$panel_id, across$panel_id))

  # Convert across-journal opportunities to the scale of within-journal
  # opportunities using the fitted across-to-within rate ratio.
  within[, total_citations := tie_count + across$tie_count]
  within[, effective_exposure := possible_pairs +
    across$possible_pairs * (across$fitted_rate / fitted_rate)]
  ratio_slope <- coef(ratio_model)[["is_cross_journal:log_eff_j"]]

  estimates <- rbindlist(lapply(names(total_formulas), function(specification) {
    total_model <- fepois(
      total_formulas[[specification]], data = within, offset = ~log(effective_exposure),
      weights = ~bootstrap_weight, fixef.rm = "perfect_fit", notes = FALSE
    )
    stopifnot(!isFALSE(total_model$convStatus), nobs(total_model) == nrow(within))
    within_slope <- coef(total_model)[["log_eff_j"]]
    log_change <- log(2) * c(within_slope + ratio_slope, within_slope, ratio_slope)
    data.table(
      specification = specification,
      outcome = c("across", "within", "cjr"),
      log_change = log_change,
      effect_percent = 100 * expm1(log_change)
    )
  }))
  list(
    estimates = estimates,
    reference_rates = c(across = sum(across$tie_count) / sum(across$possible_pairs),
                        within = sum(within$tie_count) / sum(within$possible_pairs)),
    groups = nrow(within),
    opportunities = sum(retained$possible_pairs),
    topics = uniqueN(within$topic_id)
  )
}

# Standardize at the observed rate for each boundary in the estimation sample.
# Hold that reference rate fixed for the interval. CJR is a ratio, not a rate.
add_percentage_points <- function(estimates, reference_rates) {
  estimates[, reference_rate := unname(reference_rates[outcome])]
  estimates[, `:=`(effect_pp = reference_rate * effect_percent,
                   confidence_low_pp = reference_rate * confidence_low,
                   confidence_high_pp = reference_rate * confidence_high)]
  estimates
}

run_sample <- function(path, sample_name) {
  data <- as.data.table(read_parquet(path))[universe == "full" & possible_pairs > 0]
  data[, `:=`(
    field_year_id = paste(analytic_field, publication_year),
    year_centered = publication_year - 2019L,
    cluster_index = match(topic_id, unique(topic_id)),
    bootstrap_weight = 1L
  )]
  fit <- estimate_components(data)
  cluster_count <- uniqueN(data$cluster_index)
  # Draw topics with replacement and use the same draw for both stages and
  # both specifications so each interval includes first-stage uncertainty.
  set.seed(1926L)
  cluster_weights <- replicate(
    bootstrap_draws,
    tabulate(sample.int(cluster_count, replace = TRUE), nbins = cluster_count),
    simplify = FALSE
  )
  draws <- parallel::mclapply(cluster_weights, function(weights) {
    bootstrap_sample <- data[weights[cluster_index] > 0L]
    bootstrap_sample[, bootstrap_weight := weights[cluster_index]]
    estimate_components(bootstrap_sample)$estimates$effect_percent
  }, mc.cores = 3L)
  stopifnot(all(vapply(draws, is.numeric, logical(1))))
  intervals <- apply(do.call(rbind, draws), 2L, quantile, probs = c(0.025, 0.975))
  fit$estimates[, `:=`(
    sample = sample_name,
    confidence_low = intervals[1L, ],
    confidence_high = intervals[2L, ],
    subfield_years = fit$groups,
    opportunities = fit$opportunities,
    subfields = fit$topics,
    bootstrap_draws = bootstrap_draws
  )]
  add_percentage_points(fit$estimates, fit$reference_rates)
}

results <- rbindlist(Map(run_sample, input_paths, names(input_paths)))
setcolorder(results, c("sample", "specification", "outcome"))
fwrite(results, output_path)
print(results)
