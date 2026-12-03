#!/usr/bin/env python3
"""R1 C13: bias-corrected (unbiased) EffJ for every subfield-year cell.

Plug-in:   EffJ      = N^2 / sum_j n_j^2          (= 1 / sum_j s_j^2)
Unbiased:  EffJ_corr = N(N-1) / sum_j n_j(n_j-1)  (inverse of the unbiased
           Simpson concentration estimator sum n_j(n_j-1) / [N(N-1)])

Journal counts come from journal_analysis.duckdb `articles` (the same article
table used by 07_07 to recompute EffJ). The plug-in value is checked against
log_eff_j in the archived main panel. Output: r2_c13_effj_by_cell.parquet.
Run from the project root.
"""
from pathlib import Path
import duckdb

ROOT = Path.cwd()
DATA = ROOT / "revision/analysis/data"
OUT = ROOT / "revision/analysis/claim_audit"
PANEL = ROOT / "results/direct_outcome_gap/temporal_coordination_topic_year.parquet"

c = duckdb.connect()
c.execute("SET threads=4; SET memory_limit='16GB'; SET preserve_insertion_order=false")
c.execute(f"ATTACH '{DATA}/journal_analysis.duckdb' AS p (READ_ONLY)")
c.execute(f"""
CREATE TABLE cell AS
WITH j AS (
  SELECT universe, analytic_field, publication_year, topic_id, source_id, count(*) n
  FROM p.articles GROUP BY ALL)
SELECT universe, analytic_field, publication_year, topic_id,
       sum(n) n_articles, count(*) n_journals,
       ln(sum(n)*sum(n)/sum(n*n)) log_eff_j_plugin,
       ln(sum(n)*(sum(n)-1)/nullif(sum(n*(n-1)),0)) log_eff_j_unbiased,
       sum(n*(n-1)) = 0 AS all_singleton_journals
FROM j GROUP BY ALL""")
c.execute(f"""
CREATE TABLE out AS
SELECT k.universe, k.analytic_field, k.publication_year, k.topic_id,
       k.log_eff_j AS log_eff_j_panel, cell.* EXCLUDE (universe, analytic_field, publication_year, topic_id)
FROM (SELECT DISTINCT universe, analytic_field, publication_year, topic_id, log_eff_j
      FROM read_parquet('{PANEL}')) k
LEFT JOIN cell USING (universe, analytic_field, publication_year, topic_id)""")
print(c.execute("""
SELECT universe, count(*) cells, count(log_eff_j_plugin) AS matched_cells,
       max(abs(log_eff_j_plugin - log_eff_j_panel)) max_abs_diff_plugin_vs_panel,
       count(*) FILTER (WHERE all_singleton_journals) cells_unbiased_undefined,
       corr(log_eff_j_panel, log_eff_j_unbiased) corr_log,
       corr(exp(log_eff_j_panel), exp(log_eff_j_unbiased)) corr_level,
       avg(log_eff_j_unbiased - log_eff_j_panel) mean_log_diff,
       max(log_eff_j_unbiased - log_eff_j_panel) max_log_diff,
       median(n_articles) median_n
FROM out GROUP BY universe ORDER BY universe""").fetchdf().to_string(index=False))
c.execute(f"COPY out TO '{OUT}/r2_c13_effj_by_cell.parquet' (FORMAT PARQUET)")
