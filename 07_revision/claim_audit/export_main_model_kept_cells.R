#!/usr/bin/env Rscript
# Table S1 scope: record which Full OpenAlex subfield-year x boundary rows the
# main model keeps after singleton removal (20,548 rows). Run from project root.
source("revision/analysis/claim_audit/main_model_helpers.R")
panel <- prepare_panel(read_parquet("results/direct_outcome_gap/temporal_coordination_topic_year.parquet"))
x <- panel[universe == "full" & !is.na(mean_log_sjr)]
m <- fepois(tie_count ~ is_cross_journal + is_cross_journal:log_eff_j + is_cross_journal:log_cell_n +
              is_cross_journal:top1_journal_share + is_cross_journal:oa_share +
              is_cross_journal:mean_log_authors + is_cross_journal:mean_log_sjr |
              panel_id + topic_id^pair_type + field_year_id^pair_type,
            offset = ~log_possible_pairs, data = x, vcov = ~topic_id, fixef.rm = "singleton", notes = FALSE)
x[, kept := FALSE]
x[obs(m), kept := TRUE]
cat("rows", nrow(x), "kept", sum(x$kept), "\n")
write_parquet(x[, .(universe, analytic_field, publication_year, topic_id, pair_type, kept,
                    tie_count, possible_pairs, focal_families)],
              "revision/analysis/claim_audit/r2_s1_kept_cells.parquet")
