#!/usr/bin/env Rscript

# Test whether earlier arXiv availability is associated with the same-journal advantage.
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
setFixest_nthreads(3)
setDTthreads(3)
arrow::set_cpu_count(4L)

source(file.path(helper_dir, "read_pair_sample.R"))
pair_file <- 'revision/analysis/data/arxiv/preprint_direct_pairs.parquet'
columns <- c('tie_count', 'same_journal', 'openalex_log_eff_j', 'cosine_similarity',
  'bibliographic_coupling_cosine', 'shared_topic_jaccard', 'author_overlap', 'institution_overlap',
  'country_overlap', 'publication_date_distance_days', 'focal_work_id', 'focal_topic_id',
  'later_work_id', 'earlier_work_id', 'focal_publication_year', 'later_date', 'earlier_date',
  'journal_timing', 'earliest_observed_timing', 'later_preprint_before_journal', 'preprint_timing')

# Match the revised direct-pair controls and fixed effects in stages 07_08 and 07_13.
controls <- paste(
  'same_journal:openalex_log_eff_j + ns(cosine_similarity, df = 4)',
  '+ author_overlap + institution_overlap + country_overlap + ns(log_date_distance, df = 3)'
)
base_fe <- 'focal_work_id + later_year'
boundary_fe <- '+ focal_topic_id^same_journal + focal_publication_year^same_journal'
clusters <- ~focal_topic_id + later_work_id + earlier_work_id
term <- 'same_journal:preprint'

fit_models <- function(data, label, universe, extra_controls = '', fixed_effects = boundary_fe) {
  message('Estimating ', label, ' for ', universe)
  form <- as.formula(paste(
    'tie_count ~ same_journal * preprint +', controls, extra_controls, '|', base_fe, fixed_effects
  ))
  ppml <- fepois(form, data = data, vcov = clusters, fixef.rm = 'perfect_fit', mem.clean = TRUE, notes = FALSE)
  stopifnot(isTRUE(ppml$convStatus), term %in% names(coef(ppml)))
  common <- data[obs(ppml)]

  summarize <- function(model, scale, transform) {
    raw_interval <- as.numeric(confint(model, parm = term))
    stats <- transform(c(coef(model)[[term]], raw_interval))
    data.table(
      universe, specification = label, scale, estimate = stats[1],
      confidence_low = min(stats[2:3]), confidence_high = max(stats[2:3]),
      p_value = pvalue(model)[[term]], observations = nobs(model), eligible = nrow(data),
      exposed = sum(common$preprint), exposed_same_journal = sum(common$preprint * common$same_journal),
      families = uniqueN(common$focal_work_id), topics = uniqueN(common$focal_topic_id)
    )
  }
  ppml_result <- summarize(ppml, 'Percent difference in CJR', function(x) 100 * expm1(-x))
  rm(ppml); gc()
  linear <- feols(form, data = common, vcov = clusters, mem.clean = TRUE, notes = FALSE)
  stopifnot(nobs(linear) == ppml_result$observations, term %in% names(coef(linear)))
  rbind(ppml_result, summarize(linear, 'Change in same-journal advantage (percentage points)', function(x) 100 * x))
}

by_journal_date <- function(data, column) {
  timing <- data[[column]]
  out <- data[timing != 'Same month']
  out[, preprint := as.integer(timing[timing != 'Same month'] == 'Earlier month')]
  out
}

results <- list()
for (universe_name in c('full', 'scimago')) {
  data <- read_pair_sample(universe_name, pair_file, columns=columns)
  data[, `:=`(later_year = year(later_date), earlier_year = year(earlier_date),
              log_date_distance = log1p(publication_date_distance_days))]
  data[, c('later_date', 'earlier_date', 'publication_date_distance_days') := NULL]
  main <- by_journal_date(data, 'journal_timing')
  results[[length(results) + 1L]] <- fit_models(main, 'Journal cutoff', universe_name)
  if (universe_name == 'full') {
    results[[length(results) + 1L]] <- fit_models(
      main, 'Original fixed effects and controls', 'full',
      extra_controls = '+ bibliographic_coupling_cosine + shared_topic_jaccard', fixed_effects = ''
    )
    rm(main); gc()
    results[[length(results) + 1L]] <- fit_models(
      by_journal_date(data[earlier_year %between% c(2016L, 2019L)], 'journal_timing'),
      'Earlier journal publication 2016–2019', 'full'
    )
    results[[length(results) + 1L]] <- fit_models(
      by_journal_date(data, 'earliest_observed_timing'), 'Earlier of later posting or publication', 'full'
    )
    linked <- data[later_preprint_before_journal == TRUE & preprint_timing %in% c('Earlier month', 'Later month')]
    linked[, preprint := as.integer(preprint_timing == 'Earlier month')]
    results[[length(results) + 1L]] <- fit_models(linked, 'Both linked, later arXiv cutoff', 'full')
    rm(linked)
  }
  rm(data); gc()
}
output <- rbindlist(results)
fwrite(output, 'revision/analysis/arxiv_preprint_models.csv')
print(output)
