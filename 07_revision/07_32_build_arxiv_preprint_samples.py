#!/usr/bin/env python3
"""Join arXiv postings to Physics citation opportunities in the revision."""

import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb


ROOT = Path.cwd()
ANALYSIS = ROOT / 'revision/analysis'
DATA = ANALYSIS / 'data'
RESULTS = ROOT / 'results/direct_outcome_gap'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--doi-matches', type=Path,
                        default=DATA / 'arxiv/doi_matches_physics_hep-th_all.parquet')
    parser.add_argument('--database', type=Path, default=os.environ.get(
        'JOURNAL_STRUCTURE_DATABASE',
        '/Volumes/Extreme SSD/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb',
    ))
    args = parser.parse_args()

    with TemporaryDirectory(prefix='journal-arxiv-') as temporary, duckdb.connect(
        config={'threads': 4, 'memory_limit': '6GB', 'temp_directory': temporary}
    ) as con:
        con.execute("SET TimeZone = 'UTC'")
        database = str(args.database).replace("'", "''")
        con.execute(f"ATTACH '{database}' AS original (READ_ONLY)")
        con.read_parquet(str(args.doi_matches)).create_view('doi_matches')
        con.read_parquet(str(RESULTS / 'temporal_coordination_topic_year.parquet')).create_view('main_panel')
        con.read_parquet(str(DATA / 'families.parquet')).create_view('family_input')
        con.read_parquet(str(DATA / 'members.parquet')).create_view('member_input')
        con.read_parquet(str(RESULTS / 'pair_level_boundary_pairs.parquet')).create_view('pair_input')
        con.execute('''
            CREATE TEMP TABLE dated_links AS
            WITH unique_links AS (
                SELECT work_id, min(arxiv_id) AS arxiv_id,
                       min(try_cast(v1_date AS TIMESTAMPTZ))::DATE AS v1_date
                FROM doi_matches
                WHERE formal_publication_candidate AND source_type = 'journal'
                GROUP BY work_id
                HAVING count(*) = 1 AND max(openalex_candidate_count) = 1
            )
            SELECT work_id, arxiv_id, v1_date,
                   try_strptime(
                       CASE WHEN regexp_matches(arxiv_id, '^[0-9]{4}\\.') THEN substr(arxiv_id, 1, 4)
                            ELSE substr(split_part(arxiv_id, '/', 2), 1, 4) END,
                       '%y%m'
                   )::DATE AS announcement_month
            FROM unique_links;

            CREATE TEMP TABLE postings AS
            SELECT * FROM dated_links
            WHERE v1_date IS NOT NULL AND announcement_month >= date_trunc('month', v1_date);

            CREATE MACRO timing(month, cutoff) AS CASE
                WHEN month IS NULL THEN 'No linked hep-th posting'
                WHEN month < date_trunc('month', cutoff) THEN 'Earlier month'
                WHEN month > date_trunc('month', cutoff) THEN 'Later month'
                ELSE 'Same month'
            END;

            CREATE TEMP TABLE families AS
            SELECT f.focal_work_id, f.publication_year, f.topic_id
            FROM family_input f SEMI JOIN (
                SELECT DISTINCT publication_year, topic_id FROM main_panel
                WHERE universe = 'full' AND analytic_field = 'physics'
            ) p USING (publication_year, topic_id)
            WHERE f.universe = 'full' AND f.analytic_field = 'physics';

            CREATE TEMP TABLE members AS
            SELECT m.focal_work_id, m.citing_work_id, m.citing_date, m.citing_source_id
            FROM member_input m SEMI JOIN families USING (focal_work_id)
            WHERE m.universe = 'full';

            CREATE TEMP TABLE citations AS
            SELECT DISTINCT p.focal_work_id, p.later_work_id, p.earlier_work_id
            FROM original.conversation_pair_horizon_six p SEMI JOIN families USING (focal_work_id)
            WHERE p.universe = 'full' AND p.horizon = 3;

            CREATE TEMP TABLE main_pairs AS
            SELECT l.focal_work_id, l.citing_work_id AS later_work_id, e.citing_work_id AS earlier_work_id,
                   year(e.citing_date) AS earlier_year,
                   (l.citing_source_id = e.citing_source_id)::INTEGER AS same_journal,
                   (q.focal_work_id IS NOT NULL)::INTEGER AS tie_count,
                   timing(a.announcement_month, l.citing_date) AS timing
            FROM members l JOIN members e ON l.focal_work_id = e.focal_work_id AND l.citing_date > e.citing_date
            LEFT JOIN citations q ON q.focal_work_id = l.focal_work_id
                AND q.later_work_id = l.citing_work_id AND q.earlier_work_id = e.citing_work_id
            LEFT JOIN postings a ON a.work_id = e.citing_work_id;

            CREATE TEMP TABLE direct_pairs AS
            SELECT p.*, timing(e.announcement_month, p.later_date) AS journal_timing,
                   CASE WHEN e.announcement_month < l.announcement_month THEN 'Earlier month'
                        WHEN e.announcement_month > l.announcement_month THEN 'Later month'
                        WHEN e.announcement_month = l.announcement_month THEN 'Same month' END AS preprint_timing,
                   l.announcement_month < date_trunc('month', p.later_date) AS later_preprint_before_journal,
                   CASE WHEN l.announcement_month < date_trunc('month', p.later_date)
                        THEN timing(e.announcement_month, l.announcement_month)
                        ELSE timing(e.announcement_month, p.later_date) END AS earliest_observed_timing
            FROM pair_input p LEFT JOIN postings e ON e.work_id = p.earlier_work_id
            LEFT JOIN postings l ON l.work_id = p.later_work_id
            WHERE p.analytic_field = 'physics';
        ''')
        invalid = con.execute('''
            SELECT count(*) FROM dated_links
            WHERE announcement_month IS NULL OR v1_date IS NULL
                OR announcement_month < date_trunc('month', v1_date)
        ''').fetchone()[0]
        if invalid:
            print(f'Excluded {invalid} matches with incompatible version and announcement dates.')
        missing = con.execute('''
            WITH rebuild AS (
                SELECT 1 - same_journal AS is_cross_journal, count(*) AS pairs, sum(tie_count) AS cites
                FROM main_pairs GROUP BY ALL
            ), published AS (
                SELECT is_cross_journal, sum(possible_pairs) AS pairs, sum(tie_count) AS cites
                FROM main_panel WHERE universe = 'full' AND analytic_field = 'physics' GROUP BY ALL
            )
            SELECT count(*) FROM rebuild FULL JOIN published USING (is_cross_journal)
            WHERE rebuild.pairs IS DISTINCT FROM published.pairs OR rebuild.cites IS DISTINCT FROM published.cites
        ''').fetchone()[0]
        if missing:
            raise ValueError('Rebuilt Physics counts differ from the main topic-year panel.')
        con.sql('''
            WITH strata AS (
                SELECT 'Main Physics panel' AS sample, 'All pairs' AS comparison, * FROM main_pairs
                UNION ALL SELECT 'Main Physics panel', timing, * FROM main_pairs
                UNION ALL SELECT 'Main Physics panel, earlier endpoint 2016–2019', 'All pairs', *
                    FROM main_pairs WHERE earlier_year BETWEEN 2016 AND 2019
                UNION ALL SELECT 'Main Physics panel, earlier endpoint 2016–2019', timing, *
                    FROM main_pairs WHERE earlier_year BETWEEN 2016 AND 2019
                UNION ALL SELECT 'Direct pair sample', journal_timing, focal_work_id, later_work_id,
                    earlier_work_id, year(earlier_date), same_journal, tie_count, journal_timing
                    FROM direct_pairs WHERE universe = 'full'
                UNION ALL SELECT 'Both preprints linked', preprint_timing, focal_work_id, later_work_id,
                    earlier_work_id, year(earlier_date), same_journal, tie_count, preprint_timing
                    FROM direct_pairs WHERE universe = 'full' AND later_preprint_before_journal
                        AND preprint_timing IS NOT NULL
            )
            SELECT sample, comparison, same_journal, count(*) AS opportunities, sum(tie_count) AS citations,
                   avg(tie_count) AS rate, count(DISTINCT earlier_work_id) AS earlier_works,
                   count(DISTINCT (later_work_id, earlier_work_id)) AS unique_pairs
            FROM strata GROUP BY ALL ORDER BY sample, comparison, same_journal
        ''').write_csv(str(ANALYSIS / 'arxiv_preprint_rates.csv'), header=True)
        con.table('direct_pairs').write_parquet(str(DATA / 'arxiv/preprint_direct_pairs.parquet'), compression='zstd')
        print(con.execute('SELECT count(*) FROM postings').fetchone()[0], 'unambiguous journal links')


if __name__ == '__main__':
    main()
