"""Estimate the observed citation gap and summarize the complete shuffles."""
import argparse
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

root = Path("revision/analysis")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--observed-only", action="store_true")
args = parser.parse_args()

references = []
with duckdb.connect(config={"threads": 4, "memory_limit": "8GB"}) as con:
    con.execute(f"ATTACH '{root}/data/journal_analysis.duckdb' AS prepared (READ_ONLY)")
    panel = "results/direct_outcome_gap/temporal_coordination_topic_year.parquet"
    con.execute(f"""CREATE VIEW panel AS SELECT * FROM read_parquet('{panel}')""")
    for universe in ("full",):
        counts = con.execute("""
            SELECT topic_id, log_eff_j, within_possible_pairs AS same_n,
                   within_possible_pairs+cross_possible_pairs AS total_n,
                   within_ties AS same_y, within_ties+cross_ties AS total_y
            FROM prepared.families
            SEMI JOIN panel USING (universe, analytic_field, publication_year, topic_id)
            WHERE universe = ?
        """, [universe]).fetchnumpy()
        expected_n, expected_y = con.execute(
            "SELECT sum(possible_pairs), sum(tie_count) FROM panel WHERE universe = ?",
            [universe],
        ).fetchone()
        assert counts["total_n"].sum() == expected_n
        assert counts["total_y"].sum() == expected_y
        center = np.median(counts["log_eff_j"])
        x = counts["log_eff_j"] - center
        share = counts["same_n"] / counts["total_n"]
        weight = counts["same_n"] * (1 - share)
        outcome = counts["same_y"] - share * counts["total_y"]

        # Within-family normal equations using counts for each boundary.
        cross_product = np.array([
            [weight.sum(), np.dot(weight, x)],
            [np.dot(weight, x), np.dot(weight, x * x)],
        ])
        bread = np.linalg.inv(cross_product)
        coefficient = bread @ np.array([outcome.sum(), np.dot(x, outcome)])
        residual = outcome - weight * (coefficient[0] + coefficient[1] * x)
        topic, topics = pd.factorize(counts["topic_id"])
        scores = np.column_stack((
            np.bincount(topic, weights=residual),
            np.bincount(topic, weights=residual * x),
        ))
        # fixest counts the two slopes and one intercept for nested family effects.
        adjustment = len(topics) / (len(topics) - 1) * (expected_n - 1) / (expected_n - 3)
        se = np.sqrt(adjustment * np.square(scores @ bread[:, 0]).sum())
        references.append(dict(
            universe=universe, estimate=100 * coefficient[0],
            confidence_low=100 * (coefficient[0] - 1.96 * se),
            confidence_high=100 * (coefficient[0] + 1.96 * se),
            observations=int(expected_n), median_effj=np.exp(center),
        ))
reference = pd.DataFrame(references)
if args.observed_only:
    reference.to_csv(root / "claim_audit/fine_permutation_level_reference.csv", index=False)
    print(reference.to_string(index=False))
    raise SystemExit(0)

data = pd.read_csv(root / "fine_cluster_permutation_statistics.csv")
assert len(data) == 1000 and data.universe.eq("full").all() and not data.draw.duplicated().any()
for row in references:
    observed = data.loc[data.universe.eq(row["universe"]) & data.draw.eq(0)].iloc[0]
    assert observed.pairs == row["observations"]
    np.testing.assert_allclose(observed.level, row["estimate"], rtol=1e-6)
    np.testing.assert_allclose(observed.median_effj, row["median_effj"], rtol=1e-10)

rows = []
for universe, group in data.groupby("universe"):
    observed = group.loc[group.draw.eq(0)].iloc[0]
    null = group.loc[group.draw.gt(0)]
    rows.append(dict(universe=universe, opportunities=int(observed.pairs), families=int(observed.families),
        median_effj=observed.median_effj,observed_gap_pp=observed.level,
        null_mean_gap_pp=null.level.mean(),null_low_gap_pp=null.level.quantile(.025),
        null_high_gap_pp=null.level.quantile(.975),upper_tail_p=(1+null.level.ge(observed.level).sum())/(1+len(null)),
        shuffles=len(null)))
pd.DataFrame(rows).to_csv(root / "claim_audit/fine_permutation_level.csv",index=False)
reference.to_csv(root / "claim_audit/fine_permutation_level_reference.csv", index=False)
