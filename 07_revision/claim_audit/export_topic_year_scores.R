#!/usr/bin/env Rscript
# Export influence weights for the main PPML coefficient on the log-CJR scale.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(4)
setDTthreads(4)
args <- commandArgs(TRUE)
u <- args[1]
d <- as.data.table(read_parquet("results/direct_outcome_gap/temporal_coordination_topic_year.parquet"))[universe == u]
d[, panel_id := paste(analytic_field, publication_year, topic_id)]
regressors <- c("log_eff_j", "log_cell_n", "top1_journal_share", "oa_share", "mean_log_authors", "mean_log_sjr")
for (r in regressors) d[, (paste0("cross_", r)) := is_cross_journal * get(r)]
terms <- paste0("cross_", regressors)
fe <- "panel_id + topic_id^pair_type + field_year_id^pair_type"
formula <- as.formula(paste("tie_count ~", paste(terms, collapse = " + "), "|", fe))
m <- fepois(formula, d, offset = ~log(possible_pairs), vcov = ~topic_id, fixef.rm = "perfect_fit", notes = FALSE)
stopifnot(!isFALSE(m$convStatus))
x <- d[obs(m)]
x[, mu := fitted(m)]
x[, `:=`(topic_boundary = paste(topic_id, pair_type), field_year_boundary = paste(field_year_id, pair_type))]
projected <- demean(as.matrix(x[, ..terms]), f = x[, .(panel_id, topic_boundary, field_year_boundary)],
                    weights = x$mu, tol = 1e-9, iter = 10000)
target <- match("cross_log_eff_j", names(coef(m)))
weight <- drop(projected %*% m$cov.iid[, target])
original <- drop(m$scores %*% m$cov.iid[, target])
stopifnot(max(abs(weight * (x$tie_count - x$mu) - original)) < 1e-7)
x[, `:=`(influence_weight = weight, rate = mu / possible_pairs, expected_topic_variance = sum(
  rowsum(original, topic_id, reorder = FALSE)^2
), coefficient = coef(m)[[target]])]
write_parquet(x[, .(analytic_field, publication_year, topic_id, is_cross_journal,
                   influence_weight, rate, expected_topic_variance, coefficient)], args[2])
