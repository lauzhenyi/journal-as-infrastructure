#!/usr/bin/env Rscript
# Report the pooled association for a doubling of early CJR (Appendix K).
library(data.table)
directory <- "results/cumulative_handoff"
points <- fread(file.path(directory, "joint_effj_cjr_handoff_results.csv"))
draws <- fread(file.path(directory, "joint_effj_cjr_handoff_bootstrap_draws.csv"))
pooled <- points[analytic_field == "pooled"]
stopifnot(!anyDuplicated(pooled$universe),
          !anyDuplicated(draws[, .(universe, repetition)]),
          setequal(draws$universe, pooled$universe))

per_doubling <- function(b) 100 * expm1(log(2) * b)
rows <- pooled[, .(universe, coefficient = b_early_log_cjr_to_later_cross_boundary,
                   percent_change = per_doubling(b_early_log_cjr_to_later_cross_boundary))]
intervals <- draws[, {
  b <- b_early_log_cjr_to_later_cross_boundary
  stopifnot(length(b) == 300L, all(is.finite(b)))
  limits <- quantile(per_doubling(b), c(0.025, 0.975), names = FALSE)
  .(lower_95 = limits[1], upper_95 = limits[2])
}, by = universe]
print(rows[intervals, on = "universe"])
