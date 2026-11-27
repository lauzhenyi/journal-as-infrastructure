#!/usr/bin/env python3
"""Recover work metadata, follow-on-year exposure and later-uptake families."""
from pathlib import Path
import sys
import tempfile
import time
import duckdb

R=Path.cwd();O=R/'revision/analysis';D=O/'data'


def write_medicine_pairs(connection):
    pairs = R / 'results/direct_outcome_gap/pair_level_boundary_pairs.parquet'
    dest = D / 'medicine_pair_pmids.parquet'
    staged = dest.with_suffix('.partial.parquet')
    print('Joining medicine pairs to PMID metadata', flush=True)
    expected = connection.execute(f"""SELECT universe, count(*) FROM read_parquet('{pairs}')
        WHERE analytic_field='medicine' GROUP BY universe ORDER BY universe""").fetchall()
    connection.execute(f"""COPY (
        SELECT p.universe, p.later_work_id, p.earlier_work_id,
            l.pmid AS later_pmid, e.pmid AS earlier_pmid
        FROM read_parquet('{pairs}') p
        LEFT JOIN work_metadata l ON p.later_work_id=l.work_id
        LEFT JOIN work_metadata e ON p.earlier_work_id=e.work_id
        WHERE p.analytic_field='medicine'
    ) TO '{staged}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    actual = connection.execute(f"""SELECT universe, count(*) FROM read_parquet('{staged}')
        GROUP BY universe ORDER BY universe""").fetchall()
    if actual != expected:
        raise ValueError(f'Medicine pair counts changed during the PMID join: {actual} != {expected}')
    staged.replace(dest)
    print('Verified medicine pair counts:', actual, flush=True)


if '--medicine-pairs-only' in sys.argv:
    with tempfile.TemporaryDirectory(prefix='medicine_pairs_', dir='/private/tmp') as spill:
        with duckdb.connect() as connection:
            connection.execute("SET threads=4; SET memory_limit='8GB'; SET preserve_insertion_order=false")
            connection.execute(f"SET temp_directory='{spill}'; SET max_temp_directory_size='40GB'")
            connection.execute(f"""CREATE VIEW work_metadata AS
                SELECT work_id, pmid FROM read_parquet('{D}/work_metadata.parquet')""")
            write_medicine_pairs(connection)
    sys.exit(0)

c=duckdb.connect(str(D/'follow_on.duckdb'));c.execute("SET threads=4;SET memory_limit='10GB';SET preserve_insertion_order=false")
c.execute(f"SET temp_directory='{D}/follow_on_spill'")
c.execute(f"ATTACH '{D}/journal_analysis.duckdb' AS p (READ_ONLY)")
c.execute("ATTACH '/Volumes/Extreme SSD/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb' AS original (READ_ONLY)")
def stage(name,q):
 start=time.time();c.execute(f'CREATE OR REPLACE TABLE {name} AS {q}')
 print(name,c.execute(f'SELECT count(*) FROM {name}').fetchone()[0],round(time.time()-start,1),flush=True)
def export(name):c.execute(f"COPY {name} TO '{D}/{name}.parquet' (FORMAT PARQUET,COMPRESSION ZSTD)")
if '--exposure-only' not in sys.argv:
 stage('work_metadata',"""SELECT w.work_id,w.title,w.pmid,w.publication_year,w.publication_date,w.source_id,
 w.primary_topic_id,w.primary_field_name,w.source_is_core,w.citation_counts_by_year,w.publication_version
 FROM read_parquet('/Volumes/Extreme SSD/openalex_20260203/analytic_work/*.parquet') w
 WHERE w.publication_year BETWEEN 2015 AND 2025 AND w.work_type='article' AND w.source_type='journal'
 AND w.source_id IS NOT NULL AND w.referenced_works_count>0""")
 export('work_metadata')
stage('extended_exposure',"""WITH base AS(SELECT universe,work_id,publication_year,topic_id,source_id FROM p.articles
 UNION ALL SELECT 'full',w.work_id,w.publication_year,w.primary_topic_id,w.source_id FROM work_metadata w
 WHERE w.publication_year>=2024 AND lower(w.primary_field_name) IN ('agricultural and biological sciences','chemistry','earth and planetary sciences','materials science','medicine','physics and astronomy')
 UNION ALL SELECT 'scimago',w.work_id,w.publication_year,w.primary_topic_id,w.source_id FROM work_metadata w
 JOIN original.sjr_sources s USING(source_id) WHERE w.publication_year>=2024
 AND lower(w.primary_field_name) IN ('agricultural and biological sciences','chemistry','earth and planetary sciences','materials science','medicine','physics and astronomy')),
 j AS(SELECT universe,publication_year,topic_id,source_id,count(*) n FROM base GROUP BY ALL)
 SELECT universe,publication_year,topic_id,sum(n) cell_n,ln(sum(n)*sum(n)/sum(n*n)) log_eff_j
 FROM j GROUP BY ALL HAVING sum(n)>=20""")
stage('followon_timing',"""SELECT m.universe,m.focal_work_id,count(*) member_count,count(e.log_eff_j) exposure_observed,
 avg(e.log_eff_j) followon_log_eff_j FROM p.members m JOIN work_metadata w ON m.citing_work_id=w.work_id
 LEFT JOIN extended_exposure e ON m.universe=e.universe AND w.publication_year=e.publication_year AND w.primary_topic_id=e.topic_id GROUP BY ALL""")
export('followon_timing')
if '--exposure-only' in sys.argv:
 c.close();sys.exit(0)
stage('late_members',"""SELECT m.* FROM original.conversation_family_horizon_six m
 SEMI JOIN p.families f ON m.universe=f.universe AND m.focal_work_id=f.focal_work_id
 WHERE horizon=5 AND citing_year-focal_year BETWEEN 3 AND 4 AND citing_date IS NOT NULL
 AND citing_source_id IS NOT NULL AND strftime(citing_date,'%m-%d')<>'01-01'""")
stage('later_outcome',"""WITH links AS(SELECT DISTINCT q.universe,q.focal_work_id,q.later_work_id
 FROM original.conversation_pair_horizon_six q JOIN late_members l ON q.universe=l.universe AND q.focal_work_id=l.focal_work_id AND q.later_work_id=l.citing_work_id
 JOIN p.members e ON q.universe=e.universe AND q.focal_work_id=e.focal_work_id AND q.earlier_work_id=e.citing_work_id WHERE q.horizon=5)
 SELECT m.universe,m.focal_work_id,count(*) eligible_late_citers,count(l.later_work_id) late_citers_with_handoff
 FROM late_members m LEFT JOIN links l ON m.universe=l.universe AND m.focal_work_id=l.focal_work_id AND m.citing_work_id=l.later_work_id GROUP BY ALL""")
stage('prior_visibility',"""SELECT e.universe,e.focal_work_id,
 sum(coalesce(list_sum(list_transform(w.citation_counts_by_year,x->CASE WHEN x.year<=e.focal_year+2 THEN x.cited_by_count ELSE 0 END)),0)) early_member_prior_citations,
 max(coalesce(list_sum(list_transform(w.citation_counts_by_year,x->CASE WHEN x.year<=e.focal_year+2 THEN x.cited_by_count ELSE 0 END)),0)) max_early_member_prior_citations
 FROM p.members e JOIN work_metadata w ON e.citing_work_id=w.work_id GROUP BY ALL""")
stage('later_family',"""SELECT f.*,o.eligible_late_citers,o.late_citers_with_handoff,
 v.early_member_prior_citations,v.max_early_member_prior_citations FROM p.families f
 JOIN later_outcome o USING(universe,focal_work_id) JOIN prior_visibility v USING(universe,focal_work_id)
 WHERE f.corresponding_author_id IS NOT NULL AND f.corresponding_institution_id IS NOT NULL
 AND within_possible_pairs>0 AND cross_possible_pairs>0 AND f.publication_year<=2021""")
export('later_family')
c.execute(f"COPY (SELECT universe,count(*) families,sum(eligible_late_citers) later_memberships,sum(late_citers_with_handoff) uptake FROM later_family GROUP BY universe) TO '{O}/later_family_reconciliation.csv' (HEADER,DELIMITER ',')")
write_medicine_pairs(c)
print('Follow-on metadata complete',flush=True);c.close()
