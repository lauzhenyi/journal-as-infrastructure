#!/usr/bin/env python3
"""Table S1 scope: counts for the main estimation population (focal years 2016-2023).

Table S1 (source_code/06_figure_and_reporting/06_02_build_sample_descriptives.py,
sample_flow_query) defines, for universe = 'full':
  source_papers          rows of six_base (2015-2023)
  journals               distinct six_base source_id
  focal_papers           rows of conversation_focal_six (author-institution assignment)
  analytic_families      rows of temporal_coordination_opportunities_six
                         (focal papers with 2-20 follow-ons and >= 1 ordered opportunity)
  follow_on_memberships  rows of temporal_coordination_members_six
                         (FOLLOW-ON memberships only; focal paper not counted; includes
                         families with no ordered opportunity, e.g. all same-date)
  citation_opportunities / realized_citations   sums from the topic-year panel (2016-2023)
Field rows join focal papers to conversation_focal_six for the field.

The temporal_coordination_* tables were rebuilt by build_later_uptake_lineages.py
(tc_members, tc_opportunities, tc_realized in the scratch DuckDB); their totals
reproduce Table S1 (4,469,511 / 25,523,791).

Rows written to r2_s1_main_population_counts.csv (scope column):
  S1_as_published            Table S1 definition, all focal years 2015-2023 (check)
  S1_definition_2016_2023    same definition, focal years 2016-2023
  main_panel_cells           families in subfield-year cells of the main panel
                             (cell_n >= 20, within > 0 and cross > 0 in the cell)
  main_model_after_singletons  families in rows kept by the main fepois (20,548 rows)
Run from the project root after export_main_model_kept_cells.R.
"""
from pathlib import Path
import duckdb

ROOT = Path.cwd()
OUT = ROOT / "revision/analysis/claim_audit"
PANEL = ROOT / "results/direct_outcome_gap/temporal_coordination_topic_year.parquet"
ORIGINAL = "/Volumes/Extreme SSD 1/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb"
c = duckdb.connect("/private/tmp/r2_claim_audit_scratch.duckdb", read_only=True)
c.execute("SET threads=4; SET memory_limit='12GB'")
c.execute(f"ATTACH '{ORIGINAL}' AS o (READ_ONLY)")

c.execute(f"""
CREATE TEMP TABLE fam AS
SELECT op.focal_work_id, f.analytic_field AS s1_field, f.focal_year,
       a.analytic_field, a.publication_year, a.topic_id, a.cell_n,
       op.within_possible_pairs + op.cross_possible_pairs AS opportunities,
       coalesce(r.within_ties + r.cross_ties, 0) AS realized,
       m.n_members
FROM tc_opportunities op
LEFT JOIN o.conversation_focal_six f ON f.focal_work_id = op.focal_work_id
LEFT JOIN o.analysis_articles a ON a.universe = 'full' AND a.work_id = op.focal_work_id
LEFT JOIN tc_realized r ON r.focal_work_id = op.focal_work_id
JOIN (SELECT focal_work_id, count(*) n_members FROM tc_members GROUP BY 1) m
  ON m.focal_work_id = op.focal_work_id""")
c.execute(f"""CREATE TEMP TABLE cells AS SELECT DISTINCT analytic_field, publication_year, topic_id
              FROM read_parquet('{PANEL}') WHERE universe = 'full'""")
c.execute(f"""CREATE TEMP TABLE kept AS SELECT analytic_field, publication_year, topic_id, pair_type,
              tie_count, possible_pairs FROM read_parquet('{OUT}/r2_s1_kept_cells.parquet') WHERE kept""")

field_order = """CASE analytic_field WHEN 'biology' THEN 1 WHEN 'chemistry' THEN 2 WHEN 'geology' THEN 3
  WHEN 'materials_science' THEN 4 WHEN 'medicine' THEN 5 WHEN 'physics' THEN 6 ELSE 7 END"""


def s1_rows(scope, year_min):
    # Members table counts follow-on rows (also families without ordered opportunities).
    return f"""
    WITH src AS (SELECT CASE WHEN grouping(analytic_field) = 1 THEN 'total' ELSE coalesce(analytic_field, 'unassigned') END analytic_field, count(*) source_papers,
                   count(DISTINCT source_id) journals FROM o.six_base WHERE publication_year >= {year_min}
                 GROUP BY GROUPING SETS ((analytic_field), ())),
    foc AS (SELECT CASE WHEN grouping(analytic_field) = 1 THEN 'total' ELSE coalesce(analytic_field, 'unassigned') END analytic_field, count(*) focal_papers
            FROM o.conversation_focal_six WHERE focal_year >= {year_min}
            GROUP BY GROUPING SETS ((analytic_field), ())),
    fam_agg AS (SELECT CASE WHEN grouping(s1_field) = 1 THEN 'total' ELSE coalesce(s1_field, 'unassigned') END analytic_field, count(*) analytic_families
            FROM fam WHERE focal_year >= {year_min} GROUP BY GROUPING SETS ((s1_field), ())),
    mem AS (SELECT CASE WHEN grouping(f.analytic_field) = 1 THEN 'total' ELSE coalesce(f.analytic_field, 'unassigned') END analytic_field, count(*) follow_on_memberships
            FROM tc_members m JOIN o.conversation_focal_six f USING (focal_work_id)
            WHERE f.focal_year >= {year_min} GROUP BY GROUPING SETS ((f.analytic_field), ())),
    opp AS (SELECT CASE WHEN grouping(analytic_field) = 1 THEN 'total' ELSE coalesce(analytic_field, 'unassigned') END analytic_field, sum(possible_pairs) citation_opportunities,
              sum(tie_count) realized_citations FROM read_parquet('{PANEL}') WHERE universe = 'full'
            GROUP BY GROUPING SETS ((analytic_field), ()))
    SELECT '{scope}' AS scope_name, * FROM src JOIN foc USING (analytic_field) JOIN fam_agg USING (analytic_field)
      JOIN mem USING (analytic_field) JOIN opp USING (analytic_field)"""


def panel_rows(scope, kept_only):
    join = ("JOIN (SELECT DISTINCT analytic_field, publication_year, topic_id FROM kept) k "
            "USING (analytic_field, publication_year, topic_id)") if kept_only else \
           "JOIN cells USING (analytic_field, publication_year, topic_id)"
    opp_source = "kept" if kept_only else f"(SELECT * FROM read_parquet('{PANEL}') WHERE universe = 'full')"
    return f"""
    WITH src AS (SELECT CASE WHEN grouping(analytic_field) = 1 THEN 'total' ELSE coalesce(analytic_field, 'unassigned') END analytic_field, count(*) source_papers,
                   count(DISTINCT source_id) journals FROM o.six_base WHERE publication_year >= 2016
                 GROUP BY GROUPING SETS ((analytic_field), ())),
    foc AS (SELECT CASE WHEN grouping(analytic_field) = 1 THEN 'total' ELSE coalesce(analytic_field, 'unassigned') END analytic_field, count(*) focal_papers
            FROM o.conversation_focal_six WHERE focal_year >= 2016 GROUP BY GROUPING SETS ((analytic_field), ())),
    fam_agg AS (SELECT CASE WHEN grouping(analytic_field) = 1 THEN 'total' ELSE coalesce(analytic_field, 'unassigned') END analytic_field, count(*) analytic_families,
              sum(n_members) follow_on_memberships, sum(opportunities) family_opportunities,
              sum(realized) family_realized
            FROM fam {join} GROUP BY GROUPING SETS ((analytic_field), ())),
    opp AS (SELECT CASE WHEN grouping(analytic_field) = 1 THEN 'total' ELSE coalesce(analytic_field, 'unassigned') END analytic_field, sum(possible_pairs) citation_opportunities,
              sum(tie_count) realized_citations FROM {opp_source} GROUP BY GROUPING SETS ((analytic_field), ()))
    SELECT '{scope}' AS scope_name, src.*, foc.focal_papers, fam_agg.analytic_families, fam_agg.follow_on_memberships,
           opp.citation_opportunities, opp.realized_citations,
           fam_agg.family_opportunities, fam_agg.family_realized
    FROM src JOIN foc USING (analytic_field) JOIN fam_agg USING (analytic_field) JOIN opp USING (analytic_field)"""


parts = [c.execute(s1_rows("S1_as_published", 2015)).fetchdf(),
         c.execute(s1_rows("S1_definition_2016_2023", 2016)).fetchdf(),
         c.execute(panel_rows("main_panel_cells", False)).fetchdf(),
         c.execute(panel_rows("main_model_after_singletons", True)).fetchdf()]
import pandas as pd
d = pd.concat(parts, ignore_index=True)
order = {"biology": 1, "chemistry": 2, "geology": 3, "materials_science": 4, "medicine": 5, "physics": 6, "total": 7}
d["o"] = d.analytic_field.map(order)
d = d.sort_values(["scope_name", "o"], key=lambda s: s if s.name == "o" else s.map(
    {"S1_as_published": 0, "S1_definition_2016_2023": 1, "main_panel_cells": 2, "main_model_after_singletons": 3})).drop(columns="o")
d["memberships_incl_focal"] = d.analytic_families + d.follow_on_memberships
d.to_csv(OUT / "r2_s1_main_population_counts.csv", index=False)
pd.set_option("display.width", 250)
print(d.to_string(index=False))
