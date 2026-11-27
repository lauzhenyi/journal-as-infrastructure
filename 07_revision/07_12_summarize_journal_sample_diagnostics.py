#!/usr/bin/env python3
"""Summarize publication types, large families and taxonomy agreement."""
from pathlib import Path
import json
import sys
import tempfile
import duckdb
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.metrics import adjusted_rand_score,normalized_mutual_info_score
R=Path.cwd();O=R/'revision/analysis';D=O/'data';W=O/'within_field_taxonomy'
with tempfile.TemporaryDirectory(prefix='pubmed_diagnostics_',dir='/private/tmp') as spill, duckdb.connect() as c:
 c.execute("SET memory_limit='6GB'; SET threads=4")
 c.execute(f"SET temp_directory='{spill}'; SET max_temp_directory_size='30GB'")
 c.execute(f"""CREATE TABLE typed AS
     SELECT m.work_id,t.excluded_nonresearch FROM read_parquet('{D}/work_metadata.parquet') m
     JOIN read_parquet('{D}/pubmed_publication_types.parquet') t
       ON regexp_extract(m.pmid,'[0-9]+$')=t.pmid
     WHERE t.publication_types<>''""")
 assert c.execute('SELECT count(*)=count(DISTINCT work_id) FROM typed').fetchone()[0]
 desc=c.execute(f"""WITH joined AS (
     SELECT p.universe,p.same_journal,p.tie_count,NOT (l.excluded_nonresearch OR e.excluded_nonresearch) AS retained
     FROM read_parquet('{D}/pairs_enriched.parquet') p
     JOIN typed l ON p.later_work_id=l.work_id JOIN typed e ON p.earlier_work_id=e.work_id
     WHERE p.analytic_field='medicine'
 ) SELECT universe,sample_group,same_journal,count(*) opportunities,sum(tie_count) realized_citations,avg(tie_count) citation_rate
 FROM joined CROSS JOIN (VALUES ('PubMed-observed'),('Non-research excluded')) s(sample_group)
 WHERE sample_group='PubMed-observed' OR retained GROUP BY ALL ORDER BY 1,2,3""").fetchdf()
desc.to_csv(O/'pubmed_boundary_descriptives.csv',index=False)
if '--pubmed-only' in sys.argv:
 print(desc.to_string(index=False))
 sys.exit(0)
with duckdb.connect() as c:
 c.execute(f"COPY (SELECT l.*,m.title FROM read_csv_auto('{O}/largest_families.csv') l LEFT JOIN read_parquet('{D}/work_metadata.parquet') m ON l.focal_work_id=m.work_id ORDER BY l.opportunities DESC) TO '{O}/largest_families_with_titles.csv' (HEADER,DELIMITER ',')")
config=json.loads((W/'configuration.json').read_text())
metadata=pq.read_table(D/'text/text_records.parquet',columns=['work_id','analytic_field','topic_id'])
n=len(metadata)
idx=np.random.default_rng(config['training_seed']).choice(n,240000,replace=False)
sample=metadata.take(idx).to_pandas()
sample_fields=sample.analytic_field+'||'
topic=sample_fields+sample.topic_id
rows=[];agreement=[];sizes=[]
for k in config['selected_k']:
 labels={}
 for seed in config['seeds']:
  path=W/f'data/text/k{k}_seed{seed}.parquet'
  assigned=pq.read_table(path,columns=['work_id','text_cluster_id'])
  assert assigned['work_id'].equals(metadata['work_id'])
  cluster_ids=assigned['text_cluster_id'].to_numpy()
  labels[seed]=sample_fields+pd.Series(cluster_ids[idx]).astype(str)
  counts=pd.DataFrame({'analytic_field':metadata['analytic_field'].to_pandas(),'cluster':cluster_ids}).value_counts(sort=False).rename('articles').reset_index()
  sizes.append(counts.assign(k=k,seed=seed))
  a=counts.articles
  agreement.append(dict(k=k,seed=seed,articles=n,nonempty_clusters=len(a),size_min=a.min(),size_p25=a.quantile(.25),size_median=a.median(),size_p75=a.quantile(.75),size_max=a.max(),normalized_mutual_information=normalized_mutual_info_score(topic,labels[seed]),adjusted_rand_index=adjusted_rand_score(topic,labels[seed]),agreement_sample_size=len(sample)))
 for a,b in [(17,29),(17,43),(29,43)]:rows.append(dict(k=k,seed_a=a,seed_b=b,adjusted_rand_index=adjusted_rand_score(labels[a],labels[b]),normalized_mutual_information=normalized_mutual_info_score(labels[a],labels[b]),sample_size=len(sample)))
pd.DataFrame(rows).to_csv(W/'between_seed_taxonomy_agreement.csv',index=False)
pd.DataFrame(agreement).to_csv(W/'text_taxonomy_agreement.csv',index=False)
pd.concat(sizes,ignore_index=True).to_csv(W/'text_cluster_sizes.csv',index=False)
print(desc[desc.universe.eq('full')].to_string(index=False))
