#!/usr/bin/env python3
"""Assign the established text taxonomies to all source and follow-on papers."""

from pathlib import Path
import json
import time

import duckdb
import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from sklearn.cluster import MiniBatchKMeans
from sklearn.feature_extraction.text import HashingVectorizer
from sklearn.preprocessing import normalize
from threadpoolctl import threadpool_limits


ROOT = Path.cwd()
DATA = ROOT / "revision/analysis/data"
TEXT = DATA / "text"
RESULTS = ROOT / "results/direct_outcome_gap"
RAW = Path("/Volumes/Extreme SSD/openalex_20260203")
source_records = TEXT / "text_records.parquet"
extra_records = TEXT / "followon_text_records.parquet"
assignment_path = RESULTS / "text_only_cluster_assignments.parquet"
model_path = RESULTS / "text_only_cluster_model.joblib"
metadata_path = RESULTS / "text_only_cluster_metadata.json"
fine_path = TEXT / "k2500_seed17.parquet"
con = duckdb.connect(config={"threads": 4, "memory_limit": "10GB"})
con.execute(f"ATTACH '{DATA}/journal_analysis.duckdb' AS prepared (READ_ONLY)")
con.execute(f"""CREATE TEMP TABLE requested AS SELECT work_id FROM prepared.articles
    WHERE universe='full' UNION SELECT DISTINCT citing_work_id AS work_id
    FROM prepared.members m SEMI JOIN (
      SELECT f.universe,f.focal_work_id FROM prepared.families f SEMI JOIN (
        SELECT DISTINCT universe,analytic_field,publication_year,topic_id
        FROM read_parquet('{RESULTS}/temporal_coordination_topic_year.parquet')
      ) p USING(universe,analytic_field,publication_year,topic_id)
    ) f USING(universe,focal_work_id)""")
con.execute(f"""CREATE TEMP TABLE extra AS SELECT r.work_id FROM requested r
    ANTI JOIN read_parquet('{source_records}') s USING(work_id)""")
extra_count = con.execute("SELECT count(*) FROM extra").fetchone()[0]
if not extra_records.exists():
    con.execute(f"""COPY (
      SELECT e.work_id,coalesce(a.analytic_field,w.primary_field_name) AS analytic_field,
        coalesce(a.publication_year,w.publication_year) AS publication_year,
        coalesce(a.topic_id,w.primary_topic_id) AS topic_id,
        coalesce(t.title,'') || ' ' || left(coalesce(t.abstract,''),1500) AS document_text
      FROM extra e JOIN read_parquet('{RAW}/analytic_work_text/*.parquet') t USING(work_id)
      LEFT JOIN (SELECT work_id,analytic_field,publication_year,topic_id FROM prepared.articles
                 WHERE universe='full') a USING(work_id)
      LEFT JOIN read_parquet('{DATA}/work_metadata.parquet') w USING(work_id)
      ORDER BY e.work_id
    ) TO '{extra_records}' (FORMAT PARQUET,COMPRESSION ZSTD)""")
assert pq.ParquetFile(extra_records).metadata.num_rows == extra_count
assert con.execute(f"SELECT count(*) FROM read_parquet('{extra_records}') WHERE length(trim(document_text))=0 OR publication_year IS NULL").fetchone()[0] == 0
print(f"Additional text records: {extra_count:,}", flush=True)

vectorizer = HashingVectorizer(n_features=32768,alternate_sign=False,norm="l2",
    stop_words="english",ngram_range=(1,2),dtype=np.float32)
with threadpool_limits(limits=4):
    if not model_path.exists():
        training = con.execute(f"""SELECT document_text FROM read_parquet('{source_records}')
          QUALIFY row_number() OVER(PARTITION BY analytic_field
            ORDER BY hash(work_id || ':fit:20260826')) <= 20000""").fetchdf()
        model = MiniBatchKMeans(n_clusters=256,random_state=20260826,batch_size=4096,
                               n_init=3,max_iter=100,reassignment_ratio=0.01)
        model.fit(vectorizer.transform(training.document_text))
        joblib.dump(model,model_path,compress=3)
        print(f"Trained the established 256-cluster model on {len(training):,} papers",flush=True)
        del training
    else:
        model = joblib.load(model_path)
    svd = joblib.load(TEXT / "text_projection.joblib")
    fine_model = joblib.load(TEXT / "k2500_seed17.joblib")
    fine_ids = set(pq.read_table(fine_path,columns=["work_id"]).column(0).to_pylist())
    old_fine = pq.ParquetFile(fine_path)
    fine_temporary = fine_path.with_suffix(".partial.parquet")
    fine_writer = pq.ParquetWriter(fine_temporary,old_fine.schema_arrow,compression="zstd")
    for batch in old_fine.iter_batches(batch_size=100000):
        fine_writer.write_batch(batch)
    assignment_temporary = assignment_path.with_suffix(".partial.parquet")
    assignment_writer = None
    total = 0
    started = time.time()
    for records in (source_records,extra_records):
        for batch in pq.ParquetFile(records).iter_batches(batch_size=25000):
            frame = batch.to_pandas()
            matrix = vectorizer.transform(frame.document_text)
            labels = model.predict(matrix)
            out = pa.table({"work_id":frame.work_id,
                            "publication_year":frame.publication_year.astype("int16"),
                            "analytic_field":frame.analytic_field,
                            "text_cluster_id":labels.astype("int16")})
            if assignment_writer is None:
                assignment_writer = pq.ParquetWriter(assignment_temporary,out.schema,compression="zstd")
            assignment_writer.write_table(out)
            if records == extra_records:
                needed = ~frame.work_id.isin(fine_ids)
                if needed.any():
                    extra_frame = frame.loc[needed,["work_id","analytic_field","publication_year","topic_id"]].copy()
                    extra_frame["text_cluster_id"] = fine_model.predict(normalize(svd.transform(matrix[needed.to_numpy()])))
                    fine_writer.write_table(pa.Table.from_pandas(extra_frame,preserve_index=False).cast(old_fine.schema_arrow))
            total += len(frame)
            if total % 250000 == 0:
                print(f"Assigned {total:,} papers in {time.time()-started:.0f}s",flush=True)
    assignment_writer.close()
    fine_writer.close()
    assert total == con.execute("SELECT count(*) FROM requested").fetchone()[0]
    assignment_temporary.replace(assignment_path)
    fine_temporary.replace(fine_path)
metadata_path.write_text(json.dumps({
    "random_seed":20260826,"n_features":32768,"n_clusters":256,"fit_per_field":20000,
    "training_rows":120000,"assigned_rows":total,
    "assignment_population":"All eligible source articles and every follow-on paper; no sampling",
    "text_input":"Title plus first 1,500 abstract characters",
    "excluded_inputs":["citations","journal name","OpenAlex topic","OpenAlex subfield"],
},indent=2)+"\n")
con.close()
print(f"Complete text assignment: {total:,} papers",flush=True)
