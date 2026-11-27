#!/usr/bin/env python3
"""Prepare reusable, read-only-source data for journal-boundary analyses."""
from pathlib import Path
import csv
import json
import os
import time
import duckdb

ROOT = Path.cwd()
OUT = ROOT / 'revision/analysis'
DATA = OUT / 'data'
DATA.mkdir(parents=True, exist_ok=True)
DB = os.environ.get('JOURNAL_STRUCTURE_DATABASE', '/Volumes/Extreme SSD/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb')
RAW = Path('/Volumes/Extreme SSD/openalex_20260203')
c = duckdb.connect(str(DATA / 'journal_analysis.duckdb'))
c.execute("SET threads=6; SET memory_limit='12GB'; SET preserve_insertion_order=false")
c.execute(f"SET temp_directory='{DATA / 'spill'}'")
c.execute(f"ATTACH '{DB}' AS original (READ_ONLY)")

def table(name, query):
    start = time.time()
    if os.environ.get('JOURNAL_ANALYSIS_RESUME') == '1' and c.execute('SELECT count(*) FROM information_schema.tables WHERE table_catalog=current_database() AND table_name=?',[name]).fetchone()[0]:
        print(name, 'retained', flush=True)
        return
    c.execute(f'CREATE OR REPLACE TABLE {name} AS {query}')
    print(name, c.execute(f'SELECT count(*) FROM {name}').fetchone()[0], round(time.time()-start, 1), flush=True)

def export(name):
    c.execute(f"COPY {name} TO '{DATA / (name+'.parquet')}' (FORMAT PARQUET, COMPRESSION ZSTD)")

table('sources', f"""SELECT regexp_extract(id, 'S[0-9]+$') AS sid,
    id AS source_id, display_name, is_core, is_oa, host_organization_name AS publisher
    FROM read_parquet('{RAW}/analytic_source_dim/*.parquet') QUALIFY row_number() OVER (PARTITION BY id ORDER BY updated_date DESC)=1""")
table('articles', """SELECT a.*, s.is_core, s.publisher, s.is_oa AS source_is_oa
    FROM original.analysis_articles a LEFT JOIN sources s ON regexp_extract(a.source_id, 'S[0-9]+$')=s.sid""")

# Rebuild annual SJR links using the original ISSN priority and tie-breaking rule.
annual=[]
for year in range(2015,2025):
    path=Path('/Volumes/Extreme SSD/RA/computational_sociology/scimagojr')/f'scimagojr {year}.csv'
    if not path.exists(): continue
    with path.open(encoding='utf-8-sig') as f:
        for r in csv.DictReader(f,delimiter=';'):
            try: sjr=float(r.get('SJR','').replace(',','.'))
            except ValueError: continue
            if sjr<=0: continue
            for issn in r.get('Issn','').split(','):
                norm=''.join(x for x in issn.upper() if x.isalnum())
                if norm: annual.append((year,r.get('Sourceid',''),norm,sjr))
import pandas as pd
c.register('annual_frame',pd.DataFrame(annual,columns=['year','scimago_source_id','issn','sjr']))
table('sjr', """WITH ids AS (SELECT source_id, regexp_replace(upper(unnest(source_issn)), '[^A-Z0-9]', '', 'g') issn,
    regexp_replace(upper(source_issn_l),'[^A-Z0-9]','','g') issn_l FROM original.six_sources)
    SELECT source_id, year, sjr FROM ids JOIN annual_frame USING(issn)
    QUALIFY row_number() OVER(PARTITION BY source_id,year ORDER BY (issn=issn_l) DESC,sjr DESC,scimago_source_id)=1""")
table('context', """WITH counts AS (SELECT universe,analytic_field,publication_year,topic_id,source_id,count(*) n
    FROM articles GROUP BY ALL), concentration AS (SELECT universe,analytic_field,publication_year,topic_id,
    max(n)*1.0/sum(n) top1_journal_share FROM counts GROUP BY ALL)
    SELECT a.universe,a.analytic_field,a.publication_year,a.topic_id,any_value(a.log_eff_j) log_eff_j,
    ln(count(*)) log_cell_n, any_value(top1_journal_share) top1_journal_share,
    avg(oa_value) oa_share,avg(log_authors) mean_log_authors,avg(ln(sjr)) mean_log_sjr
    FROM articles a JOIN concentration USING(universe,analytic_field,publication_year,topic_id)
    LEFT JOIN sjr ON a.source_id=sjr.source_id AND a.publication_year=sjr.year GROUP BY ALL""")
table('members_all', """SELECT m.* FROM original.conversation_family_horizon_six m
    WHERE horizon=3 AND citing_date IS NOT NULL AND citing_source_id IS NOT NULL
    AND strftime(citing_date,'%m-%d')<>'01-01'""")

def build_families(member_table, name, focal_where='TRUE'):
    table(name+'_sizes',f"""SELECT universe,focal_work_id,count(*) member_count,
      count(*)*(count(*)-1)/2.0 total_naive FROM {member_table} GROUP BY ALL""")
    table(name+'_possible', f"""WITH j AS (SELECT universe,focal_work_id,citing_source_id,count(*) n FROM {member_table} GROUP BY ALL),
      d AS (SELECT universe,focal_work_id,citing_date,count(*) n FROM {member_table} GROUP BY ALL),
      jd AS (SELECT universe,focal_work_id,citing_source_id,citing_date,count(*) n FROM {member_table} GROUP BY ALL),
      js AS (SELECT universe,focal_work_id,sum(n*(n-1)/2.0) n FROM j GROUP BY ALL),
      ds AS (SELECT universe,focal_work_id,sum(n*(n-1)/2.0) n FROM d GROUP BY ALL),
      jds AS (SELECT universe,focal_work_id,sum(n*(n-1)/2.0) n FROM jd GROUP BY ALL)
      SELECT s.universe,s.focal_work_id,s.member_count,js.n-jds.n within_possible_pairs,
      s.total_naive-ds.n-js.n+jds.n cross_possible_pairs,ds.n same_date_pairs
      FROM {name}_sizes s JOIN js USING(universe,focal_work_id) JOIN ds USING(universe,focal_work_id)
      JOIN jds USING(universe,focal_work_id)""")
    table(name+'_realized', f"""SELECT p.universe,p.focal_work_id,
      count(*) FILTER(WHERE l.citing_source_id=e.citing_source_id) within_ties,
      count(*) FILTER(WHERE l.citing_source_id<>e.citing_source_id) cross_ties
      FROM original.conversation_pair_horizon_six p
      JOIN {member_table} l ON p.universe=l.universe AND p.focal_work_id=l.focal_work_id AND p.later_work_id=l.citing_work_id
      JOIN {member_table} e ON p.universe=e.universe AND p.focal_work_id=e.focal_work_id AND p.earlier_work_id=e.citing_work_id
      WHERE p.horizon=3 AND l.citing_date>e.citing_date GROUP BY ALL""")
    table(name, f"""SELECT a.*, p.* EXCLUDE(universe,focal_work_id),p.focal_work_id,
      coalesce(r.within_ties,0) within_ties,coalesce(r.cross_ties,0) cross_ties,
      x.top1_journal_share,x.mean_log_sjr,x.oa_share,x.mean_log_authors
      FROM {name}_possible p JOIN articles a ON p.universe=a.universe AND p.focal_work_id=a.work_id
      JOIN context x ON a.universe=x.universe AND a.analytic_field=x.analytic_field AND a.publication_year=x.publication_year AND a.topic_id=x.topic_id
      LEFT JOIN {name}_realized r ON p.universe=r.universe AND p.focal_work_id=r.focal_work_id
      WHERE {focal_where} AND a.cell_n>=20""")
    invalid=c.execute(f'SELECT count(*) FROM {name} WHERE within_ties>within_possible_pairs OR cross_ties>cross_possible_pairs').fetchone()[0]
    if invalid: raise RuntimeError(f'{name}: {invalid} invalid link counts')

build_families('members_all','families_all')
table('families', 'SELECT * FROM families_all WHERE member_count BETWEEN 2 AND 20 AND within_possible_pairs+cross_possible_pairs>0')
table('members', 'SELECT m.* FROM members_all m JOIN families f USING(universe,focal_work_id)')
for name in ['sources','sjr','context','families','families_all','members']:
    export(name)
c.execute("COPY (SELECT universe,analytic_field,count(*) families,sum(within_possible_pairs+cross_possible_pairs) opportunities,sum(within_ties+cross_ties) realized_citations FROM families GROUP BY ALL) TO '"+str(OUT/'sample_reconciliation.csv')+"' (HEADER,DELIMITER ',')")
print('Foundation complete',flush=True)
c.close()
