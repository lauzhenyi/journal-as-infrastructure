#!/usr/bin/env python3
"""Rebuild the main CJR outcomes under the available PubMed type restrictions."""

import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import duckdb


ROOT = Path.cwd()
ORIGINAL = os.environ.get(
    "JOURNAL_STRUCTURE_DATABASE",
    "/Volumes/Extreme SSD/RA/computational_sociology/"
    "journal_structure_2026aug_six/journal_structure_six.duckdb",
)
CONTEXT = "results/direct_outcome_gap/temporal_coordination_topic_year.parquet"


def build_panels(db, destination):
    db.execute(f"""
        CREATE TEMP TABLE context AS
        SELECT * EXCLUDE (panel_id, focal_families, is_cross_journal, pair_type,
                          tie_count, possible_pairs, universe)
        FROM read_parquet('{CONTEXT}') WHERE universe = 'full' AND is_cross_journal = 0;

        CREATE TEMP TABLE families AS
        SELECT focal_work_id, analytic_field, publication_year, topic_id,
               within_possible_pairs, cross_possible_pairs, within_ties, cross_ties
        FROM read_parquet('revision/analysis/data/families.parquet')
        WHERE universe = 'full';

        CREATE TEMP TABLE typed_works AS
        SELECT DISTINCT w.work_id, t.excluded_nonresearch
        FROM read_parquet('revision/analysis/data/work_metadata.parquet') w
        JOIN read_parquet('revision/analysis/data/pubmed_publication_types.parquet') t
          ON regexp_extract(w.pmid, '[0-9]+$') = t.pmid
        WHERE t.publication_types <> '';
    """)
    if db.execute("SELECT count(*) <> count(DISTINCT work_id) FROM typed_works").fetchone()[0]:
        raise ValueError("Conflicting PubMed exclusion flags for an OpenAlex work.")

    db.execute("""
        CREATE TEMP TABLE typed_members AS
        SELECT m.focal_work_id, m.citing_work_id, m.citing_date, m.citing_source_id,
               t.excluded_nonresearch
        FROM read_parquet('revision/analysis/data/members.parquet') m
        JOIN typed_works t ON t.work_id = m.citing_work_id
        SEMI JOIN families f ON m.focal_work_id = f.focal_work_id
                            AND f.analytic_field = 'medicine'
        WHERE m.universe = 'full';

        CREATE TEMP TABLE typed_pairs AS
        SELECT l.focal_work_id, l.citing_work_id AS later_work_id,
               e.citing_work_id AS earlier_work_id,
               l.citing_source_id = e.citing_source_id AS within_journal,
               NOT (l.excluded_nonresearch OR e.excluded_nonresearch) AS include_both
        FROM typed_members l JOIN typed_members e
          ON l.focal_work_id = e.focal_work_id AND l.citing_date > e.citing_date;

        CREATE TEMP TABLE observed_counts AS
        WITH edges AS (
            SELECT DISTINCT focal_work_id, later_work_id, earlier_work_id
            FROM original.conversation_pair_horizon_six
            SEMI JOIN typed_pairs USING (focal_work_id, later_work_id, earlier_work_id)
            WHERE universe = 'full' AND horizon = 3
        )
        SELECT p.focal_work_id, s.specification,
               count(*) FILTER (WHERE p.within_journal) AS within_possible_pairs,
               count(*) FILTER (WHERE NOT p.within_journal) AS cross_possible_pairs,
               count(e.later_work_id) FILTER (WHERE p.within_journal) AS within_ties,
               count(e.later_work_id) FILTER (WHERE NOT p.within_journal) AS cross_ties
        FROM typed_pairs p
        LEFT JOIN edges e USING (focal_work_id, later_work_id, earlier_work_id)
        CROSS JOIN (VALUES (1), (2)) s(specification)
        WHERE s.specification = 1 OR p.include_both
        GROUP BY p.focal_work_id, s.specification;

        CREATE TEMP VIEW family_counts AS
        SELECT f.*, s.specification
        FROM families f CROSS JOIN (VALUES (0), (1), (2)) s(specification)
        WHERE s.specification = 0 OR f.analytic_field <> 'medicine'
        UNION ALL BY NAME
        SELECT f.focal_work_id, f.analytic_field, f.publication_year, f.topic_id,
               x.* EXCLUDE (focal_work_id)
        FROM observed_counts x JOIN families f USING (focal_work_id);

        CREATE TEMP TABLE subfield_year AS
        SELECT specification, analytic_field, publication_year, topic_id,
               sum(within_possible_pairs) AS within_possible_pairs,
               sum(cross_possible_pairs) AS cross_possible_pairs,
               sum(within_ties) AS within_ties, sum(cross_ties) AS cross_ties
        FROM family_counts SEMI JOIN context USING (analytic_field, publication_year, topic_id)
        GROUP BY ALL
        HAVING sum(within_possible_pairs) > 0 AND sum(cross_possible_pairs) > 0;

        CREATE TEMP TABLE author_families AS
        SELECT f.focal_work_id, c.author_id, c.institution_id, c.analytic_field,
               c.cohort_year AS publication_year, c.topic_id
        FROM original.researcher_attention_cohort_six c JOIN families f USING (focal_work_id)
        WHERE c.universe = 'full' AND c.cell_n >= 20;

        CREATE TEMP TABLE author_institution AS
        WITH portfolios AS (
            SELECT author_id, institution_id, analytic_field, publication_year,
                   any_value(topic_id) AS topic_id
            FROM author_families GROUP BY author_id, institution_id, analytic_field, publication_year
            HAVING count(DISTINCT topic_id) = 1
        )
        SELECT c.specification, a.author_id, a.institution_id, a.analytic_field,
               a.publication_year, a.topic_id,
               sum(c.within_possible_pairs) AS within_possible_pairs,
               sum(c.cross_possible_pairs) AS cross_possible_pairs,
               sum(c.within_ties) AS within_ties, sum(c.cross_ties) AS cross_ties
        FROM family_counts c JOIN author_families a USING (focal_work_id)
        SEMI JOIN portfolios p ON p.author_id = a.author_id AND p.institution_id = a.institution_id
          AND p.analytic_field = a.analytic_field AND p.publication_year = a.publication_year
          AND p.topic_id = a.topic_id
        SEMI JOIN context x ON x.analytic_field = a.analytic_field
          AND x.publication_year = a.publication_year AND x.topic_id = a.topic_id
        GROUP BY ALL
        HAVING sum(c.within_possible_pairs) > 0 AND sum(c.cross_possible_pairs) > 0;
    """)
    counts = db.execute(f"""
        WITH rebuilt AS (
            SELECT analytic_field, publication_year, topic_id, is_cross_journal, tie_count, possible_pairs
            FROM subfield_year
            CROSS JOIN LATERAL (VALUES (0, within_ties, within_possible_pairs),
                                      (1, cross_ties, cross_possible_pairs))
                b(is_cross_journal, tie_count, possible_pairs)
            WHERE specification = 0
        ), archived AS (
            SELECT analytic_field, publication_year, topic_id, is_cross_journal, tie_count, possible_pairs
            FROM read_parquet('{CONTEXT}') WHERE universe = 'full'
        )
        SELECT count(*) FROM (
            (SELECT * FROM rebuilt EXCEPT ALL SELECT * FROM archived)
            UNION ALL (SELECT * FROM archived EXCEPT ALL SELECT * FROM rebuilt)
        )
    """).fetchone()[0]
    if counts:
        raise ValueError(f"Rebuilt main subfield-year baseline differs in {counts} rows.")

    for design in ("subfield_year", "author_institution"):
        db.execute(f"""
            COPY (SELECT * FROM {design}
                  JOIN context USING (analytic_field, publication_year, topic_id))
            TO '{destination / (design + '.parquet')}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """)
        print(f"Rebuilt {design} citation counts and opportunities.", flush=True)


def main():
    os.chdir(ROOT)
    with TemporaryDirectory(prefix="pubmed-main-") as scratch, duckdb.connect() as db:
        destination = Path(scratch)
        db.execute("SET threads = 5; SET memory_limit = '6GB'")
        db.execute(f"SET temp_directory = '{destination / 'spill'}'")
        original = ORIGINAL.replace("'", "''")
        db.execute(f"ATTACH '{original}' AS original (READ_ONLY)")
        build_panels(db, destination)
        db.close()
        subprocess.run(
            ["Rscript", str(Path(__file__).with_name("estimate_pooled_pubmed_publication_types.R")), scratch],
            check=True,
        )


if __name__ == "__main__":
    main()
