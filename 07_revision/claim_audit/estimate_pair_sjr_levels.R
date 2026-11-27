#!/usr/bin/env Rscript
# Compare Eq. 33 on the same opportunities with annual SJR for both journals.
script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- dirname(normalizePath(script_file))

source(file.path(helper_dir, "estimate_pair_similarity_interactions.R"))
setFixest_nthreads(8L)
setDTthreads(8L)
arrow::set_cpu_count(8L)

message("Reading Full OpenAlex opportunities with both publication-year SJR values")
pairs <- prepare_pairs("full", require_sjr = TRUE)
cell_columns <- c("panel_id", "topic_id", "field_year_id", "pair_type",
                  "is_cross_journal", "log_eff_j", context)
cells <- pairs[, .(possible_pairs = .N, tie_count = sum(tie_count)), by = cell_columns]
cells <- cells[, if (.N == 2L) .SD, by = panel_id]
cells[, log_possible_pairs := log(possible_pairs)]
aggregate <- fit(main_formula, cells, lean = FALSE)
stopifnot(aggregate$convStatus)
cells <- cells[obs(aggregate)]
cell_index <- cells[pairs, on = .(panel_id, is_cross_journal), which = TRUE]
pairs <- pairs[!is.na(cell_index)]
starting_means <- fitted(aggregate) / cells$possible_pairs
pairs[, starting_eta := log(starting_means[cell_index[!is.na(cell_index)]])]
stopifnot(nrow(pairs) == sum(cells$possible_pairs), !any(vapply(pairs, anyNA, logical(1))))
rm(cell_index)
gc()
status_terms <- c("later_log_sjr", "earlier_log_sjr")
specifications <- list("Eq. 33" = character(), "Eq. 33 with journal SJR levels" = status_terms)
results <- list()
for (label in names(specifications)) {
  message("Fitting ", label, " on ", nrow(pairs), " opportunities")
  terms <- specifications[[label]]
  fit_data <- if (length(terms)) pairs else copy(pairs)
  model <- fit_pair_matrix(fit_data, coef(aggregate), status_terms = terms)
  stopifnot(model$convStatus, model$observations == sum(cells$possible_pairs))
  output_terms <- c("is_cross_journal:log_eff_j", terms)
  estimates <- model$coefficients[output_terms]
  errors <- model$standard_error[output_terms]
  stopifnot(all(is.finite(estimates)), all(is.finite(errors)), all(errors > 0))
  results[[label]] <- data.table(
    universe = "full", specification = label, term = output_terms, coefficient = unname(estimates),
    standard_error = unname(errors), coefficient_low = unname(estimates - 1.96 * errors),
    coefficient_high = unname(estimates + 1.96 * errors),
    percent_change_per_doubling = 100 * expm1(log(2) * unname(estimates)),
    confidence_low = 100 * expm1(log(2) * unname(estimates - 1.96 * errors)),
    confidence_high = 100 * expm1(log(2) * unname(estimates + 1.96 * errors)),
    opportunities = model$observations, subfield_years = uniqueN(cells$panel_id),
    subfields = uniqueN(cells$topic_id), citations = sum(cells$tie_count),
    iterations = model$iterations, converged = model$convStatus
  )
  print(results[[label]])
  rm(model, fit_data)
  gc()
}
write_pair_results(rbindlist(results), file.path(directory, "pair_sjr_levels.csv"))
