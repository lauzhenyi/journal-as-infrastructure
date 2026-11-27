"""Build the journal overlap of early and late papers in each focal family."""

from pathlib import Path

import duckdb


DATA = Path("revision/analysis/data")
OUTPUT = Path("revision/analysis/claim_audit")
with duckdb.connect() as connection:
    connection.execute("SET threads=4; SET memory_limit='5GB'")
    connection.execute(f"ATTACH '{DATA / 'follow_on.duckdb'}' AS follow_on (READ_ONLY)")
    query = f"""
        WITH families AS (
            SELECT universe, focal_work_id, member_count, eligible_late_citers
            FROM read_parquet('{DATA / 'later_family.parquet'}')
        ), early AS (
            SELECT universe, focal_work_id, citing_source_id, count(*) AS papers
            FROM read_parquet('{DATA / 'members.parquet'}')
            SEMI JOIN families USING (universe, focal_work_id)
            GROUP BY ALL
        ), late AS (
            SELECT universe, focal_work_id, citing_source_id, count(*) AS papers
            FROM follow_on.late_members
            SEMI JOIN families USING (universe, focal_work_id)
            GROUP BY ALL
        ), late_totals AS (
            SELECT universe, focal_work_id, sum(papers) AS papers
            FROM late GROUP BY ALL
        ), overlap AS (
            SELECT universe, focal_work_id, sum(early.papers * late.papers) AS same_source_pairs,
                   sum(late.papers) AS late_papers_with_early_source
            FROM early JOIN late USING (universe, focal_work_id, citing_source_id)
            GROUP BY ALL
        )
        SELECT universe, focal_work_id,
               coalesce(same_source_pairs, 0)::DOUBLE / (member_count * eligible_late_citers)
                   AS same_source_opportunity_share,
               coalesce(late_papers_with_early_source, 0)::DOUBLE / eligible_late_citers
                   AS late_share_with_early_source,
               papers IS DISTINCT FROM eligible_late_citers AS count_mismatch
        FROM families LEFT JOIN overlap USING (universe, focal_work_id)
        LEFT JOIN late_totals USING (universe, focal_work_id)
    """
    connection.execute(f"COPY ({query}) TO '{OUTPUT / 'later_context.parquet'}' (FORMAT PARQUET)")
