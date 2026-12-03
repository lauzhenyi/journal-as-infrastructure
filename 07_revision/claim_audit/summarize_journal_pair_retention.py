"""Describe the full-data opportunities retained by ordered journal-pair fixed effects.

Appendix E, "Proximity between journals": starting from the 67,169,368
opportunities retained by the direct paper-pair model (Eq. 18; focal-paper and
later-year fixed effects), adding a fixed effect for each ordered pair of
journals (later paper's journal, earlier paper's journal) keeps only
opportunities whose groups have more than one observation and at least one
citation. This script applies that rule iteratively to all three sets of
fixed effects and describes retained and excluded opportunities.

Writes revision/analysis/claim_audit/journal_pair_retention.csv.
Run from the project root. Reads only the columns it needs (about 15 GB).
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq

PAIRS = Path("results/direct_outcome_gap/pair_level_boundary_pairs.parquet")
OUTPUT = Path("revision/analysis/claim_audit/journal_pair_retention.csv")
COLUMNS = ["focal_work_id", "focal_topic_id", "later_date", "later_source_id",
           "earlier_source_id", "same_journal", "tie_count", "openalex_log_eff_j"]


def codes(column):
    """Integer codes for a string column."""
    return pc.dictionary_encode(column).combine_chunks().indices.to_numpy()


def retained_rows(groups, outcomes, active):
    """Iteratively drop groups with one observation or no citations."""
    while True:
        previous = active.copy()
        for group in groups:
            size = group.max() + 1
            counts = np.bincount(group[active], minlength=size)
            cites = np.bincount(group[active], weights=outcomes[active], minlength=size)
            active &= (counts[group] > 1) & (cites[group] > 0)
        if np.array_equal(active, previous):
            return active


table = pq.read_table(PAIRS, columns=COLUMNS, filters=[("universe", "=", "full")])
focal = codes(table["focal_work_id"])
topic = codes(table["focal_topic_id"])
later_year = pc.year(table["later_date"]).to_numpy()
later_journal = codes(table["later_source_id"]).astype(np.int64)
earlier_journal = codes(table["earlier_source_id"]).astype(np.int64)
same_journal = table["same_journal"].to_numpy().astype(bool)
ties = table["tie_count"].to_numpy().astype(np.float64)
log_effj = table["openalex_log_eff_j"].to_numpy()
del table

# The journal dictionaries are encoded separately, so map them to one index.
journal_ids = np.unique(np.concatenate([later_journal, earlier_journal]))
pair_key = later_journal * (journal_ids.max() + 1) + earlier_journal
_, journal_pair = np.unique(pair_key, return_inverse=True)
_, year_code = np.unique(later_year, return_inverse=True)

original = retained_rows([focal, year_code], ties, np.ones(len(ties), dtype=bool))
ordered = retained_rows([focal, year_code, journal_pair], ties, original.copy())
print(f"focal and later-year FE: {original.sum():,}; with ordered journal-pair FE: {ordered.sum():,}")

rows = []
for same in (False, True):
    for kept in (True, False):
        mask = original & (same_journal == same) & (ordered == kept)
        n = int(mask.sum())
        cites = ties[mask]
        rate = cites.mean()
        # 95% interval for the rate, clustered by subfield (focal OpenAlex topic)
        by_topic_n = np.bincount(topic[mask], minlength=topic.max() + 1)
        by_topic_y = np.bincount(topic[mask], weights=cites, minlength=topic.max() + 1)
        used = by_topic_n > 0
        g = used.sum()
        resid = by_topic_y[used] - rate * by_topic_n[used]
        se = np.sqrt(g / (g - 1) * np.sum(resid ** 2)) / n
        pair_sizes = np.bincount(journal_pair[mask])
        rows.append({
            "same_journal": same, "retained": kept, "observations": n,
            "citations": int(cites.sum()), "citation_rate": rate,
            "journal_pairs": int((pair_sizes > 0).sum()),
            "median_opportunities_per_pair": float(np.median(pair_sizes[pair_sizes > 0])),
            "median_effj": float(np.exp(np.median(log_effj[mask]))),
            "ci_low": rate - 1.96 * se, "ci_high": rate + 1.96 * se,
            "topic_clusters": int(g),
        })
pd.DataFrame(rows).to_csv(OUTPUT, index=False)
print(pd.DataFrame(rows).to_string())
