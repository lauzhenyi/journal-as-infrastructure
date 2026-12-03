#!/usr/bin/env python3
"""R1 C33: exclude open-access mega-journals, following the MDPI pipeline.

Copies the 'exclude_mdpi' branch of
source_code/07_revision/07_07_build_journal_sensitivity_panels.py (articles,
members, counts, context, panel) with the predicate swapped from
publisher <> 'MDPI AG' to "source not in the mega-journal list". Focal and
follow-on sources are restricted jointly; family eligibility (2-20) and EffJ are
recomputed. Tables are written to a scratch DuckDB (not sensitivity.duckdb).
Mega-journals are matched by ISSN in the raw OpenAlex source dimension and
then by OpenAlex source id. Outputs: r2_c33_megajournal_matches.csv,
r2_c33_megajournal_shares.csv, r2_c33_exclude_megajournals_panel.parquet.
"""
import os
import time
from pathlib import Path

import duckdb

ROOT = Path.cwd()
D = ROOT / "revision/analysis/data"
OUT = ROOT / "revision/analysis/claim_audit"
ORIGINAL = "/Volumes/Extreme SSD 1/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb"
SOURCES = "/Volumes/Extreme SSD 1/openalex_20260203/analytic_source_dim/*.parquet"
SPILL = "/private/tmp/r2_claim_audit_spill"
os.makedirs(SPILL, exist_ok=True)

MEGA_ISSN = {  # journal: ISSNs (print and electronic)
    "PLOS ONE": ["1932-6203"], "Scientific Reports": ["2045-2322"],
    "Medicine (Baltimore)": ["0025-7974", "1536-5964"], "BMJ Open": ["2044-6055"],
    "Heliyon": ["2405-8440"], "IEEE Access": ["2169-3536"], "PeerJ": ["2167-8359"],
    "AIP Advances": ["2158-3226"], "RSC Advances": ["2046-2069"], "ACS Omega": ["2470-1343"],
    "Royal Society Open Science": ["2054-5703"], "SpringerPlus": ["2193-1801"],
    "F1000Research": ["2046-1402"], "Biology Open": ["2046-6390"], "FEBS Open Bio": ["2211-5463"],
    "Cureus": ["2168-8184"],
}

c = duckdb.connect("/private/tmp/r2_claim_audit_scratch.duckdb")
c.execute("SET threads=4; SET memory_limit='8GB'; SET preserve_insertion_order=false")
c.execute(f"SET temp_directory='{SPILL}'; SET max_temp_directory_size='150GB'")
c.execute(f"ATTACH '{D}/journal_analysis.duckdb' AS p (READ_ONLY)")
c.execute(f"ATTACH '{ORIGINAL}' AS original (READ_ONLY)")


def stage(name, q):
    start = time.time()
    c.execute(f"CREATE OR REPLACE TABLE {name} AS {q}")
    print(name, c.execute(f"SELECT count(*) FROM {name}").fetchone()[0], round(time.time() - start, 1), flush=True)


values = ", ".join(f"('{j}', '{i}')" for j, l in MEGA_ISSN.items() for i in l)
stage("mega_sources", f"""
WITH wanted(journal, issn) AS (VALUES {values})
SELECT DISTINCT w.journal, regexp_extract(s.id, 'S[0-9]+$') sid, s.display_name, s.issn_l, s.works_count
FROM wanted w JOIN read_parquet('{SOURCES}') s
  ON list_contains(s.issn, w.issn) OR s.issn_l = w.issn""")
c.execute(f"COPY (SELECT journal, sid, display_name, issn_l, works_count FROM mega_sources ORDER BY journal) TO '{OUT}/r2_c33_megajournal_matches.csv' (HEADER)")
print(c.execute("SELECT * FROM mega_sources ORDER BY journal").fetchdf().to_string(index=False), flush=True)
missing = set(MEGA_ISSN) - {r[0] for r in c.execute("SELECT journal FROM mega_sources").fetchall()}
print("Unmatched journals:", missing or "none", flush=True)

# Shares in the article population (focal papers) and in follow-on memberships.
c.execute(f"""COPY (
WITH a AS (SELECT universe, publication_year >= 2016 AS y2016, regexp_extract(source_id, 'S[0-9]+$') sid FROM p.articles),
m AS (SELECT universe, regexp_extract(citing_source_id, 'S[0-9]+$') sid FROM p.members_all)
SELECT 'articles_2015_2023' AS population_name, a.universe, coalesce(ms.journal, 'ALL MEGA-JOURNALS') journal, count(*) AS n_works,
  count(*) / any_value(t.total) AS article_share
FROM a JOIN mega_sources ms USING (sid) JOIN (SELECT universe, count(*) total FROM a GROUP BY 1) t USING (universe)
GROUP BY GROUPING SETS ((a.universe, ms.journal), (a.universe))
UNION ALL
SELECT 'articles_2016_2023', a.universe, coalesce(ms.journal, 'ALL MEGA-JOURNALS'), count(*), count(*) / any_value(t.total)
FROM a JOIN mega_sources ms USING (sid) JOIN (SELECT universe, count(*) total FROM a WHERE y2016 GROUP BY 1) t USING (universe)
WHERE y2016 GROUP BY GROUPING SETS ((a.universe, ms.journal), (a.universe))
UNION ALL
SELECT 'follow_on_memberships (members_all)', m.universe, coalesce(ms.journal, 'ALL MEGA-JOURNALS'), count(*), count(*) / any_value(t.total)
FROM m JOIN mega_sources ms USING (sid) JOIN (SELECT universe, count(*) total FROM m GROUP BY 1) t USING (universe)
GROUP BY GROUPING SETS ((m.universe, ms.journal), (m.universe))
ORDER BY 1, 2, 4 DESC) TO '{OUT}/r2_c33_megajournal_shares.csv' (HEADER)""")

# ---- 07_07 'exclude_mdpi' branch with the predicate swapped ----
tag = "exclude_mega"
art_pred = "regexp_extract(source_id, 'S[0-9]+$') NOT IN (SELECT sid FROM mega_sources)"
src_pred = "s.sid NOT IN (SELECT sid FROM mega_sources)"
stage(tag + "_articles", f"SELECT * FROM p.articles WHERE {art_pred}")
stage(tag + "_members", f"""SELECT m.* FROM p.members_all m JOIN p.sources s ON regexp_extract(m.citing_source_id,'S[0-9]+$')=s.sid
  JOIN {tag}_articles a ON m.universe=a.universe AND m.focal_work_id=a.work_id WHERE {src_pred}""")
stage(tag + "_counts", f"""WITH z AS(SELECT *,count(*) OVER(PARTITION BY universe,focal_work_id) nn FROM {tag}_members),
  m AS(SELECT * FROM z WHERE nn BETWEEN 2 AND 20),
  pairs AS(SELECT l.universe,l.focal_work_id,l.citing_work_id later_work_id,e.citing_work_id earlier_work_id,
  l.citing_source_id=e.citing_source_id same_journal FROM m l JOIN m e ON l.universe=e.universe AND l.focal_work_id=e.focal_work_id AND l.citing_date>e.citing_date),
  edges AS(SELECT DISTINCT universe,focal_work_id,later_work_id,earlier_work_id FROM original.conversation_pair_horizon_six WHERE horizon=3)
  SELECT q.universe,q.focal_work_id,q.same_journal,count(*) possible_pairs,count(e.later_work_id) tie_count
  FROM pairs q LEFT JOIN edges e USING(universe,focal_work_id,later_work_id,earlier_work_id) GROUP BY ALL""")
stage(tag + "_context", f"""WITH j AS(SELECT universe,analytic_field,publication_year,topic_id,source_id,count(*) n FROM {tag}_articles GROUP BY ALL),
  x AS(SELECT universe,analytic_field,publication_year,topic_id,ln(sum(n)*sum(n)/sum(n*n)) log_eff_j,
  ln(sum(n)) log_cell_n,max(n)*1.0/sum(n) top1_journal_share FROM j GROUP BY ALL HAVING sum(n)>=20),
  a AS(SELECT a.universe,a.analytic_field,a.publication_year,a.topic_id,avg(oa_value) oa_share,avg(log_authors) mean_log_authors,avg(ln(sjr)) mean_log_sjr
  FROM {tag}_articles a LEFT JOIN p.sjr s ON a.source_id=s.source_id AND a.publication_year=s.year GROUP BY ALL)
  SELECT * FROM x JOIN a USING(universe,analytic_field,publication_year,topic_id) WHERE publication_year>=2016""")
stage(tag + "_panel", f"""SELECT a.universe,a.analytic_field,a.publication_year,a.topic_id,q.same_journal,
  any_value(x.log_eff_j) log_eff_j,any_value(x.log_cell_n) log_cell_n,any_value(x.top1_journal_share) top1_journal_share,
  any_value(x.oa_share) oa_share,any_value(x.mean_log_authors) mean_log_authors,any_value(x.mean_log_sjr) mean_log_sjr,
  count(*) focal_families,sum(q.possible_pairs) possible_pairs,sum(q.tie_count) tie_count
  FROM {tag}_counts q JOIN {tag}_articles a ON q.universe=a.universe AND q.focal_work_id=a.work_id
  JOIN {tag}_context x ON a.universe=x.universe AND a.analytic_field=x.analytic_field AND a.publication_year=x.publication_year AND a.topic_id=x.topic_id GROUP BY ALL""")
c.execute(f"COPY {tag}_panel TO '{OUT}/r2_c33_exclude_megajournals_panel.parquet' (FORMAT PARQUET)")
print(c.execute(f"""SELECT universe, count(*) rows_, sum(focal_families) FILTER (WHERE same_journal) families_with_within_pairs,
  sum(possible_pairs) opportunities, sum(tie_count) citations FROM {tag}_panel GROUP BY 1""").fetchdf().to_string(index=False))
c.close()
