#!/usr/bin/env python3
"""Complete SPECTER2 coverage for every eligible follow-on paper."""

from pathlib import Path
import json
import time

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
from adapters import AutoAdapterModel
from transformers import AutoTokenizer


ROOT = Path.cwd()
DATA = ROOT / "revision/analysis/data"
OUTPUT = DATA / "specter2"
RAW = Path("/Volumes/Extreme SSD/openalex_20260203")
OUTPUT.mkdir(exist_ok=True)
torch.set_num_threads(4)
if not torch.backends.mps.is_available():
    raise RuntimeError("The Mac GPU is required to complete the missing vectors.")

con = duckdb.connect(config={"threads": 4, "memory_limit": "8GB"})
con.execute(f"ATTACH '{DATA}/journal_analysis.duckdb' AS prepared (READ_ONLY)")
con.execute(f"""CREATE TEMP TABLE families AS
    SELECT f.universe,f.focal_work_id FROM prepared.families f SEMI JOIN (
      SELECT DISTINCT universe,analytic_field,publication_year,topic_id
      FROM read_parquet('{ROOT}/results/direct_outcome_gap/temporal_coordination_topic_year.parquet')
    ) p USING(universe,analytic_field,publication_year,topic_id)""")
con.execute("""CREATE TEMP TABLE requested AS SELECT DISTINCT citing_work_id AS work_id
    FROM prepared.members SEMI JOIN families USING(universe,focal_work_id)""")
con.execute(f"""CREATE TEMP TABLE missing AS SELECT r.work_id FROM requested r
    ANTI JOIN read_parquet('{RAW}/embeddings/output_embeddings/*/*/index.parquet') i USING(work_id)""")
frame = con.execute(f"""SELECT m.work_id,t.title,t.abstract FROM missing m
    JOIN read_parquet('{RAW}/analytic_work_text/*.parquet') t USING(work_id)
    ORDER BY m.work_id""").fetchdf()
assert len(frame) == con.execute("SELECT count(*) FROM missing").fetchone()[0]
assert not frame.work_id.duplicated().any()
assert frame.abstract.notna().all()
con.close()

hub = Path.home() / ".cache/huggingface/hub"
base = next(p for p in (hub / "models--allenai--specter2_base/snapshots").iterdir()
            if (p / "config.json").exists() and (p / "pytorch_model.bin").exists())
adapter = next(p for p in (hub / "models--allenai--specter2/snapshots").iterdir()
               if (p / "pytorch_adapter.bin").exists())
tokenizer = AutoTokenizer.from_pretrained(str(base), local_files_only=True)
model = AutoAdapterModel.from_pretrained(str(base), local_files_only=True)
model.load_adapter(str(adapter), load_as="specter2", set_active=True)
model.to(device="mps", dtype=torch.float16).eval()

index_path = OUTPUT / "missing_pair_embedding_index.parquet"
array_path = OUTPUT / "missing_pair_embeddings.npy"
metadata_path = OUTPUT / "missing_pair_embeddings.json"
index = pa.table({"work_id": frame.work_id, "row_id": np.arange(len(frame), dtype=np.int64)})
completed = 0
if metadata_path.exists():
    metadata = json.loads(metadata_path.read_text())
    assert metadata["rows"] == len(frame)
    assert pq.read_table(index_path).equals(index)
    completed = metadata["completed_rows"]
pq.write_table(index, index_path, compression="zstd")
vectors = np.lib.format.open_memmap(array_path, mode="r+" if completed else "w+",
                                  dtype="float32", shape=(len(frame), 768))
started = time.time()
start_row = completed
print(f"Missing SPECTER2 vectors: {len(frame):,}; completed: {completed:,}", flush=True)
for lo in range(completed, len(frame), 32):
    batch = frame.iloc[lo:lo + 32]
    texts = [("" if title is None else title) + tokenizer.sep_token + abstract
             for title, abstract in zip(batch.title, batch.abstract)]
    encoded = tokenizer(texts, padding=True, truncation=True, max_length=512,
                        return_tensors="pt", return_token_type_ids=False)
    encoded = {k: v.to("mps") for k, v in encoded.items()}
    with torch.inference_mode():
        values = model(**encoded).last_hidden_state[:, 0, :].float().cpu().numpy()
    assert np.isfinite(values).all()
    vectors[lo:lo + len(batch)] = values
    completed = lo + len(batch)
    if completed % 2048 == 0 or completed == len(frame):
        vectors.flush()
        metadata_path.write_text(json.dumps({
            "base_model": "allenai/specter2_base", "adapter": "allenai/specter2",
            "max_length": 512, "rows": len(frame), "completed_rows": completed,
            "status": "complete" if completed == len(frame) else "running",
            "device": "mps", "inference_dtype": "float16",
        }, indent=2) + "\n")
        rate = (completed - start_row) / (time.time() - started)
        print(f"SPECTER2 {completed:,}/{len(frame):,}; {rate:.1f} papers/s", flush=True)
del vectors
