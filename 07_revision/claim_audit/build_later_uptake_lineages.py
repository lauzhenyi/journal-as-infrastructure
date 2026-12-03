#!/usr/bin/env python3
"""R1 C24 (step 1): rebuild the Full OpenAlex lineage panel behind the
773,760 / 1,223,129 lineage counts.

The 1,223,129 -> 773,760 counts are the raw and singleton-filtered rows of the
focal-research-lineage (later-uptake) model in
source_code/04_later_citations/04_02 and 04_05, whose input
results/cumulative_handoff/cumulative_handoff_family_panel.parquet no longer
exists. This script re-runs the SQL of
  source_code/03_main_analysis/03_01_build_topic_year_citation_pairs.py
    (temporal_coordination_members/opportunities/realized, horizon 3, 2-20)
  source_code/04_later_citations/04_01_build_later_citation_panels.py
    (cumulative_handoff_* tables and the family panel)
for universe = 'full' only, against the original read-only database. The only
deliberate deviation: early-member prior citations are read from
revision/analysis/data/work_metadata.parquet (same OpenAlex
citation_counts_by_year field) instead of scanning the 35 GB raw analytic_work
files; the raw row count is checked against 1,223,129.

Intermediate tables are kept in a scratch DuckDB under /private/tmp so that
count_main_population.py can reuse them. Outputs (claim_audit):
  r2_c24_family_panel.parquet  (one row per raw lineage, 04_01 columns)
Run from the project root.
"""
import os
import time
from pathlib import Path

import duckdb

ROOT = Path.cwd()
DATA = ROOT / "revision/analysis/data"
OUT = ROOT / "revision/analysis/claim_audit"
ORIGINAL = os.environ.get(
    "JOURNAL_STRUCTURE_DATABASE",
    "/Volumes/Extreme SSD 1/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb",
)
SCRATCH = "/private/tmp/r2_claim_audit_scratch.duckdb"
SPILL = "/private/tmp/r2_claim_audit_spill"
os.makedirs(SPILL, exist_ok=True)

c = duckdb.connect(SCRATCH)
c.execute("SET threads=4")
c.execute("SET memory_limit='12GB'")
c.execute(f"SET temp_directory='{SPILL}'")
c.execute("SET max_temp_directory_size='150GB'")
c.execute("SET preserve_insertion_order=false")
c.execute(f"ATTACH '{ORIGINAL}' AS o (READ_ONLY)")


def stage(name, query):
    start = time.time()
    c.execute(f"CREATE OR REPLACE TABLE {name} AS {query}")
    n = c.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
    print(f"{name}: {n:,} rows in {time.time() - start:.1f}s", flush=True)


# ---- 03_01: temporally eligible 3-year families with 2-20 follow-ons ----
stage("tc_members", """
WITH clean AS (
  SELECT universe, focal_work_id, citing_work_id, citing_date, citing_source_id,
         COUNT(*) OVER (PARTITION BY universe, focal_work_id) AS clean_family_size
  FROM o.conversation_family_horizon_six
  WHERE universe = 'full' AND horizon = 3
    AND citing_date IS NOT NULL AND citing_source_id IS NOT NULL
    AND (EXTRACT(month FROM citing_date) <> 1 OR EXTRACT(day FROM citing_date) <> 1))
SELECT * FROM clean WHERE clean_family_size BETWEEN 2 AND 20""")

stage("tc_opportunities", """
SELECT later.universe, later.focal_work_id,
  COUNT(*) FILTER (WHERE later.citing_source_id = earlier.citing_source_id) AS within_possible_pairs,
  COUNT(*) FILTER (WHERE later.citing_source_id <> earlier.citing_source_id) AS cross_possible_pairs
FROM tc_members later JOIN tc_members earlier
  ON later.universe = earlier.universe AND later.focal_work_id = earlier.focal_work_id
 AND later.citing_date > earlier.citing_date
GROUP BY later.universe, later.focal_work_id""")

stage("tc_realized", """
SELECT pair.universe, pair.focal_work_id,
  COUNT(*) FILTER (WHERE later.citing_source_id = earlier.citing_source_id) AS within_ties,
  COUNT(*) FILTER (WHERE later.citing_source_id <> earlier.citing_source_id) AS cross_ties
FROM o.conversation_pair_horizon_six pair
JOIN tc_members later ON pair.universe = later.universe AND pair.focal_work_id = later.focal_work_id
 AND pair.later_work_id = later.citing_work_id
JOIN tc_members earlier ON pair.universe = earlier.universe AND pair.focal_work_id = earlier.focal_work_id
 AND pair.earlier_work_id = earlier.citing_work_id
WHERE pair.universe = 'full' AND pair.horizon = 3 AND later.citing_date > earlier.citing_date
GROUP BY pair.universe, pair.focal_work_id""")
print(c.execute("""SELECT (SELECT count(*) FROM tc_opportunities) families_with_opportunities,
  (SELECT count(*) FROM tc_members) memberships,
  (SELECT sum(within_possible_pairs+cross_possible_pairs) FROM tc_opportunities) opportunities,
  (SELECT sum(within_ties+cross_ties) FROM tc_realized) realized""").fetchdf().to_string(index=False), flush=True)

# ---- 04_01: early (years t..t+2) and late (years t+3..t+4) members ----
stage("ch_early", """
SELECT m.* FROM tc_members m JOIN o.analysis_articles a
  ON m.universe = a.universe AND m.focal_work_id = a.work_id
WHERE a.publication_year BETWEEN 2015 AND 2021""")

stage("ch_late", """
SELECT DISTINCT f.universe, f.focal_work_id, f.citing_work_id, f.citing_date, f.citing_source_id
FROM o.conversation_family_horizon_six f
JOIN (SELECT DISTINCT universe, focal_work_id FROM ch_early) e
  ON f.universe = e.universe AND f.focal_work_id = e.focal_work_id
WHERE f.universe = 'full' AND f.horizon = 5 AND f.citing_year - f.focal_year BETWEEN 3 AND 4
  AND f.citing_date IS NOT NULL AND f.citing_source_id IS NOT NULL
  AND (EXTRACT(month FROM f.citing_date) <> 1 OR EXTRACT(day FROM f.citing_date) <> 1)""")

stage("ch_visibility", f"""
WITH w AS (SELECT work_id, citation_counts_by_year FROM read_parquet('{DATA}/work_metadata.parquet'))
SELECT early.universe, early.focal_work_id,
  SUM(COALESCE(LIST_SUM(LIST_TRANSFORM(w.citation_counts_by_year, x ->
      CASE WHEN x.year <= focal.publication_year + 2 THEN x.cited_by_count ELSE 0 END)), 0))
      AS early_member_prior_citations,
  MAX(COALESCE(LIST_SUM(LIST_TRANSFORM(w.citation_counts_by_year, x ->
      CASE WHEN x.year <= focal.publication_year + 2 THEN x.cited_by_count ELSE 0 END)), 0))
      AS max_early_member_prior_citations
FROM ch_early early
JOIN o.analysis_articles focal ON early.universe = focal.universe AND early.focal_work_id = focal.work_id
JOIN w ON early.citing_work_id = w.work_id
GROUP BY early.universe, early.focal_work_id""")
print(c.execute("""SELECT count(DISTINCT e.citing_work_id) early_works,
  count(DISTINCT e.citing_work_id) FILTER (WHERE w.work_id IS NULL) early_works_missing_metadata
FROM ch_early e LEFT JOIN read_parquet('""" + str(DATA) + """/work_metadata.parquet') w
  ON e.citing_work_id = w.work_id""").fetchdf().to_string(index=False), flush=True)

stage("ch_opportunities", """
SELECT late.universe, late.focal_work_id,
  CASE WHEN late.citing_source_id = early.citing_source_id THEN 'within' ELSE 'cross' END pair_type,
  COUNT(*) possible_handoffs
FROM ch_late late JOIN ch_early early
  ON late.universe = early.universe AND late.focal_work_id = early.focal_work_id
GROUP BY ALL""")

stage("ch_realized_late_citers", """
SELECT DISTINCT pair.universe, pair.focal_work_id, pair.later_work_id,
  CASE WHEN late.citing_source_id = early.citing_source_id THEN 'within' ELSE 'cross' END pair_type
FROM o.conversation_pair_horizon_six pair
JOIN ch_late late ON pair.universe = late.universe AND pair.focal_work_id = late.focal_work_id
 AND pair.later_work_id = late.citing_work_id
JOIN ch_early early ON pair.universe = early.universe AND pair.focal_work_id = early.focal_work_id
 AND pair.earlier_work_id = early.citing_work_id
WHERE pair.universe = 'full' AND pair.horizon = 5""")

stage("ch_realized", """
SELECT pair.universe, pair.focal_work_id,
  CASE WHEN late.citing_source_id = early.citing_source_id THEN 'within' ELSE 'cross' END pair_type,
  COUNT(*) realized_handoffs
FROM o.conversation_pair_horizon_six pair
JOIN ch_late late ON pair.universe = late.universe AND pair.focal_work_id = late.focal_work_id
 AND pair.later_work_id = late.citing_work_id
JOIN ch_early early ON pair.universe = early.universe AND pair.focal_work_id = early.focal_work_id
 AND pair.earlier_work_id = early.citing_work_id
WHERE pair.universe = 'full' AND pair.horizon = 5
GROUP BY ALL""")

stage("ch_family_panel", """
WITH handoff AS (
  SELECT op.universe, op.focal_work_id,
    SUM(op.possible_handoffs) possible_handoffs,
    SUM(COALESCE(r.realized_handoffs, 0)) realized_handoffs,
    SUM(op.possible_handoffs) FILTER (WHERE op.pair_type = 'cross') cross_possible_handoffs,
    SUM(COALESCE(r.realized_handoffs, 0)) FILTER (WHERE op.pair_type = 'cross') cross_realized_handoffs,
    SUM(op.possible_handoffs) FILTER (WHERE op.pair_type = 'within') within_possible_handoffs,
    SUM(COALESCE(r.realized_handoffs, 0)) FILTER (WHERE op.pair_type = 'within') within_realized_handoffs
  FROM ch_opportunities op LEFT JOIN ch_realized r
    ON op.universe = r.universe AND op.focal_work_id = r.focal_work_id AND op.pair_type = r.pair_type
  GROUP BY op.universe, op.focal_work_id),
member_counts AS (
  SELECT e.universe, e.focal_work_id,
    COUNT(DISTINCT e.citing_work_id) early_member_count,
    COUNT(DISTINCT l.citing_work_id) late_member_count
  FROM ch_early e JOIN ch_late l ON e.universe = l.universe AND e.focal_work_id = l.focal_work_id
  GROUP BY ALL),
late_outcome AS (
  SELECT l.universe, l.focal_work_id,
    COUNT(DISTINCT l.citing_work_id) eligible_late_citers,
    COUNT(DISTINCT r.later_work_id) late_citers_with_handoff
  FROM ch_late l LEFT JOIN ch_realized_late_citers r
    ON l.universe = r.universe AND l.focal_work_id = r.focal_work_id AND l.citing_work_id = r.later_work_id
  GROUP BY ALL)
SELECT a.universe, a.work_id, a.analytic_field, a.publication_year, a.topic_id,
  CONCAT(a.universe, '|', a.analytic_field, '|', a.publication_year, '|', a.topic_id) topic_year_id,
  a.corresponding_author_id, a.corresponding_institution_id, a.citations_3y,
  a.eff_j, a.log_eff_j, LN(a.cell_n) log_cell_n, a.cell_n, a.field_year_id, a.log_authors, a.oa_value,
  mc.early_member_count, mc.late_member_count,
  lo.eligible_late_citers, lo.late_citers_with_handoff,
  v.early_member_prior_citations, v.max_early_member_prior_citations,
  LN(1 + v.early_member_prior_citations) log_early_member_prior_citations,
  LN(1 + v.max_early_member_prior_citations) log_max_early_member_prior_citations,
  h.* EXCLUDE (universe, focal_work_id),
  eo.cross_possible_pairs, eo.within_possible_pairs,
  COALESCE(er.cross_ties, 0) early_cross_ties, COALESCE(er.within_ties, 0) early_within_ties,
  LN((COALESCE(er.cross_ties, 0) + 0.5) / (eo.cross_possible_pairs + 1.0)) log_early_cross_rate,
  LN((COALESCE(er.within_ties, 0) + 0.5) / (eo.within_possible_pairs + 1.0)) log_early_within_rate,
  LN(eo.cross_possible_pairs + eo.within_possible_pairs) log_early_opportunities,
  LN(h.possible_handoffs) log_handoff_opportunities
FROM handoff h
JOIN o.analysis_articles a ON h.universe = a.universe AND h.focal_work_id = a.work_id
JOIN member_counts mc ON h.universe = mc.universe AND h.focal_work_id = mc.focal_work_id
JOIN late_outcome lo ON h.universe = lo.universe AND h.focal_work_id = lo.focal_work_id
JOIN ch_visibility v ON h.universe = v.universe AND h.focal_work_id = v.focal_work_id
JOIN tc_opportunities eo ON h.universe = eo.universe AND h.focal_work_id = eo.focal_work_id
LEFT JOIN tc_realized er ON h.universe = er.universe AND h.focal_work_id = er.focal_work_id
WHERE a.corresponding_author_id IS NOT NULL AND a.corresponding_institution_id IS NOT NULL
  AND eo.cross_possible_pairs > 0 AND eo.within_possible_pairs > 0 AND h.possible_handoffs > 0""")

print(c.execute("""SELECT count(*) raw_lineages, sum(early_member_count) early_memberships,
  sum(eligible_late_citers) eligible_later_papers, sum(late_citers_with_handoff) later_citing_early,
  sum(possible_handoffs) possible_handoffs, sum(realized_handoffs) realized_handoffs
FROM ch_family_panel""").fetchdf().to_string(index=False), flush=True)
print("Targets (later_uptake_descriptives_by_field.csv): 1,223,129 / 11,031,768 / 9,506,328 / 4,180,947 / 104,076,562 / 7,887,043", flush=True)
c.execute(f"COPY ch_family_panel TO '{OUT}/r2_c24_family_panel.parquet' (FORMAT PARQUET, COMPRESSION ZSTD)")
c.close()
