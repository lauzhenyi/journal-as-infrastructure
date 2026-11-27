"""Count citation opportunities excluded by the different-publication-date rule."""

from pathlib import Path

import duckdb


DATA = Path("revision/analysis/data")
OUTPUT = Path("revision/analysis/claim_audit")
with duckdb.connect() as connection:
    connection.execute("SET threads=4; SET memory_limit='5GB'")
    connection.execute(f"""
        COPY (
            WITH multi_paper_dates AS (
                SELECT universe, focal_work_id, citing_date, citing_source_id, count(*) AS papers
                FROM read_parquet('{DATA / 'members.parquet'}')
                WHERE focal_year >= 2016
                GROUP BY ALL
            ), same_dates AS (
                SELECT universe, focal_work_id, citing_date,
                       sum(papers) AS total_papers, sum(papers * (papers - 1) / 2) AS within_pairs
                FROM multi_paper_dates GROUP BY ALL
                HAVING sum(papers) > 1
            )
            SELECT f.universe, f.analytic_field, f.publication_year, f.topic_id,
                   sum(d.within_pairs) AS same_date_within,
                   sum(d.total_papers * (d.total_papers - 1) / 2 - d.within_pairs) AS same_date_cross
            FROM same_dates d JOIN read_parquet('{DATA / 'families.parquet'}') f
            USING (universe, focal_work_id)
            GROUP BY ALL
        ) TO '{OUTPUT / 'same_date_counts.csv'}' (FORMAT CSV, HEADER)
    """)
