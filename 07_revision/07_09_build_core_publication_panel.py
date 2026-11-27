#!/usr/bin/env python3
"""Apply core-source, English, author and affiliation eligibility jointly."""
from pathlib import Path
import duckdb
R=Path.cwd();D=R/'revision/analysis/data'
c=duckdb.connect(str(D/'core_publications.duckdb'));c.execute("SET threads=4;SET memory_limit='8GB';SET preserve_insertion_order=false")
c.execute(f"ATTACH '{D}/journal_analysis.duckdb' AS p (READ_ONLY)")
c.execute("ATTACH '/Volumes/Extreme SSD/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb' AS original (READ_ONLY)")
def table(n,q):
 c.execute(f'CREATE OR REPLACE TABLE {n} AS {q}');print(n,c.execute(f'SELECT count(*) FROM {n}').fetchone()[0],flush=True)
table('work_flags',"""SELECT work_id FROM read_parquet('/Volumes/Extreme SSD/openalex_20260203/analytic_work/*.parquet')
 WHERE language='en' AND authorship_count_observed>0 AND institutions_distinct_count>0 AND referenced_works_count>0
 AND work_type='article' AND source_type='journal'""")
table('articles','SELECT a.* FROM p.articles a SEMI JOIN work_flags w USING(work_id) WHERE coalesce(a.is_core,false)')
table('members',"""SELECT m.* FROM p.members_all m JOIN articles a ON m.universe=a.universe AND m.focal_work_id=a.work_id
 JOIN p.sources s ON regexp_extract(m.citing_source_id,'S[0-9]+$')=s.sid
 SEMI JOIN work_flags w ON m.citing_work_id=w.work_id WHERE coalesce(s.is_core,false)""")
table('counts',"""WITH z AS(SELECT *,count(*) OVER(PARTITION BY universe,focal_work_id) nn FROM members),
 m AS(SELECT * FROM z WHERE nn BETWEEN 2 AND 20),
 pairs AS(SELECT l.universe,l.focal_work_id,l.citing_work_id later_work_id,e.citing_work_id earlier_work_id,
 l.citing_source_id=e.citing_source_id same_journal FROM m l JOIN m e ON l.universe=e.universe AND l.focal_work_id=e.focal_work_id AND l.citing_date>e.citing_date),
 edges AS(SELECT DISTINCT universe,focal_work_id,later_work_id,earlier_work_id FROM original.conversation_pair_horizon_six WHERE horizon=3)
 SELECT q.universe,q.focal_work_id,q.same_journal,count(*) possible_pairs,count(e.later_work_id) tie_count
 FROM pairs q LEFT JOIN edges e USING(universe,focal_work_id,later_work_id,earlier_work_id) GROUP BY ALL""")
table('context',"""WITH j AS(SELECT universe,analytic_field,publication_year,topic_id,source_id,count(*) n FROM articles GROUP BY ALL),
 x AS(SELECT universe,analytic_field,publication_year,topic_id,ln(sum(n)*sum(n)/sum(n*n)) log_eff_j,
 ln(sum(n)) log_cell_n,max(n)*1.0/sum(n) top1_journal_share FROM j GROUP BY ALL HAVING sum(n)>=20),
 a AS(SELECT a.universe,a.analytic_field,a.publication_year,a.topic_id,avg(oa_value) oa_share,avg(log_authors) mean_log_authors,avg(ln(sjr)) mean_log_sjr
 FROM articles a LEFT JOIN p.sjr s ON a.source_id=s.source_id AND a.publication_year=s.year GROUP BY ALL)
 SELECT * FROM x JOIN a USING(universe,analytic_field,publication_year,topic_id) WHERE publication_year>=2016""")
table('panel',"""SELECT a.universe,a.analytic_field,a.publication_year,a.topic_id,q.same_journal,
 any_value(x.log_eff_j) log_eff_j,any_value(x.log_cell_n) log_cell_n,any_value(x.top1_journal_share) top1_journal_share,
 any_value(x.oa_share) oa_share,any_value(x.mean_log_authors) mean_log_authors,any_value(x.mean_log_sjr) mean_log_sjr,
 count(*) focal_families,sum(q.possible_pairs) possible_pairs,sum(q.tie_count) tie_count
 FROM counts q JOIN articles a ON q.universe=a.universe AND q.focal_work_id=a.work_id
 JOIN context x ON a.universe=x.universe AND a.analytic_field=x.analytic_field AND a.publication_year=x.publication_year AND a.topic_id=x.topic_id GROUP BY ALL""")
c.execute(f"COPY panel TO '{D}/core_publications_panel.parquet' (FORMAT PARQUET,COMPRESSION ZSTD)")
c.close()
