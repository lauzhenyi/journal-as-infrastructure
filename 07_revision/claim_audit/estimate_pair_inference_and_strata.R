#!/usr/bin/env Rscript
# Compare the same slopes under alternative covariance estimates.
script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- dirname(normalizePath(script_file))

suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest); library(splines)})
setFixest_nthreads(4)
setDTthreads(4)
arrow::set_cpu_count(4L)
output <- "revision/analysis/claim_audit"
args <- commandArgs(TRUE)
mode <- args[1]
u <- args[2]
stopifnot(identical(mode, "inference"), u %in% c("full", "scimago"))
with_translation <- "--with-translation" %in% args
original_only <- "--original-only" %in% args
stopifnot(!with_translation || u == "full")

source(file.path(helper_dir, "read_pair_sample.R"))
if (with_translation) source(file.path(helper_dir, "estimate_similarity_selection_translation.R"))
pair_path <- "revision/analysis/data/pairs_enriched.parquet"
output_path <- file.path(output, paste0("pair_inference_", u, ".csv"))
checkpoint <- sub("\\.csv$", ".checkpoint.csv", output_path)
original_label <- "Original focal-family and later-year fixed effects"
translation_path <- file.path(output, "similarity_selection_translation.csv")
translation_pending <- with_translation && (
  !file.exists(translation_path) || file.mtime(translation_path) < file.mtime(pair_path) ||
  !all(fread(translation_path)$observations > 832110L))
saved <- NULL
if (file.exists(checkpoint) && file.mtime(checkpoint) >= file.mtime(pair_path)) {
  saved <- fread(checkpoint)
  stopifnot(all(saved$universe == u), all(saved$observations > 832110L))
}
if (original_only && !translation_pending && sum(saved$specification == original_label) == 4L) {
  write_pair_results(saved, output_path)
  unlink(checkpoint)
  quit(save="no")
}
message("Reading citation opportunities for ", u)
d <- read_pair_sample(u, pair_path,
  columns=c(setdiff(pair_model_columns, "universe"), "later_work_id", "earlier_work_id"))
d[, `:=`(log_eff_j = openalex_log_eff_j, later_year = year(later_date),
         field_year = paste(analytic_field, focal_publication_year),
         log_date_distance = log1p(publication_date_distance_days))]
d[, c("analytic_field", "focal_publication_year", "later_date",
      "openalex_log_eff_j", "publication_date_distance_days") := NULL]
d[, dyad := .GRP, by = .(later_work_id, earlier_work_id)]
base_fe <- "focal_work_id + later_year"
topic_fe <- paste(base_fe, "+ focal_topic_id^same_journal + field_year^same_journal")
base_controls <- paste("ns(cosine_similarity, df = 4) + author_overlap + institution_overlap",
                       "+ country_overlap + ns(log_date_distance, df = 3)")
original_controls <- paste(base_controls, "+ bibliographic_coupling_cosine + shared_topic_jaccard")
term <- "same_journal:log_eff_j"
fits <- function(x, revised) {
  fe <- if (revised) topic_fe else base_fe
  controls <- if (revised) base_controls else original_controls
  formula <- as.formula(paste("tie_count ~ same_journal +", term, "+", controls, "|", fe))
  model <- fepois(formula, x, fixef.rm = "perfect_fit", vcov = ~focal_topic_id,
                  fixef.iter = 4000, glm.iter = 60, notes = FALSE, mem.clean = TRUE)
  stopifnot(!isFALSE(model$convStatus), term %in% names(coef(model)))
  model
}
effects <- function(b, s) 100 * expm1(log(2) * (-b + c(0, -1.96, 1.96) * s))
record <- function(label, inference, b, s, n, n_families = NA_integer_) {
  e <- effects(b, s)
  stopifnot(all(is.finite(e)))
  data.table(universe = u, specification = label, inference, coefficient = b, standard_error = s,
             effect_percent = e[1], confidence_low = e[2], confidence_high = e[3],
             p_value = 2 * pnorm(-abs(b / s)), observations = n, focal_families = n_families)
}
influence <- function(model, x) {
  z <- x[obs(model), .(focal_topic_id, focal_work_id, later_work_id, earlier_work_id, dyad)]
  z[, score := drop(model$scores %*% model$cov.iid[, match(term, names(coef(model)))])]
  z
}
variance <- function(z) {
  meat <- function(g, v = z$score) sum(rowsum(v, g, reorder = FALSE)^2)
  topic_only <- meat(z$focal_topic_id)
  by_later <- z[, .(score = sum(score)), by = .(focal_topic_id, work_id = later_work_id)]
  by_earlier <- z[, .(score = sum(score)), by = .(focal_topic_id, work_id = earlier_work_id)]
  node_by_topic <- rbindlist(list(by_later, by_earlier))[
    , .(score = sum(score)), by = .(focal_topic_id, work_id)]
  by_topic_dyad <- z[, .(score = sum(score)), by = .(focal_topic_id, dyad)]
  dyadic <- meat(node_by_topic$work_id, node_by_topic$score) - meat(z$dyad)
  overlap <- sum(node_by_topic$score^2) - sum(by_topic_dyad$score^2)
  c(topic = topic_only, dyadic = dyadic, topic_and_dyadic = topic_only + dyadic - overlap)
}
result <- list()
add_model <- function(model, x, label, include_four_way = FALSE) {
  z <- influence(model, x)
  v <- variance(z)
  if (include_four_way) {
    # NOT REPORTED. With this variable order, fixest's four-way clustering
    # effectively drops the focal-topic dimension: the standard error equals
    # the version without topic (reversing the order gives roughly the
    # topic-only value). The "four_way" row is therefore an artefact and is not
    # used in the manuscript or response letter. The reported intervals are the
    # "topic" (topic-only) and "topic_and_dyadic" (topic plus shared-article
    # dyadic) rows computed by variance() above. Logic left unchanged.
    v <- c(v, four_way = vcov(model, ~focal_topic_id + focal_work_id + dyad + later_work_id)[term, term])
  }
  stopifnot(all(v > 0))
  result <<- c(result, lapply(names(v), function(name) {
    record(label, name, coef(model)[[term]], sqrt(v[[name]]), nrow(z), uniqueN(z$focal_work_id))
  }))
  message(u, " | ", label, " | ", nrow(z))
  z
}
if (!is.null(saved)) result <- list(saved)
for (revised in if (original_only) FALSE else c(FALSE, TRUE)) {
  label <- if (revised) "Within-topic boundary fixed effects" else original_label
  done <- length(result) && sum(rbindlist(result)$specification == label) == 4L
  translate <- !revised && translation_pending
  if (done && !translate) next
  message(u, " | ", label)
  model <- fits(d, revised)
  if (!done) {
    invisible(add_model(model, d, label, TRUE))
    write_pair_results(rbindlist(result), checkpoint)
  }
  if (translate) fitted_gradient <- prepare_similarity_gradient(model, d)
  rm(model); gc()
  if (translate) finish_similarity_translation(d, fitted_gradient)
}
write_pair_results(rbindlist(result), output_path)
unlink(checkpoint)
