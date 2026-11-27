#!/usr/bin/env python3
"""Build population, timing, family-size and journal-status comparisons."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import time
import sys
import duckdb
import pandas as pd

ROOT=Path.cwd();O=ROOT/'revision/analysis';D=O/'data'
spill = TemporaryDirectory(prefix='journal_sensitivity_', dir='/private/tmp')
c=duckdb.connect(str(D/'sensitivity.duckdb'));c.execute("SET threads=4;SET memory_limit='10GB';SET preserve_insertion_order=false")
c.execute(f"SET temp_directory='{spill.name}'; SET max_temp_directory_size='64GB'")
c.execute(f"ATTACH '{D}/journal_analysis.duckdb' AS p (READ_ONLY)")
c.execute("ATTACH '/Volumes/Extreme SSD/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb' AS original (READ_ONLY)")
def stage(name,q):
    start=time.time();c.execute(f'CREATE OR REPLACE TABLE {name} AS {q}')
    print(name,c.execute(f'SELECT count(*) FROM {name}').fetchone()[0],round(time.time()-start,1),flush=True)
def export(name): c.execute(f"COPY {name} TO '{D}/{name}.parquet' (FORMAT PARQUET,COMPRESSION ZSTD)")
def csv(name,q):c.execute(f"COPY ({q}) TO '{O}/{name}.csv' (HEADER,DELIMITER ',')")

if '--pairs-only' not in sys.argv:
    # Exact reconciliation uses the retained exposure keys, which begin in 2016.
    stage('main_keys',f"SELECT DISTINCT universe,analytic_field,publication_year,topic_id FROM read_parquet('{ROOT}/results/direct_outcome_gap/temporal_coordination_topic_year.parquet')")
    stage('main_families','SELECT f.* FROM p.families f JOIN main_keys USING(universe,analytic_field,publication_year,topic_id)')
    csv('sample_reconciliation',"SELECT universe,analytic_field,count(*) families,sum(member_count) memberships,sum(within_possible_pairs+cross_possible_pairs) opportunities,sum(within_ties+cross_ties) realized_citations FROM main_families GROUP BY ALL")
    csv('largest_families',"SELECT universe,focal_work_id,analytic_field,publication_year,source_name,member_count,within_possible_pairs+cross_possible_pairs opportunities FROM p.families_all WHERE member_count>=2 ORDER BY opportunities DESC LIMIT 100")

    # Family-level leave-out exposure removes only members contributing to the focal topic-year.
    stage('journal_counts',"SELECT universe,analytic_field,publication_year,topic_id,source_id,count(*) n FROM p.articles GROUP BY ALL")
    stage('concentration',"SELECT universe,analytic_field,publication_year,topic_id,sum(n) n,sum(n*n) q FROM journal_counts GROUP BY ALL")
    stage('family_removals',"""SELECT m.universe,m.focal_work_id,a.source_id,count(*) r
        FROM p.members m JOIN main_families f USING(universe,focal_work_id)
        JOIN p.articles a ON m.universe=a.universe AND m.citing_work_id=a.work_id
        AND a.topic_id=f.topic_id AND a.publication_year=f.publication_year GROUP BY ALL""")
    stage('leaveout_adjustment',"""SELECT r.universe,r.focal_work_id,sum(r.r) removed_n,
        sum(-2*j.n*r.r+r.r*r.r) delta_q FROM family_removals r
        JOIN main_families f USING(universe,focal_work_id)
        JOIN journal_counts j ON f.universe=j.universe AND f.analytic_field=j.analytic_field
        AND f.publication_year=j.publication_year AND f.topic_id=j.topic_id AND r.source_id=j.source_id GROUP BY ALL""")
    stage('family_timing',"""SELECT f.*,ln(a.n-coalesce(r.removed_n,0))*2-ln(a.q+coalesce(r.delta_q,0)) leaveout_log_eff_j,
        coalesce(r.removed_n,0) removed_members FROM main_families f JOIN concentration a USING(universe,analytic_field,publication_year,topic_id)
        LEFT JOIN leaveout_adjustment r USING(universe,focal_work_id)""")
    csv('leaveout_exposure_summary',"SELECT universe,count(*) families,count(*) FILTER(WHERE removed_members>0) affected_families,avg(removed_members) mean_removed,max(abs(leaveout_log_eff_j-log_eff_j)) max_abs_log_difference,avg(abs(leaveout_log_eff_j-log_eff_j)) mean_abs_log_difference FROM family_timing GROUP BY universe")
    export('family_timing')

    # Random half samples quantify measurement stability; no IV is imposed.
    half=[]
    for seed in range(17,27):
        q=f"""WITH j AS (SELECT universe,analytic_field,publication_year,topic_id,source_id,
          count(*) FILTER(WHERE hash(work_id||':half:{seed}')%2=0) n0,
          count(*) FILTER(WHERE hash(work_id||':half:{seed}')%2=1) n1 FROM p.articles GROUP BY ALL),
          a AS(SELECT universe,analytic_field,publication_year,topic_id,sum(n0) n0,sum(n1) n1,
          sum(n0*n0) q0,sum(n1*n1) q1,sum(n0*(n0-1)) u0,sum(n1*(n1-1)) u1 FROM j GROUP BY ALL)
          SELECT *,ln(n0*n0/q0) plug0,ln(n1*n1/q1) plug1,
          ln(n0*(n0-1)/nullif(u0,0)) unbiased0,ln(n1*(n1-1)/nullif(u1,0)) unbiased1 FROM a
          WHERE n0>=20 AND n1>=20"""
        f=c.execute(q).fetchdf();f['seed']=seed;half.append(f)
    pd.concat(half).to_parquet(D/'half_sample_exposure.parquet',index=False)
    print('Half samples complete',flush=True)

    # Restrict focal and follow-on sources jointly, then recompute family eligibility and EffJ.
    pubs=c.execute("SELECT publisher,count(*) n FROM p.articles WHERE universe='full' AND source_is_oa AND publisher IS NOT NULL GROUP BY publisher ORDER BY n DESC LIMIT 5").fetchdf()
    pubs.to_csv(O/'high_volume_oa_publishers.csv',index=False)
    top=','.join("'"+x.replace("'","''")+"'" for x in pubs.publisher)
    variants={'core_sources':'coalesce(is_core,false)',
     'exclude_mdpi_frontiers':"coalesce(publisher,'') NOT IN ('MDPI AG','Frontiers Media SA')",
     'exclude_five_largest_oa_publishers':f"coalesce(publisher,'') NOT IN ({top})"}
    for tag,predicate in variants.items():
        stage(tag+'_articles',f'SELECT * FROM p.articles WHERE {predicate}')
        # Sources can be outside the six-field focal population.
        stage(tag+'_members',f"""SELECT m.* FROM p.members_all m JOIN p.sources s ON regexp_extract(m.citing_source_id,'S[0-9]+$')=s.sid
          JOIN {tag}_articles a ON m.universe=a.universe AND m.focal_work_id=a.work_id WHERE {predicate.replace('is_core','s.is_core').replace('publisher','s.publisher')}""")
        stage(tag+'_counts',f"""WITH z AS(SELECT *,count(*) OVER(PARTITION BY universe,focal_work_id) nn FROM {tag}_members),
          m AS(SELECT * FROM z WHERE nn BETWEEN 2 AND 20),
          pairs AS(SELECT l.universe,l.focal_work_id,l.citing_work_id later_work_id,e.citing_work_id earlier_work_id,
          l.citing_source_id=e.citing_source_id same_journal FROM m l JOIN m e ON l.universe=e.universe AND l.focal_work_id=e.focal_work_id AND l.citing_date>e.citing_date),
          edges AS(SELECT DISTINCT universe,focal_work_id,later_work_id,earlier_work_id FROM original.conversation_pair_horizon_six WHERE horizon=3)
          SELECT q.universe,q.focal_work_id,q.same_journal,count(*) possible_pairs,count(e.later_work_id) tie_count
          FROM pairs q LEFT JOIN edges e USING(universe,focal_work_id,later_work_id,earlier_work_id) GROUP BY ALL""")
        stage(tag+'_context',f"""WITH j AS(SELECT universe,analytic_field,publication_year,topic_id,source_id,count(*) n FROM {tag}_articles GROUP BY ALL),
          x AS(SELECT universe,analytic_field,publication_year,topic_id,ln(sum(n)*sum(n)/sum(n*n)) log_eff_j,
          ln(sum(n)) log_cell_n,max(n)*1.0/sum(n) top1_journal_share FROM j GROUP BY ALL HAVING sum(n)>=20),
          a AS(SELECT a.universe,a.analytic_field,a.publication_year,a.topic_id,avg(oa_value) oa_share,avg(log_authors) mean_log_authors,avg(ln(sjr)) mean_log_sjr
          FROM {tag}_articles a LEFT JOIN p.sjr s ON a.source_id=s.source_id AND a.publication_year=s.year GROUP BY ALL)
          SELECT * FROM x JOIN a USING(universe,analytic_field,publication_year,topic_id) WHERE publication_year>=2016""")
        stage(tag+'_panel',f"""SELECT a.universe,a.analytic_field,a.publication_year,a.topic_id,q.same_journal,
          any_value(x.log_eff_j) log_eff_j,any_value(x.log_cell_n) log_cell_n,any_value(x.top1_journal_share) top1_journal_share,
          any_value(x.oa_share) oa_share,any_value(x.mean_log_authors) mean_log_authors,any_value(x.mean_log_sjr) mean_log_sjr,
          count(*) focal_families,sum(q.possible_pairs) possible_pairs,sum(q.tie_count) tie_count
          FROM {tag}_counts q JOIN {tag}_articles a ON q.universe=a.universe AND q.focal_work_id=a.work_id
          JOIN {tag}_context x ON a.universe=x.universe AND a.analytic_field=x.analytic_field AND a.publication_year=x.publication_year AND a.topic_id=x.topic_id GROUP BY ALL""")
        export(tag+'_panel')


# Add citing-author and contemporaneous, directed SJR differences to the pair sample.
pair_query = f"""SELECT q.*,a.author_id citing_author_id,earlier.sjr earlier_sjr,later.sjr later_sjr,
    ln(later.sjr)-ln(earlier.sjr) signed_log_sjr_gap,abs(ln(later.sjr)-ln(earlier.sjr)) abs_log_sjr_gap,
    ln(later.sjr) later_log_sjr,ln(earlier.sjr) earlier_log_sjr,
    s.publisher later_publisher,e.publisher earlier_publisher,
    (q.later_source_id=f.source_id)::INTEGER later_shares_focal_journal,
    (q.earlier_source_id=f.source_id)::INTEGER earlier_shares_focal_journal
    FROM read_parquet('{ROOT}/results/direct_outcome_gap/pair_level_boundary_pairs.parquet') q
    LEFT JOIN original.corresponding_author a ON q.later_work_id=a.work_id
    LEFT JOIN p.sjr later ON q.later_source_id=later.source_id AND year(q.later_date)=later.year
    LEFT JOIN p.sjr earlier ON q.earlier_source_id=earlier.source_id AND year(q.earlier_date)=earlier.year
    LEFT JOIN p.sources s ON regexp_extract(q.later_source_id,'S[0-9]+$')=s.sid
    LEFT JOIN p.sources e ON regexp_extract(q.earlier_source_id,'S[0-9]+$')=e.sid
    LEFT JOIN p.articles f ON q.universe=f.universe AND q.focal_work_id=f.work_id"""
population = json.loads((O / 'full_pair_population.json').read_text())
assert not population['sampled'] and population['complete_embedding_coverage']
c.execute('CREATE OR REPLACE TEMP VIEW full_pairs_enriched AS '+pair_query)
temporary=D/'pairs_enriched.partial.parquet'
print('Joining author and journal information to the complete pair population', flush=True)
c.execute(f"COPY full_pairs_enriched TO '{temporary}' (FORMAT PARQUET,COMPRESSION ZSTD)")
counts = c.execute(f"""SELECT universe, count(*), sum(tie_count)::BIGINT
    FROM read_parquet('{temporary}') GROUP BY universe""").fetchall()
assert {u: n for u, n, _ in counts} == population['opportunities'], counts
assert {u: n for u, _, n in counts} == population['realized_citations'], counts
temporary.replace(D/'pairs_enriched.parquet')
kind=c.execute("SELECT table_type FROM information_schema.tables WHERE table_name='pairs_enriched' AND table_catalog=current_database()").fetchone()
if kind:
    c.execute(('DROP VIEW ' if kind[0]=='VIEW' else 'DROP TABLE ')+'pairs_enriched')
c.execute(f"CREATE VIEW pairs_enriched AS SELECT * FROM read_parquet('{D}/pairs_enriched.parquet')")
print('Complete enriched pairs:',sum(population['opportunities'].values()),flush=True)

csv('pair_metadata_coverage',"SELECT universe,count(*) raw_pairs,count(*) FILTER(WHERE citing_author_id IS NOT NULL) citing_author_observed,count(*) FILTER(WHERE later_sjr>0 AND earlier_sjr>0) both_sjr_observed FROM pairs_enriched GROUP BY universe")

if '--pairs-only' not in sys.argv:
    # Family-size heterogeneity retains the original topic-year exposure and controls.
    stage('family_size_cutoffs','SELECT universe,quantile_cont(member_count,0.99) p99 FROM p.families_all WHERE member_count>=2 GROUP BY universe')
    csv('family_size_concentration',"SELECT f.universe,count(*) families,any_value(p99) size_p99,sum(within_possible_pairs+cross_possible_pairs) opportunities,sum(within_possible_pairs+cross_possible_pairs) FILTER(WHERE member_count>20) over20_opportunities,count(*) FILTER(WHERE member_count>20) over20_families,sum(within_possible_pairs+cross_possible_pairs) FILTER(WHERE member_count>p99) top1percent_opportunities FROM p.families_all f JOIN family_size_cutoffs USING(universe) WHERE member_count>=2 GROUP BY f.universe")
    export('family_size_cutoffs')
    csv('data_integrity',"""SELECT 'duplicate source IDs' check_name,count(*) violations FROM(SELECT source_id FROM p.sources GROUP BY source_id HAVING count(*)>1)
        UNION ALL SELECT 'duplicate article-universe IDs',count(*) FROM(SELECT universe,work_id FROM p.articles GROUP BY ALL HAVING count(*)>1)
        UNION ALL SELECT 'duplicate family member IDs',count(*) FROM(SELECT universe,focal_work_id,citing_work_id FROM p.members_all GROUP BY ALL HAVING count(*)>1)
        UNION ALL SELECT 'realized links above opportunities',count(*) FROM p.families_all WHERE within_ties>within_possible_pairs OR cross_ties>cross_possible_pairs
        UNION ALL SELECT 'nonpositive capped opportunities',count(*) FROM p.families WHERE within_possible_pairs+cross_possible_pairs<=0""")
    print('Sensitivity panels complete',flush=True);
c.close()
spill.cleanup()
