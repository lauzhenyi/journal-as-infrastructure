#!/usr/bin/env Rscript
# Compare one- to three-year estimates on the same topic and starting years.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(4)
setDTthreads(4)
input_path <- "results/direct_outcome_gap/temporal_coordination_topic_year.parquet"
data <- as.data.table(read_parquet(input_path))
data[, topic_id := as.character(topic_id)]

context_columns <- c(
  "universe", "analytic_field", "publication_year", "topic_id",
  "log_eff_j", "log_cell_n", "top1_journal_share", "oa_share",
  "mean_log_authors", "mean_log_sjr"
)
topic_year <- unique(data[, ..context_columns])

counts <- dcast(
  data,
  universe + analytic_field + publication_year + topic_id ~ pair_type,
  value.var = c("tie_count", "possible_pairs")
)
topic_year <- merge(
  topic_year,
  counts,
  by = c("universe", "analytic_field", "publication_year", "topic_id"),
  all = FALSE
)
setorder(topic_year, universe, topic_id, publication_year)

build_horizon_data <- function(input_topic_year, horizon) {
  base_columns <- c(
    "universe", "analytic_field", "publication_year", "topic_id",
    "log_eff_j", "log_cell_n", "top1_journal_share", "oa_share",
    "mean_log_authors", "mean_log_sjr", "tie_count_within",
    "tie_count_cross", "possible_pairs_within", "possible_pairs_cross"
  )
  horizon_data <- copy(input_topic_year[, ..base_columns])
  setorder(horizon_data, universe, topic_id, publication_year)
  shifted_columns <- setdiff(
    base_columns,
    c("universe", "analytic_field", "topic_id")
  )
  for (column_name in shifted_columns) {
    horizon_data[
      , paste0("previous_", column_name) :=
        shift(get(column_name), n = horizon),
      by = .(universe, topic_id)
    ]
  }
  horizon_transitions <- horizon_data[
    !is.na(previous_publication_year) &
      publication_year == previous_publication_year + horizon
  ]
  horizon_transitions[, `:=`(
    horizon_years = horizon,
    transition_id = paste(
      universe, topic_id, publication_year, horizon, sep = "||"
    ),
    field_transition_id = paste(
      analytic_field, publication_year, sep = "||"
    ),
    delta_log_eff_j = log_eff_j - previous_log_eff_j,
    delta_log_cell_n = log_cell_n - previous_log_cell_n,
    delta_top1_journal_share =
      top1_journal_share - previous_top1_journal_share,
    delta_oa_share = oa_share - previous_oa_share,
    delta_mean_log_authors =
      mean_log_authors - previous_mean_log_authors,
    delta_mean_log_sjr = mean_log_sjr - previous_mean_log_sjr
  )]

  make_horizon_cell <- function(period_value, cross_value) {
    prefix <- ifelse(period_value == 0L, "previous_", "")
    boundary <- ifelse(cross_value == 1L, "cross", "within")
    output <- horizon_transitions[, .(
      universe,
      analytic_field,
      publication_year,
      topic_id,
      horizon_years,
      transition_id,
      field_transition_id,
      delta_log_eff_j,
      delta_log_cell_n,
      delta_top1_journal_share,
      delta_oa_share,
      delta_mean_log_authors,
      delta_mean_log_sjr,
      tie_count = get(paste0(prefix, "tie_count_", boundary)),
      possible_pairs = get(paste0(prefix, "possible_pairs_", boundary))
    )]
    output[, `:=`(
      period = period_value,
      is_cross_journal = cross_value,
      pair_type = boundary
    )]
    output
  }

  horizon_panel <- rbindlist(list(
    make_horizon_cell(0L, 0L),
    make_horizon_cell(0L, 1L),
    make_horizon_cell(1L, 0L),
    make_horizon_cell(1L, 1L)
  ))
  horizon_panel[
    , period_name := ifelse(period == 1L, "current", "previous")
  ]
  horizon_panel[, `:=`(
    boundary_period = paste(pair_type, period_name, sep = "||"),
    did_log_eff_j = period * is_cross_journal * delta_log_eff_j,
    did_log_cell_n = period * is_cross_journal * delta_log_cell_n,
    did_top1_journal_share =
      period * is_cross_journal * delta_top1_journal_share,
    did_oa_share = period * is_cross_journal * delta_oa_share,
    did_mean_log_authors =
      period * is_cross_journal * delta_mean_log_authors,
    did_mean_log_sjr = period * is_cross_journal * delta_mean_log_sjr,
    log_possible_pairs = log(possible_pairs)
  )]
  list(transitions = horizon_transitions, panel = horizon_panel)
}


panels <- lapply(1:3, function(h) {
  x <- build_horizon_data(topic_year, h)$panel
  x[, start_year := publication_year - h]
  x
})
keys <- c("universe", "topic_id", "start_year")
support <- Reduce(function(x, y) merge(x, y, by = keys), lapply(panels, function(p) unique(p[, ..keys])))
formula <- tie_count ~ did_log_eff_j + did_log_cell_n + did_top1_journal_share +
  did_oa_share + did_mean_log_authors + did_mean_log_sjr |
  transition_id^pair_type + transition_id^period + field_transition_id^boundary_period
trend_formula <- as.formula(paste(deparse1(formula), "+ topic_id^boundary_period"))
results <- list()
comparisons <- list()
for (u in unique(topic_year$universe)) {
  scores <- list()
  estimates <- list()
  common <- support[universe == u]
  repeat {
    retained <- lapply(panels, function(panel) {
      x <- panel[common, on = keys, nomatch = 0L]
      m <- fepois(trend_formula, x, offset = ~log(possible_pairs), vcov = ~topic_id,
                  fixef.rm = "perfect_fit", notes = FALSE)
      x[obs(m), .N, by = keys][N == 4L, ..keys]
    })
    next_common <- Reduce(function(a, b) merge(a, b, by = keys), retained)
    if (nrow(next_common) == nrow(common)) break
    common <- next_common
  }
  for (h in 1:3) {
    x <- panels[[h]][common, on = keys, nomatch = 0L]
    for (trend in c(FALSE, TRUE)) {
      m <- fepois(if (trend) trend_formula else formula, x, offset = ~log_possible_pairs,
                  vcov = ~topic_id, fixef.rm = "perfect_fit", notes = FALSE)
      b <- coef(m)[["did_log_eff_j"]]
      s <- se(m)[["did_log_eff_j"]]
      e <- 100 * expm1(log(2) * (b + c(0, -1.96, 1.96) * s))
      stopifnot(!isFALSE(m$convStatus), all(is.finite(e)), nobs(m) == 4L * nrow(common))
      if (trend) {
        j <- match("did_log_eff_j", names(coef(m)))
        scores[[h]] <- data.table(topic_id = x[obs(m), topic_id], score = drop(m$scores %*% m$cov.iid[, j]))
        estimates[[h]] <- b
      }
      results[[length(results) + 1L]] <- data.table(
        universe = u, horizon = h, topic_trends = trend, effect_percent = e[1],
        confidence_low = e[2], confidence_high = e[3], observations = nobs(m),
        eligible_start_years = nrow(common))
    }
  }
  for (h in 2:3) {
    score <- rbindlist(list(copy(scores[[1]])[, score := -score], scores[[h]]))
    s <- sqrt(sum(score[, .(score = sum(score)), by = topic_id]$score^2))
    b <- estimates[[h]] - estimates[[1]]
    e <- 100 * expm1(log(2) * (b + c(0, -1.96, 1.96) * s))
    comparisons[[length(comparisons) + 1L]] <- data.table(
      universe = u, horizon = h, reference_horizon = 1, effect_percent = e[1],
      confidence_low = e[2], confidence_high = e[3], p_value = 2 * pnorm(-abs(b / s)))
  }
}
fwrite(rbindlist(comparisons), "revision/analysis/claim_audit/horizon_trend_contrasts.csv")
fwrite(rbindlist(results), "revision/analysis/claim_audit/horizon_trends.csv")
