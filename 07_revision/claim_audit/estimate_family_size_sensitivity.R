#!/usr/bin/env Rscript
# Compare family sizes using the same topic-year exposures and fixed effects.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(3)
setDTthreads(3)
directory <- "revision/analysis/claim_audit"
d <- as.data.table(read_parquet("revision/analysis/data/families_all.parquet", col_select = all_of(c(
  "universe", "analytic_field", "publication_year", "topic_id", "member_count", "log_eff_j", "cell_n",
  "top1_journal_share", "oa_share", "mean_log_authors", "mean_log_sjr",
  "within_ties", "cross_ties", "within_possible_pairs", "cross_possible_pairs"))))
d <- d[publication_year >= 2016 & member_count >= 2]
d[, size := cut(member_count, c(1, 5, 10, 20, 47, Inf), labels = c("2-5", "6-10", "11-20", "21-47", "48+"))]
d <- d[, .(families = .N,
           log_eff_j = first(log_eff_j), log_cell_n = log(first(cell_n)),
           top1_journal_share = first(top1_journal_share), oa_share = first(oa_share),
           mean_log_authors = first(mean_log_authors), mean_log_sjr = first(mean_log_sjr),
           within_ties = sum(within_ties), cross_ties = sum(cross_ties),
           within_possible_pairs = sum(within_possible_pairs), cross_possible_pairs = sum(cross_possible_pairs)),
       by = .(universe, analytic_field, publication_year, topic_id, size)]
d <- melt(d, measure.vars = list(c("within_ties", "cross_ties"), c("within_possible_pairs", "cross_possible_pairs")),
          variable.name = "pair_type", value.name = c("tie_count", "possible_pairs"))
d[, `:=`(is_cross_journal = as.integer(pair_type) - 1L,
         panel_id = paste(analytic_field, publication_year, topic_id), field_year_id = paste(analytic_field, publication_year))]
formula <- tie_count ~ is_cross_journal:log_eff_j + is_cross_journal:log_cell_n +
  is_cross_journal:top1_journal_share + is_cross_journal:oa_share +
  is_cross_journal:mean_log_authors + is_cross_journal:mean_log_sjr |
  panel_id + topic_id^pair_type + field_year_id^pair_type
results <- list()
for (u in unique(d$universe)) {
  for (label in levels(d$size)) {
    x <- d[universe == u & size == label]
    total_families <- sum(x[is_cross_journal == 0, families])
    total_opportunities <- sum(x$possible_pairs)
    x <- x[possible_pairs > 0]
    model <- fepois(formula, x, offset = ~log(possible_pairs), vcov = ~topic_id,
                    fixef.rm = "perfect_fit", notes = FALSE)
    b <- coef(model)[["is_cross_journal:log_eff_j"]]
    s <- se(model)[["is_cross_journal:log_eff_j"]]
    effects <- 100 * expm1(log(2) * (b + c(0, -1.96, 1.96) * s))
    stopifnot(!isFALSE(model$convStatus), all(is.finite(effects)))
    results[[length(results) + 1L]] <- data.table(
      universe = u, family_size = label, effect_percent = effects[1], confidence_low = effects[2],
      confidence_high = effects[3], observations = nobs(model), families = total_families,
      total_opportunities, model_opportunities = sum(x[obs(model), possible_pairs])
    )
  }
}
fwrite(rbindlist(results), file.path(directory, "family_size_sensitivity.csv"))
