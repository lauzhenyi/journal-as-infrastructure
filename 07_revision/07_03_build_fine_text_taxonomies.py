#!/usr/bin/env python3
"""Build the shared text projection and, when requested, the permutation assignment."""
from pathlib import Path
import argparse
import duckdb
import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from sklearn.cluster import MiniBatchKMeans
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import HashingVectorizer
from sklearn.preprocessing import normalize
from threadpoolctl import threadpool_limits

ROOT=Path.cwd()
OUT=ROOT/'revision/analysis'; D=OUT/'data'; T=D/'text'; T.mkdir(parents=True,exist_ok=True)
parser=argparse.ArgumentParser();parser.add_argument('--permutation-only',action='store_true');args=parser.parse_args()
c=duckdb.connect();c.execute("SET threads=4;SET memory_limit='8GB'")
RAW='/Volumes/Extreme SSD/openalex_20260203'
c.execute(f"CREATE VIEW articles AS SELECT * FROM read_parquet('{D}/families_all.parquet') WHERE universe='full'")
# The exposure population includes all source articles, including uncited papers.
c.execute(f"ATTACH '{D}/journal_analysis.duckdb' AS prepared (READ_ONLY)")
cache=T/'text_records.parquet'
if not cache.exists():
    c.execute(f"""COPY (SELECT a.work_id,a.analytic_field,a.publication_year,a.topic_id,
      coalesce(t.title,'') || ' ' || left(coalesce(t.abstract,''),1500) document_text
      FROM prepared.articles a JOIN read_parquet('{RAW}/analytic_work_text/*.parquet') t USING(work_id)
      WHERE a.universe='full' AND length(trim(coalesce(t.title,'')))>0 AND length(trim(coalesce(t.abstract,'')))>0
      ORDER BY a.work_id) TO '{cache}' (FORMAT PARQUET,COMPRESSION ZSTD)""")
    print('Text records cached',flush=True)
metadata=pq.read_table(cache,columns=['work_id','analytic_field','publication_year','topic_id']).to_pandas()
N=len(metadata)
vec=HashingVectorizer(n_features=32768,alternate_sign=False,norm='l2',stop_words='english',ngram_range=(1,2),dtype=np.float32)
proj=T/'text_projection.npy'; svd_path=T/'text_projection.joblib'
with threadpool_limits(limits=4):
    if not proj.exists():
        train=c.execute(f"SELECT document_text FROM read_parquet('{cache}') ORDER BY hash(work_id || ':training:20261108') LIMIT 180000").fetchdf()
        svd=TruncatedSVD(n_components=64,n_iter=5,random_state=20261108)
        svd.fit(vec.transform(train.document_text));joblib.dump(svd,svd_path)
        X=np.lib.format.open_memmap(proj,mode='w+',dtype='float32',shape=(N,64))
        offset=0
        for b in pq.ParquetFile(cache).iter_batches(batch_size=40000,columns=['document_text']):
            z=normalize(svd.transform(vec.transform(b.column(0).to_pylist()))).astype('float32')
            X[offset:offset+len(z)]=z;offset+=len(z)
            if offset%400000==0:print('Projected',offset,'/',N,flush=True)
        X.flush()
    if args.permutation_only:
        X=np.load(proj,mmap_mode='r')
        fit_ids=np.random.default_rng(20261108).choice(N,min(240000,N),replace=False)
        model=MiniBatchKMeans(n_clusters=2500,random_state=17,batch_size=8192,n_init=3,
                              max_iter=100,reassignment_ratio=0.001)
        model.fit(np.asarray(X[fit_ids]))
        labels=np.empty(N,dtype='int32')
        for lo in range(0,N,100000):
            labels[lo:lo+100000]=model.predict(np.asarray(X[lo:lo+100000]))
        frame=metadata.copy()
        frame['text_cluster_id']=labels
        pq.write_table(pa.Table.from_pandas(frame,preserve_index=False),
                       T/'k2500_seed17.parquet',compression='zstd')
        joblib.dump(model,T/'k2500_seed17.joblib')
        print('Built k2500_seed17 assignment for the permutation analysis',flush=True)
c.close()
