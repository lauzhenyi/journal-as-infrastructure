#!/usr/bin/env Rscript
# R1 C24 (step 2): later-uptake lineage model on the rebuilt Full OpenAlex panel.
# (a) refit the reported later-uptake model (corresponding-author FE; +2.24%, 773,760
#     lineages), originally written by estimate_later_uptake_0913.R in the parent project;
# (b) drop the corresponding-author FE (subfield-year + exact early lineage size FE,
#     SE clustered by subfield = OpenAlex topic) on all eligible lineages;
# (c) describe retained vs dropped (singleton-removed) lineages.
# Writes r2_c24_later_uptake_models.csv, r2_c24_retained_vs_dropped.csv,
# r2_c24_retained_lineages.parquet. Run from the project root.
suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest)})
setFixest_nthreads(4)
setDTthreads(4)
out <- "revision/analysis/claim_audit"
d <- as.data.table(read_parquet(file.path(out, "r2_c24_family_panel.parquet")))
d[, `:=`(
  topic_year_id = as.character(topic_year_id),
  corresponding_author_id = as.character(corresponding_author_id),
  topic_id = as.character(topic_id),
  early_member_factor = as.factor(early_member_count),
  log_late_members = log(late_member_count),
  log_eligible_late_citers = log(eligible_late_citers),
  log_early_total_ties = log1p(early_cross_ties + early_within_ties),
  any_early_tie = as.integer(early_cross_ties + early_within_ties > 0),
  log_early_cross_within_odds = log((early_cross_ties + 0.5) / (early_within_ties + 0.5)),
  log_early_opportunity_odds = log(cross_possible_pairs / within_possible_pairs)
)]
rhs <- paste("log_early_cross_within_odds + any_early_tie + log_early_total_ties +",
             "log_early_opportunity_odds + log_early_opportunities + log_late_members +",
             "log_early_member_prior_citations + log_max_early_member_prior_citations +",
             "log_authors + oa_value")
fit <- function(x, fe, cluster) {
  fepois(as.formula(paste("late_citers_with_handoff ~", rhs, "|", fe)), data = x,
         offset = ~log_eligible_late_citers, vcov = cluster,
         fixef.rm = "singleton", notes = FALSE)
}
record <- function(m, label, fe, cluster_label, input_rows) {
  term <- "log_early_cross_within_odds"
  b <- coef(m)[[term]]; s <- se(m)[[term]]
  e <- 100 * (exp(log(2) * (b + c(0, -1.96, 1.96) * s)) - 1)
  data.table(specification = label, fixed_effects = fe, cluster = cluster_label,
             coefficient = b, standard_error = s, percent_per_odds_doubling = e[1],
             ci_low = e[2], ci_high = e[3], input_lineages = input_rows,
             observations = nobs(m), converged = isTRUE(m$convStatus))
}
fe_author <- "topic_year_id + early_member_factor + corresponding_author_id"
fe_no_author <- "topic_year_id + early_member_factor"
res <- list()
m0 <- fit(d, fe_author, ~corresponding_author_id + topic_id)
res[[1]] <- record(m0, "(a) 0913 replication: author FE", fe_author, "author + topic", nrow(d))
retained <- d[obs(m0), work_id]
d[, retained := work_id %in% retained]
write_parquet(d[, .(work_id, retained)], file.path(out, "r2_c24_retained_lineages.parquet"))
m0b <- summary(m0, vcov = ~topic_id)
res[[2]] <- record(m0b, "(a) author FE, SE clustered by subfield only", fe_author, "topic", nrow(d))
rm(m0, m0b); gc()
m1 <- fit(d, fe_no_author, ~topic_id)
res[[3]] <- record(m1, "(b) no author FE, all eligible lineages", fe_no_author, "topic", nrow(d))
rm(m1); gc()
m2 <- fit(d[retained == TRUE], fe_no_author, ~topic_id)
res[[4]] <- record(m2, "(b') no author FE, lineages retained by author-FE model", fe_no_author,
                   "topic", sum(d$retained))
rm(m2); gc()
m3 <- fit(d[retained == FALSE], fe_no_author, ~topic_id)
res[[5]] <- record(m3, "(b'') no author FE, lineages dropped by author-FE model", fe_no_author,
                   "topic", sum(!d$retained))
rm(m3); gc()
res <- rbindlist(res)
fwrite(res, file.path(out, "r2_c24_later_uptake_models.csv"))
print(res)

# (c) retained vs dropped
d[, author_lineages := .N, by = corresponding_author_id]
d[, group := fifelse(retained, "retained", "dropped")]
num <- function(x, v) x[, .(measure = v, mean = mean(get(v), na.rm = TRUE),
                            median = as.numeric(median(get(v), na.rm = TRUE))), by = group]
vars <- c("eff_j", "log_eff_j", "early_member_count", "late_member_count", "eligible_late_citers",
          "early_cross_ties", "early_within_ties", "early_member_prior_citations", "citations_3y",
          "author_lineages", "cell_n", "publication_year")
d[, uptake_share := late_citers_with_handoff / eligible_late_citers]
d[, early_cross_share_of_ties := fifelse(early_cross_ties + early_within_ties > 0,
      early_cross_ties / (early_cross_ties + early_within_ties), NA_real_)]
vars <- c(vars, "uptake_share", "early_cross_share_of_ties")
desc <- rbindlist(lapply(vars, function(v) num(d, v)))
desc <- rbind(desc, d[, .(measure = "lineages", mean = .N, median = NA_real_), by = group])
desc <- rbind(desc, d[, .(measure = "share author appears once in raw panel",
                          mean = mean(author_lineages == 1), median = NA_real_), by = group])
fields <- d[, .N, by = .(group, analytic_field)]
fields[, share := N / sum(N), by = group]
fields <- fields[, .(group, measure = paste0("field share: ", analytic_field), mean = share,
                     median = NA_real_)]
desc <- rbind(desc, fields)
desc <- dcast(desc, measure ~ group, value.var = c("mean", "median"))
fwrite(desc, file.path(out, "r2_c24_retained_vs_dropped.csv"))
print(desc)
print(gc())
