"""Rebuild topic-year counts by focal-journal status and unique directed pair."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from estimate_main_dyadic_covariance import estimate


parser = argparse.ArgumentParser()
parser.add_argument("universe", choices=("full", "scimago"))
parser.add_argument("--scores", type=Path)
parser.add_argument("--database", type=Path, default=Path(
    "/Volumes/Extreme SSD/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb"
))
args = parser.parse_args()
data = Path("revision/analysis/data")
output = Path("revision/analysis/claim_audit")
panel = "results/direct_outcome_gap/temporal_coordination_topic_year.parquet"
with TemporaryDirectory(prefix="hwl-main-pairs-") as temporary:
    with duckdb.connect(str(Path(temporary) / "counts.duckdb")) as con:
        con.execute("SET threads=5; SET memory_limit='6GB'; SET preserve_insertion_order=false")
        con.execute(f"SET temp_directory='{temporary}/spill'")
        path = str(args.database).replace("'", "''")
        con.execute(f"ATTACH '{path}' AS original (READ_ONLY)")
        u = args.universe
        con.execute(f"""
            CREATE TEMP TABLE panel_keys AS
            SELECT DISTINCT analytic_field, publication_year, topic_id
            FROM read_parquet('{panel}') WHERE universe = '{u}';

            CREATE TABLE families AS
            SELECT CAST(regexp_extract(focal_work_id, '([0-9]+)$', 1) AS UBIGINT) AS family,
                   analytic_field, publication_year, topic_id, source_id, focal_work_id
            FROM read_parquet('{data / 'families.parquet'}')
            SEMI JOIN panel_keys USING (analytic_field, publication_year, topic_id)
            WHERE universe = '{u}';

            CREATE TABLE members AS
            SELECT family, CAST(regexp_extract(citing_work_id, '([0-9]+)$', 1) AS UBIGINT) AS paper,
                   citing_date, CAST(regexp_extract(citing_source_id, '([0-9]+)$', 1) AS UBIGINT) AS journal,
                   regexp_extract(citing_source_id, '([0-9]+)$', 1) =
                       regexp_extract(f.source_id, '([0-9]+)$', 1) AS shares_focal_journal
            FROM read_parquet('{data / 'members.parquet'}') m JOIN families f USING (focal_work_id)
            WHERE universe = '{u}';

            CREATE TABLE links AS
            SELECT DISTINCT f.family,
                   CAST(regexp_extract(p.later_work_id, '([0-9]+)$', 1) AS UBIGINT) AS later,
                   CAST(regexp_extract(p.earlier_work_id, '([0-9]+)$', 1) AS UBIGINT) AS earlier
            FROM original.conversation_pair_horizon_six p JOIN families f USING (focal_work_id)
            WHERE p.horizon = 3 AND p.universe = '{u}';

            CREATE TABLE opportunities AS
            SELECT l.family, l.paper AS later, e.paper AS earlier,
                   (l.journal <> e.journal)::INTEGER AS is_cross_journal,
                   e.shares_focal_journal::INTEGER AS stratum,
                   l.shares_focal_journal::INTEGER AS later_shares_focal_journal,
                   (p.family IS NOT NULL)::INTEGER AS tie
            FROM members l JOIN members e ON l.family = e.family AND l.citing_date > e.citing_date
            LEFT JOIN links p ON p.family = l.family AND p.later = l.paper AND p.earlier = e.paper;
        """)
        print(u, "constructed opportunities", con.execute("SELECT count(*) FROM opportunities").fetchone(), flush=True)
        discrepancy = con.execute(f"""
            WITH rebuilt AS (
                SELECT analytic_field, publication_year, topic_id, is_cross_journal,
                       count(*) AS possible_pairs, sum(tie) AS tie_count
                FROM opportunities JOIN families USING (family) GROUP BY ALL
            ), archived AS (
                SELECT analytic_field, publication_year, topic_id, is_cross_journal, possible_pairs, tie_count
                FROM read_parquet('{panel}') WHERE universe = '{u}'
            )
            SELECT count(*) FROM archived a FULL JOIN rebuilt r
                USING (analytic_field, publication_year, topic_id, is_cross_journal)
            WHERE a.possible_pairs IS DISTINCT FROM r.possible_pairs OR a.tie_count IS DISTINCT FROM r.tie_count
        """).fetchone()[0]
        if discrepancy:
            raise ValueError(f"Main panel reconciliation failed in {discrepancy} rows.")
        con.execute(f"""
            COPY (
                SELECT analytic_field, publication_year, topic_id, is_cross_journal, stratum,
                       later_shares_focal_journal, count(*) AS possible_pairs, sum(tie) AS tie_count
                FROM opportunities JOIN families USING (family) GROUP BY ALL
            ) TO '{output / f'main_focal_strata_counts_{u}.parquet'}' (FORMAT PARQUET)
        """)
        con.execute(f"""
            COPY (
                WITH weighted AS (
                    SELECT family, is_cross_journal, tie,
                           count(*) OVER pair AS memberships,
                           row_number() OVER (PARTITION BY later, earlier ORDER BY family) AS assignment
                    FROM opportunities
                    WINDOW pair AS (PARTITION BY later, earlier)
                )
                SELECT analytic_field, publication_year, topic_id, is_cross_journal,
                       sum(1.0 / memberships) AS weighted_pairs, sum(tie * 1.0 / memberships) AS weighted_ties,
                       count(*) FILTER (WHERE assignment = 1) AS unique_pairs,
                       sum(tie) FILTER (WHERE assignment = 1) AS unique_ties,
                       count(*) AS original_pairs, sum(tie) AS original_ties
                FROM weighted JOIN families USING (family) GROUP BY ALL
            ) TO '{output / f'main_unique_dyad_counts_{u}.parquet'}' (FORMAT PARQUET)
        """)
        print(u, "validated and exported", flush=True)
        if args.scores:
            estimate(con, args.scores, u, output / f"main_dyadic_inference_{u}.csv")
