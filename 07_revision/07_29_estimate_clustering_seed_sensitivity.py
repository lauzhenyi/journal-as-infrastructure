#!/usr/bin/env python3
"""Fit the topic-year and same-author-at-the-same-institution models across clustering seeds in Full OpenAlex."""
from pathlib import Path
import sys
import json
import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from sklearn.cluster import MiniBatchKMeans
from threadpoolctl import threadpool_limits
from scipy import sparse
from scipy.special import expit, log_expit
from scipy.sparse.linalg import spsolve

import argparse
import csv

parser = argparse.ArgumentParser(description="Estimate CJR across text-clustering seeds on fixed samples.")
parser.add_argument("design", choices=["topic", "author"])
args = parser.parse_args()
base=Path("revision/analysis")
txt=base/"within_field_taxonomy"
data=base/"data"
config=json.loads((txt/"configuration.json").read_text())
new=list(range(101,131))
seeds=([17,29,43]+new) if args.design == "author" else new
metadata=pq.read_table(data/"text/text_records.parquet",columns=["work_id","analytic_field","publication_year"])
fields=metadata["analytic_field"].to_numpy()
n=len(fields)
training_rows=np.random.default_rng(config["training_seed"]).choice(n,240000,replace=False)
projection=np.load(data/"text/text_projection.npy",mmap_mode="r")
labels=np.empty((len(seeds),n),np.uint16)
names=sorted(config["openalex_topics_by_field"])
if args.design == 'author':
    con=duckdb.connect(config={"threads":4,"memory_limit":"7GB","temp_directory":"","preserve_insertion_order":False})
    con.execute(f"ATTACH '{data/'journal_analysis.duckdb'}' AS prepared (READ_ONLY)")
    keys="publication_year, corresponding_author_id, corresponding_institution_id"
    source_names=("row_id","year","source_id","oa_value","log_authors","log_sjr")
    ss,gg,mm=([],[],[])
    for field in names:
        field_rows=np.flatnonzero(fields==field).astype(np.int32)
        con.register("text_rows",pa.table({"work_id":metadata["work_id"].take(pa.array(field_rows)),"row_id":field_rows}))
        con.execute(f"""
        CREATE OR REPLACE TEMP TABLE articles AS
        SELECT a.publication_year,a.topic_id,r.row_id,a.source_id,a.oa_value,a.log_authors,ln(s.sjr) AS log_sjr
        FROM (SELECT * FROM prepared.articles WHERE universe='full' AND analytic_field='{field}' AND publication_year BETWEEN 2016 AND 2023) a
        JOIN text_rows r USING (work_id)
        LEFT JOIN prepared.sjr s ON a.source_id=s.source_id AND a.publication_year=s.year;
        CREATE OR REPLACE TEMP TABLE oa_context AS
        SELECT publication_year,topic_id FROM articles GROUP BY ALL HAVING count(*)>=20 AND count(log_sjr)>0;
        CREATE OR REPLACE TEMP TABLE eligible_families AS
        SELECT {keys}, f.topic_id,r.row_id, f.within_possible_pairs AS wn,
               f.cross_possible_pairs AS cn, f.within_ties AS wy, f.cross_ties AS cy
        FROM (SELECT * FROM prepared.families WHERE universe='full' AND analytic_field='{field}'
              AND corresponding_author_id IS NOT NULL AND corresponding_institution_id IS NOT NULL) f
        SEMI JOIN (SELECT DISTINCT publication_year,topic_id
                   FROM read_parquet('results/direct_outcome_gap/temporal_coordination_topic_year.parquet')
                   WHERE universe='full' AND analytic_field='{field}') USING (publication_year,topic_id)
        SEMI JOIN oa_context USING (publication_year,topic_id)
        JOIN text_rows r USING (work_id);
        CREATE OR REPLACE TEMP TABLE eligible_groups AS
        SELECT row_number() OVER()::INTEGER AS group_id,* FROM (
          SELECT {keys},sum(wn) AS wn,sum(cn) AS cn,sum(wy) AS wy,sum(cy) AS cy
          FROM eligible_families GROUP BY ALL
          HAVING count(DISTINCT topic_id)=1 AND sum(wn)>0 AND sum(cn)>0 AND sum(wy+cy)>0
        );
        """)
        source=con.execute("""SELECT row_id,(publication_year-2016)::INTEGER AS year,
          dense_rank() OVER(ORDER BY source_id)::INTEGER AS source_id,oa_value,log_authors,log_sjr FROM articles""").fetchnumpy()
        src=tuple(np.asarray(source[name].astype(float).filled(np.nan) if np.ma.isMaskedArray(source[name]) else source[name]) for name in source_names)
        g=con.execute(f"""SELECT group_id,'{field}' AS analytic_field,publication_year,wn,cn,wy,cy,
                                 corresponding_author_id FROM eligible_groups ORDER BY group_id""").fetchnumpy()
        members=con.execute(f"""SELECT group_id,row_id FROM eligible_families
                  JOIN eligible_groups USING ({keys}) ORDER BY group_id""").fetchnumpy()
        shift=sum(len(z["group_id"]) for z in gg)
        g["group_id"]+=shift
        members["group_id"]+=shift
        ss.append(src);gg.append(g);mm.append(members)
        con.unregister("text_rows")
    con.close()
    src=tuple(np.concatenate(z) for z in zip(*ss))
    g={k:np.concatenate([z[k] for z in gg]) for k in gg[0]}
    members={k:np.concatenate([z[k] for z in mm]) for k in mm[0]}
    del ss,gg,mm,source

else:
    con=duckdb.connect(config={"threads":4,"memory_limit":"7GB","temp_directory":"","preserve_insertion_order":False})
    con.execute(f"ATTACH '{data/'journal_analysis.duckdb'}' AS prepared (READ_ONLY)")
    keys="publication_year, corresponding_author_id, corresponding_institution_id"
    source_names=("row_id","year","source_id","oa_value","log_authors","log_sjr")
    ss,ff=([],[])
    for field in names:
        field_rows=np.flatnonzero(fields==field).astype(np.int32)
        con.register("text_rows",pa.table({"work_id":metadata["work_id"].take(pa.array(field_rows)),"row_id":field_rows}))
        con.execute(f"""
        CREATE OR REPLACE TEMP TABLE articles AS
        SELECT a.publication_year,a.topic_id,r.row_id,a.source_id,a.oa_value,a.log_authors,ln(s.sjr) AS log_sjr
        FROM (SELECT * FROM prepared.articles WHERE universe='full' AND analytic_field='{field}' AND publication_year BETWEEN 2016 AND 2023) a
        JOIN text_rows r USING (work_id)
        LEFT JOIN prepared.sjr s ON a.source_id=s.source_id AND a.publication_year=s.year;
        CREATE OR REPLACE TEMP TABLE oa_context AS
        SELECT publication_year,topic_id FROM articles GROUP BY ALL HAVING count(*)>=20 AND count(log_sjr)>0;
        CREATE OR REPLACE TEMP TABLE eligible_families AS
        SELECT r.row_id,(f.publication_year-2016)::INTEGER AS year,
               f.within_possible_pairs AS wn,f.cross_possible_pairs AS cn,
               f.within_ties AS wy,f.cross_ties AS cy
        FROM (SELECT * FROM prepared.families WHERE universe='full' AND analytic_field='{field}') f
        SEMI JOIN (SELECT DISTINCT publication_year,topic_id
                   FROM read_parquet('results/direct_outcome_gap/temporal_coordination_topic_year.parquet')
                   WHERE universe='full' AND analytic_field='{field}') USING (publication_year,topic_id)
        SEMI JOIN oa_context USING (publication_year,topic_id)
        JOIN text_rows r USING (work_id);
        """)
        source=con.execute("""SELECT row_id,(publication_year-2016)::INTEGER AS year,
          dense_rank() OVER(ORDER BY source_id)::INTEGER AS source_id,oa_value,log_authors,log_sjr FROM articles""").fetchnumpy()
        src=tuple(np.asarray(source[name].astype(float).filled(np.nan) if np.ma.isMaskedArray(source[name]) else source[name]) for name in source_names)
        f=con.execute("SELECT * FROM eligible_families").fetchnumpy()
        ss.append(src);ff.append(f)
        con.unregister("text_rows")
    con.close()
    src=tuple(np.concatenate(z) for z in zip(*ss))
    f={k:np.concatenate([z[k] for z in ff]) for k in ff[0]}
    del ss,ff,source

offset=0
for field in names:
    rows=np.flatnonzero(fields==field)
    k=config["openalex_topics_by_field"][field]
    if args.design == "author":
        for i,seed in enumerate(seeds[:3]):
            # Assignments are row aligned with the shared projection.
            if field==names[0]:
                table=pq.read_table(txt/f"data/text/k1302_seed{seed}.parquet",columns=["work_id","text_cluster_id"])
                assert table["work_id"].equals(metadata["work_id"])
                labels[i,:]=table["text_cluster_id"].to_numpy()
            labels[i,rows]+=offset
    with threadpool_limits(limits=4):
        train=np.ascontiguousarray(projection[training_rows[fields[training_rows]==field]])
        vectors=np.ascontiguousarray(projection[rows])
        for i,seed in enumerate(new, len(seeds)-len(new)):
            model=MiniBatchKMeans(n_clusters=k,random_state=seed,batch_size=8192,n_init=3,max_iter=100,reassignment_ratio=0.001).fit(train)
            for start in range(0,len(rows),100000):
                labels[i,rows[start:start+100000]]=model.predict(vectors[start:start+100000])+offset
        del train,vectors
    offset+=k
assert offset==1302 and labels.max()<offset
del fields,projection,training_rows

def counts(seed, src):
    rid,sy,journal,oa,authors,sjr=src
    cells=labels[seed,rid].astype(np.int32)*8+sy
    journal_key=cells.astype(np.int64)*(int(journal.max())+1)+journal
    occupied,jcounts=np.unique(journal_key,return_counts=True)
    idx=occupied//(int(journal.max())+1)
    m=1302*8
    sizes=np.bincount(cells,minlength=m)
    sumsq=np.bincount(idx,weights=jcounts.astype(float)**2,minlength=m)
    max_j=np.zeros(m)
    np.maximum.at(max_j,idx,jcounts)
    def avg(values):
        known=np.isfinite(values)
        return np.bincount(cells[known],weights=values[known],minlength=m)/np.maximum(1,np.bincount(cells[known],minlength=m))
    a=np.stack((np.log(np.maximum(sizes,1)**2/np.maximum(sumsq,1)),np.log(np.maximum(sizes,1)),max_j/np.maximum(sizes,1),avg(oa),avg(authors),avg(sjr)),axis=-1)
    sjr_known=np.bincount(cells[np.isfinite(sjr)],minlength=m)
    return a,(sizes>=20)&(sjr_known>0)

def fit(exp,topics,field_year,y,n,offset,author):
    rows=np.arange(len(y))
    ft=np.r_[topics,1302+field_year]
    z=sparse.csr_matrix((np.ones(len(ft)),(np.tile(rows,2),ft)),shape=(len(y),1350))
    x=exp.copy()
    x[:,1:]=(x[:,1:]-x[:,1:].mean(axis=0))/x[:,1:].std(axis=0)
    X=sparse.hstack((sparse.csr_matrix(x),z),format="csr")
    b=np.zeros(X.shape[1])
    ridge=1e-7
    penalty=sparse.eye(len(b),format="csc")*ridge
    def objective(b):
        logits=offset+X@b
        return -np.sum(y*log_expit(logits)+(n-y)*log_expit(-logits))+ridge*np.dot(b,b)/2
    for it in range(80):
        prob=expit(offset+X@b)
        score=y-n*prob
        g=X.T@score-ridge*b
        w=np.maximum(n*prob*(1-prob),1e-13)
        h=(X.T@X.multiply(w[:,None])).tocsc()+penalty
        if np.max(np.abs(g))<5e-4:
            unit=np.zeros(len(b)); unit[0]=1
            influence=X@spsolve(h,unit)
            group_scores=np.bincount(author,weights=influence*score)
            k=len(group_scores)
            se=np.sqrt(np.sum(group_scores**2)*k/(k-1))
            effects=100*np.expm1(np.log(2)*(b[0]+np.array([0,-1.96,1.96])*se))
            return effects
        step=spsolve(h,g)
        old=objective(b)
        scale=1.
        while objective(b+scale*step)>old-1e-4*scale*np.dot(g,step)+1e-8 and scale>1e-7:
            scale*=0.5
        b+=scale*step
    raise RuntimeError(f"Solver did not converge: {np.max(np.abs(g))}")


writer = csv.writer(sys.stdout, lineterminator='\n')
writer.writerow(['design','universe','seed','effect_percent','confidence_low','confidence_high','clusters','common_groups','estimation_groups'])
if args.design == "author":
    start=np.r_[0,np.flatnonzero(members["group_id"][1:]!=members["group_id"][:-1])+1]
    assert np.array_equal(members["group_id"][start],g["group_id"])
    r=members["row_id"]
    year=(g["publication_year"]-2016).astype(np.int32)
    all_topics=[]
    all_contexts=[]
    keep=np.ones(len(year),bool)
    for i,seed in enumerate(seeds):
        context,support=counts(i,src)
        group_labels=labels[i,r]
        low=np.minimum.reduceat(group_labels,start)
        high=np.maximum.reduceat(group_labels,start)
        cells=low.astype(np.int32)*8+year
        keep&=(low==high)&support[cells]
        all_topics.append(low)
        all_contexts.append(context)
    fyear=np.array([names.index(f)*8+y for f,y in zip(g["analytic_field"][keep],year[keep])])
    _,author=np.unique(g["corresponding_author_id"][keep],return_inverse=True)
    y=g["cy"][keep].astype(float); total=y+g["wy"][keep]
    offset=np.log(g["cn"][keep]/g["wn"][keep])
    for i,seed in enumerate(seeds):
        t=all_topics[i][keep].astype(np.int32)
        if seed >= 101:
            effects=fit(all_contexts[i][t*8+year[keep]],t,fyear,y,total,offset,author)
            writer.writerow(["author","full",seed,*[round(v,5) for v in effects],1302,int(keep.sum()),int(keep.sum())])
else:
    field_map=np.repeat(np.arange(6),[config["openalex_topics_by_field"][f] for f in names])
    ctx=[];cells=[]
    keep=np.ones(len(f["row_id"]),bool)
    for i,seed in enumerate(seeds):
        context,support=counts(i,src)
        cell=labels[i,f["row_id"]].astype(np.uint16)*8+f["year"].astype(np.uint16)
        ctx.append(context)
        cells.append(cell)
        keep &= support[cell]
    m=1302*8
    # Prune cells without both opportunity types or observed links in every partition.
    while True:
        initial=keep.sum()
        current=np.flatnonzero(keep)
        for cell in cells:
            c=cell[current]
            support=(np.bincount(c,weights=f["wn"][current],minlength=m)>0)&(np.bincount(c,weights=f["cn"][current],minlength=m)>0)&(np.bincount(c,weights=(f["wy"]+f["cy"])[current],minlength=m)>0)
            keep[current] &= support[c]
        if keep.sum()==initial:break
    for i,seed in enumerate(seeds):
        agg=[np.bincount(cells[i][keep],weights=f[key][keep],minlength=m) for key in ("wn","cn","wy","cy")]
        wn,cn,wy,cy=agg
        use=(wn>0)&(cn>0)&(wy+cy>0)
        ids=np.flatnonzero(use);t=ids//8
        fy=field_map[t]*8+ids%8
        _,cluster=np.unique(t,return_inverse=True)
        effects=fit(ctx[i][use],t,fy,cy[use],(cy+wy)[use],np.log(cn[use]/wn[use]),cluster)
        writer.writerow(["topic","full",seed,*[round(v,5) for v in effects],1302,int(keep.sum()),len(ids)])
