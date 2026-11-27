"""Measure EffJ in the focal topic during each follow-on paper's publication year."""

from pathlib import Path

import duckdb


DATA = Path("revision/analysis/data")
OUTPUT = Path("revision/analysis/claim_audit")
with duckdb.connect() as connection:
    connection.execute("SET threads=4; SET memory_limit='5GB'")
    connection.execute(f"ATTACH '{DATA / 'follow_on.duckdb'}' AS timing (READ_ONLY)")
    connection.execute(f"""
        COPY (
            WITH eligible AS (
                SELECT focal_work_id, topic_id, member_count
                FROM read_parquet('{DATA / 'family_timing.parquet'}')
                WHERE universe = 'full' AND within_possible_pairs > 0 AND cross_possible_pairs > 0
            )
            SELECT m.focal_work_id, count(e.log_eff_j) AS focal_topic_exposure_observed,
                   avg(e.log_eff_j) AS focal_topic_followon_year_log_eff_j
            FROM read_parquet('{DATA / 'members.parquet'}') m
            JOIN eligible f USING (focal_work_id)
            LEFT JOIN timing.extended_exposure e
              ON e.universe = m.universe AND e.publication_year = m.citing_year AND e.topic_id = f.topic_id
            WHERE m.universe = 'full'
            GROUP BY m.focal_work_id
        ) TO '{OUTPUT / 'follow_on_focal_topic.parquet'}' (FORMAT PARQUET)
    """)
