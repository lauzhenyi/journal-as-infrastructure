#!/usr/bin/env python3
"""Fetch and cache PubMed document summaries for the full Medicine pair population."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
import fcntl
import gzip
import hashlib
import json
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

R=Path.cwd();O=R/'revision/analysis';D=O/'data';C=D/'pubmed';C.mkdir(exist_ok=True)
if '--coverage-only' not in sys.argv:
 key = hashlib.sha256(str(R).encode()).hexdigest()[:16]
 cache_lock = (Path('/private/tmp') / f'jasist-pubmed-{key}.lock').open('a')
 try:
  fcntl.flock(cache_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
 except BlockingIOError:
  print('A PubMed download is already updating this cache. Waiting for it to finish.', flush=True)
  fcntl.flock(cache_lock, fcntl.LOCK_EX)
 publication_types = D / 'pubmed_publication_types.parquet'
 if publication_types.is_file() and publication_types.stat().st_mtime_ns >= (D / 'medicine_pair_pmids.parquet').stat().st_mtime_ns:
  print('The PubMed publication-type table is already current.', flush=True)
  sys.exit(0)
cache_files = sorted(C.glob('batch_*.json.gz'))
cached_ids = set()
for file in cache_files:
 with gzip.open(file,'rt') as f:payload=json.load(f)['result']
 cached_ids.update(payload.get('uids', []))

with tempfile.TemporaryDirectory(prefix='pubmed_ids_',dir='/private/tmp') as spill, duckdb.connect() as connection:
 connection.execute("SET memory_limit='2GB'; SET threads=2")
 connection.execute(f"SET temp_directory='{spill}'; SET max_temp_directory_size='8GB'")
 ids = {row[0] for row in connection.execute(f"""WITH pmids AS (
     SELECT UNNEST([later_pmid, earlier_pmid]) AS raw_pmid
     FROM read_parquet('{D}/medicine_pair_pmids.parquet')
 ) SELECT DISTINCT regexp_extract(raw_pmid, '[0-9]+$') AS pmid
 FROM pmids WHERE pmid <> ''""").fetchall()}
missing_ids = sorted(ids - cached_ids)
print(f'PubMed identifiers in Medicine pairs: {len(ids):,}. Cached: {len(ids & cached_ids):,}. Missing: {len(missing_ids):,}.', flush=True)
if '--coverage-only' in sys.argv:
 sys.exit(0)
gate=threading.Lock();last=[0.0]
def retrieve(index,batch):
 path=C/f'batch_{index:04d}.json.gz'
 if path.exists():return index
 query=urllib.parse.urlencode(dict(db='pubmed',id=','.join(batch),retmode='json',tool='journal_structure_research'))
 for attempt in range(5):
  with gate:
   pause=max(0,.4-(time.monotonic()-last[0]));time.sleep(pause);last[0]=time.monotonic()
  try:
   request=urllib.request.Request('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi',data=query.encode('ascii'),headers={'Content-Type':'application/x-www-form-urlencoded'})
   with urllib.request.urlopen(request,timeout=30) as r:raw=r.read()
   payload=json.loads(raw)
   if 'result' not in payload:raise RuntimeError(str(payload)[:200])
   staged = path.with_suffix('.partial.gz')
   with gzip.open(staged,'wt',encoding='utf-8') as f:json.dump(payload,f)
   staged.replace(path)
   return index
  except Exception as error:
   print('Retry',index,attempt,type(error).__name__,str(error),flush=True)
   if attempt==4:raise
   time.sleep(2**attempt)
batches=[missing_ids[i:i+400] for i in range(0,len(missing_ids),400)]
first_batch = 1 + max((int(path.name.split('_')[1].split('.')[0]) for path in cache_files), default=-1)
print(f'PubMed batches: first {first_batch}, total {len(batches)}.', flush=True)
with ThreadPoolExecutor(max_workers=4) as pool:
 jobs=[pool.submit(retrieve,i,b) for i,b in enumerate(batches, start=first_batch)]
 for n,job in enumerate(as_completed(jobs),1):
  job.result()
  if n%20==0 or n==len(batches):print('Fetched',n,'/',len(batches),flush=True)
exclude={'Comment','Letter','Editorial','News','Published Erratum','Retraction of Publication','Retracted Publication','Expression of Concern','Patient Education Handout','Biography','Interview','Congress','Directory'}
staged = D / 'pubmed_publication_types.partial.parquet'
schema = pa.schema([('pmid',pa.string()),('publication_types',pa.string()),
                    ('excluded_nonresearch',pa.bool_()),('title',pa.string())])
written = set()
cache_files = sorted(C.glob('batch_*.json.gz'))
print(f'Assembled 0 / {len(cache_files)} PubMed batches', flush=True)
with pq.ParquetWriter(staged,schema,compression='zstd') as writer:
 for n,file in enumerate(cache_files,1):
  with gzip.open(file,'rt') as f:payload=json.load(f)['result']
  rows=[]
  for pmid in payload.get('uids',[]):
   item=payload[pmid];types=item.get('pubtype',[])
   if pmid in ids and pmid not in written and types:
    rows.append(dict(pmid=pmid,publication_types=';'.join(types),excluded_nonresearch=bool(exclude.intersection(types)),title=item.get('title','')))
    written.add(pmid)
  if rows:
   writer.write_table(pa.Table.from_pylist(rows,schema=schema))
  if n%100==0 or n==len(cache_files):
   print(f'Assembled {n} / {len(cache_files)} PubMed batches', flush=True)
staged.replace(D / 'pubmed_publication_types.parquet')
print('Publication types recorded:',len(written),flush=True)
