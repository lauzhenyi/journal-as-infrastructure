"""Describe the citation opportunities retained by directed journal-pair fixed effects."""

from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq


OUTPUT = Path("revision/analysis/claim_audit")
DATA = Path("revision/analysis/data")
columns = [
    "universe", "focal_work_id", "later_date", "later_source_id", "earlier_source_id",
    "same_journal", "tie_count", "cosine_similarity", "openalex_log_eff_j",
]


def retained_rows(data, effects):
    active = np.ones(len(data), dtype=bool)
    outcomes = data.tie_count.to_numpy()
    group_ids = [pd.factorize(data[column])[0] for column in effects]
    while True:
        previous = active.copy()
        for group in group_ids:
            counts = np.bincount(group[active], minlength=group.max() + 1)
            citations = np.bincount(group[active], weights=outcomes[active], minlength=group.max() + 1)
            active &= (counts[group] > 1) & (citations[group] > 0)
        if np.array_equal(active, previous):
            return active


results = []
reference = pd.read_csv(DATA.parent / "pair_structure_results.csv").set_index(["universe", "specification"])
for universe in ("full",):
    table = pq.read_table(DATA / "pairs_enriched.parquet", columns=columns,
                          filters=[("universe", "=", universe)], use_threads=False)
    if any(column.null_count for column in table.columns):
        raise ValueError(f"Unexpected missing model inputs in {universe}")
    group = table.to_pandas(types_mapper=pd.ArrowDtype)
    group["later_year"] = group.later_date.dt.year
    group["journal_pair"] = pd.factorize(pd.MultiIndex.from_frame(
        group[["later_source_id", "earlier_source_id"]]
    ))[0]
    original = retained_rows(group, ["focal_work_id", "later_year"])
    directed = retained_rows(group, ["focal_work_id", "later_year", "journal_pair"])
    expected = tuple(reference.loc[(universe, spec), "observations"] for spec in (
        "Baseline: family and later-year FE", "Journal-pair FE: ordered_journal_pair"))
    if (original.sum(), directed.sum()) != expected:
        raise ValueError(f"Fixed-effect samples differ in {universe}: {(original.sum(), directed.sum())}")
    result = group.loc[original, :].copy()
    result["retained"] = directed[original]
    for (retained, same_journal), rows in result.groupby(["retained", "same_journal"]):
        sizes = rows.groupby("journal_pair").size()
        results.append({
            "universe": universe, "retained_by_directed_journal_pair_fe": retained,
            "same_journal": same_journal, "observations": len(rows), "citation_rate": rows.tie_count.mean(),
            "ordered_journal_pairs": len(sizes), "median_opportunities_per_pair": sizes.median(),
            "mean_similarity": rows.cosine_similarity.mean(),
            "median_effj": np.exp(rows.openalex_log_eff_j.median()),
        })
    del table, group, result, rows, original, directed
pd.DataFrame(results).to_csv(OUTPUT / "journal_pair_support.csv", index=False)
