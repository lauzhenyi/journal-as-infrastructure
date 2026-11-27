"""Remove each family's early papers from its own follow-on-year EffJ exposure."""

from pathlib import Path

import duckdb


DATA = Path("revision/analysis/data")
OUTPUT = Path("revision/analysis/claim_audit")
with duckdb.connect() as connection:
    connection.execute("SET threads=4; SET memory_limit='5GB'; SET preserve_insertion_order=false")
    connection.execute(f"ATTACH '{DATA / 'journal_analysis.duckdb'}' AS journal (READ_ONLY)")
    connection.execute(f"ATTACH '{DATA / 'follow_on.duckdb'}' AS timing (READ_ONLY)")
    connection.execute("""
        CREATE TEMP TABLE counts AS
        WITH article_sources AS (
            SELECT publication_year, topic_id, source_id
            FROM journal.articles WHERE universe = 'full'
            UNION ALL
            SELECT publication_year, primary_topic_id, source_id
            FROM timing.work_metadata
            WHERE publication_year >= 2024 AND lower(primary_field_name) IN (
                'agricultural and biological sciences', 'chemistry', 'earth and planetary sciences',
                'materials science', 'medicine', 'physics and astronomy'
            )
        )
        SELECT publication_year, topic_id, source_id, count(*) AS papers
        FROM article_sources GROUP BY ALL;

        CREATE TEMP TABLE concentration AS
        SELECT publication_year, topic_id, sum(papers) AS n, sum(papers * papers) AS q
        FROM counts GROUP BY ALL HAVING sum(papers) >= 20;
    """)
    discrepancies = connection.execute("""
        SELECT count(*)
        FROM concentration c FULL JOIN
             (SELECT * FROM timing.extended_exposure WHERE universe = 'full') e
        USING (publication_year, topic_id)
        WHERE c.n IS DISTINCT FROM e.cell_n OR abs(ln(c.n * c.n / c.q) - e.log_eff_j) > 1e-10
    """).fetchone()[0]
    if discrepancies:
        raise ValueError(f"Rebuilt full follow-on exposures differ in {discrepancies} cells.")
    query = """
        WITH family_source_removals AS (
            SELECT m.focal_work_id, w.publication_year, w.primary_topic_id AS topic_id,
                   w.source_id, count(*) AS removed
            FROM journal.members m JOIN timing.work_metadata w ON m.citing_work_id = w.work_id
            WHERE m.universe = 'full'
            GROUP BY ALL
        ), family_cell_removals AS (
            SELECT f.focal_work_id, f.publication_year, f.topic_id,
                   sum(f.removed) AS observed_members,
                   sum(f.removed) FILTER (WHERE c.papers IS NOT NULL) AS removed_papers,
                   sum(-2 * c.papers * f.removed + f.removed * f.removed)
                       FILTER (WHERE c.papers IS NOT NULL) AS delta_q
            FROM family_source_removals f LEFT JOIN counts c USING (publication_year, topic_id, source_id)
            GROUP BY ALL
        ), leaveout_cells AS (
            SELECT focal_work_id, observed_members,
                   ln(n * n / q) AS original_effj,
                   CASE WHEN n - coalesce(removed_papers, 0) >= 20
                        THEN ln((n - coalesce(removed_papers, 0)) ^ 2 / (q + coalesce(delta_q, 0)))
                   END AS leaveout_effj
            FROM family_cell_removals JOIN concentration USING (publication_year, topic_id)
        )
        SELECT focal_work_id, sum(observed_members) AS exposure_observed,
               sum(observed_members) FILTER (WHERE leaveout_effj IS NOT NULL) AS leaveout_observed,
               sum(original_effj * observed_members) / sum(observed_members) AS original_followon_log_eff_j,
               sum(leaveout_effj * observed_members)
                   / sum(observed_members) FILTER (WHERE leaveout_effj IS NOT NULL) AS leaveout_followon_log_eff_j
        FROM leaveout_cells GROUP BY focal_work_id
    """
    connection.execute(f"COPY ({query}) TO '{OUTPUT / 'follow_on_leaveout.parquet'}' (FORMAT PARQUET)")
