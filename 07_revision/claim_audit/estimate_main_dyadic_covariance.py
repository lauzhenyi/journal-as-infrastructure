"""Compute topic and shared-paper covariance for the main topic-year slope."""

from math import expm1, log

import duckdb
import pandas as pd


def estimate(con, scores_path, universe, destination):
    con.execute(f"""
        CREATE TEMP TABLE cell_scores AS
        SELECT * FROM read_parquet('{scores_path}');

        CREATE TABLE pair_scores AS
        SELECT o.later, o.earlier, f.topic_id,
               s.influence_weight * (o.tie - s.rate) AS score
        FROM opportunities o JOIN families f USING (family)
        JOIN cell_scores s USING (analytic_field, publication_year, topic_id, is_cross_journal);

        CREATE TABLE dyad_topic AS
        SELECT later, earlier, topic_id, sum(score) AS score FROM pair_scores GROUP BY ALL;

        CREATE TABLE node_topic AS
        SELECT node, topic_id, sum(score) AS score
        FROM dyad_topic CROSS JOIN LATERAL (VALUES (later), (earlier)) endpoints(node)
        GROUP BY ALL;
    """)
    topic_variance, dyad_variance, overlap = con.execute("""
        SELECT
        (SELECT sum(total * total) FROM
            (SELECT sum(score) AS total FROM dyad_topic GROUP BY topic_id)),
        (SELECT sum(total * total) FROM
            (SELECT sum(score) AS total FROM node_topic GROUP BY node))
        - (SELECT sum(total * total) FROM
            (SELECT sum(score) AS total FROM dyad_topic GROUP BY later, earlier)),
        (SELECT sum(score * score) FROM node_topic) - (SELECT sum(score * score) FROM dyad_topic)
    """).fetchone()
    target, b, n = con.execute("""
        SELECT first(expected_topic_variance), first(coefficient), count(*) FROM cell_scores
    """).fetchone()
    if abs(topic_variance / target - 1) > 1e-5:
        raise ValueError("Disaggregated topic scores fail to reproduce the aggregate topic variance.")
    opportunities = con.execute("SELECT count(*) FROM pair_scores").fetchone()[0]
    records = []
    for name, var in (("Topic", topic_variance), ("Dyadic", dyad_variance),
                      ("Topic and dyadic", topic_variance + dyad_variance - overlap)):
        if var <= 0:
            raise ValueError(f"Nonpositive variance for {universe}, {name}.")
        s = var ** .5
        effect, low, high = [100 * expm1(log(2) * (b + k * s)) for k in (0, -1.96, 1.96)]
        records.append(dict(universe=universe, inference=name, coefficient=b, standard_error=s,
                            effect_percent=effect, confidence_low=low, confidence_high=high,
                            observations=n, opportunities=opportunities))
    pd.DataFrame(records).to_csv(destination, index=False)
