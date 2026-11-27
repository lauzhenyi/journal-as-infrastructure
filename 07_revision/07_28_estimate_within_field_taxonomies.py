#!/usr/bin/env python3
"""Compare within-field text and OpenAlex models on common focal families."""

import json
from pathlib import Path
import subprocess

import duckdb
import pandas as pd


ROOT = Path.cwd()
ANALYSIS = ROOT / 'revision/analysis'
OUT = ANALYSIS / 'within_field_taxonomy'
TEXT = OUT / 'data/text'
MAIN_PANEL = ROOT / 'results/direct_outcome_gap/temporal_coordination_topic_year.parquet'
ESTIMATOR = Path(__file__).with_name('07_05_estimate_taxonomy_comparisons.R')
CONTEXT = ('log_eff_j', 'log_cell_n', 'top1_journal_share', 'oa_share', 'mean_log_authors', 'mean_log_sjr')
TAXONOMIES = {'openalex': 'topic_id', 'text': 'text_topic_id'}
SCIMAGO_CONFIGURATION = 'k1302_seed17'


def initialize(con):
    con.execute(f"ATTACH '{ANALYSIS}/data/journal_analysis.duckdb' AS prepared (READ_ONLY)")
    con.execute("""
        CREATE TEMP TABLE focal AS
        SELECT universe, analytic_field, publication_year, topic_id, work_id,
               corresponding_author_id, corresponding_institution_id, member_count,
               within_possible_pairs, cross_possible_pairs, within_ties, cross_ties
        FROM prepared.families
        SEMI JOIN (
            SELECT universe, analytic_field, publication_year, topic_id FROM read_parquet(?)
        ) USING (universe, analytic_field, publication_year, topic_id)
    """, [str(MAIN_PANEL)])
    con.execute("""
        CREATE TEMP TABLE source_articles AS
        SELECT a.universe, a.analytic_field, a.publication_year, a.topic_id, a.work_id,
               a.source_id, a.oa_value, a.log_authors, ln(s.sjr) log_sjr
        FROM prepared.articles a
        LEFT JOIN prepared.sjr s ON a.source_id = s.source_id AND a.publication_year = s.year
        WHERE a.publication_year BETWEEN 2016 AND 2023
    """)


def build_context(con, assignment, universes):
    con.execute("""
        CREATE OR REPLACE TEMP TABLE articles AS
        SELECT a.*, a.analytic_field || '||' || t.text_cluster_id::VARCHAR AS text_topic_id
        FROM source_articles a JOIN read_parquet(?) t USING (work_id)
        WHERE a.universe IN (SELECT unnest(?))
    """, [str(assignment), list(universes)])
    for taxonomy, classification in TAXONOMIES.items():
        # Both taxonomies calculate exposure and controls on the same source articles.
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE {taxonomy}_context AS
            WITH journal_counts AS (
                SELECT universe, analytic_field, publication_year, {classification}, source_id,
                       count(*) n, sum(oa_value) oa_total, count(oa_value) oa_n,
                       sum(log_authors) authors_total, count(log_authors) authors_n,
                       sum(log_sjr) sjr_total, count(log_sjr) sjr_n
                FROM articles GROUP BY ALL
            )
            SELECT universe, analytic_field, publication_year, {classification},
                   ln(sum(n)::DOUBLE ^ 2 / sum(n::DOUBLE ^ 2)) log_eff_j,
                   ln(sum(n)) log_cell_n, max(n)::DOUBLE / sum(n) top1_journal_share,
                   sum(oa_total) / nullif(sum(oa_n), 0) oa_share,
                   sum(authors_total) / nullif(sum(authors_n), 0) mean_log_authors,
                   sum(sjr_total) / sum(sjr_n) mean_log_sjr
            FROM journal_counts GROUP BY ALL HAVING sum(n) >= 20 AND sum(sjr_n) > 0
        """)
    controls = ', '.join(f'o.{name} AS openalex_{name}, t.{name} AS text_{name}' for name in CONTEXT)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE candidate_families AS
        SELECT f.*, a.text_topic_id, {controls}
        FROM focal f JOIN articles a USING (universe, work_id)
        JOIN openalex_context o ON o.universe = f.universe AND o.analytic_field = f.analytic_field
            AND o.publication_year = f.publication_year AND o.topic_id = f.topic_id
        JOIN text_context t ON t.universe = f.universe AND t.analytic_field = f.analytic_field
            AND t.publication_year = f.publication_year AND t.text_topic_id = a.text_topic_id
    """)


def match_family_support(con):
    """Require support for both boundaries under both topic partitions."""
    con.execute('CREATE OR REPLACE TEMP TABLE topic_families AS SELECT * FROM candidate_families')
    for classification in TAXONOMIES.values():
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE {classification}_unsupported AS
            SELECT universe, analytic_field, publication_year, {classification}
            FROM topic_families GROUP BY ALL LIMIT 0
        """)
    # Removing unsupported groups can remove the only within-boundary opportunities in other groups.
    while True:
        for classification in TAXONOMIES.values():
            con.execute(f"""
                CREATE OR REPLACE TEMP TABLE {classification}_unsupported AS
                SELECT universe, analytic_field, publication_year, {classification}
                FROM topic_families GROUP BY ALL
                HAVING sum(within_possible_pairs) <= 0 OR sum(cross_possible_pairs) <= 0
            """)
        removed = con.execute("""
            DELETE FROM topic_families f WHERE EXISTS (
                SELECT 1 FROM topic_id_unsupported o WHERE o.universe = f.universe
                  AND o.analytic_field = f.analytic_field AND o.publication_year = f.publication_year
                  AND o.topic_id = f.topic_id
            ) OR EXISTS (
                SELECT 1 FROM text_topic_id_unsupported t WHERE t.universe = f.universe
                  AND t.analytic_field = f.analytic_field AND t.publication_year = f.publication_year
                  AND t.text_topic_id = f.text_topic_id
            )
        """).fetchone()[0]
        if removed == 0:
            break

    portfolio = 'universe, analytic_field, publication_year, corresponding_author_id, corresponding_institution_id'
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE author_families AS
        SELECT f.* FROM candidate_families f
        SEMI JOIN (
            SELECT {portfolio} FROM candidate_families
            WHERE corresponding_author_id IS NOT NULL AND corresponding_institution_id IS NOT NULL
            GROUP BY ALL HAVING count(DISTINCT topic_id) = 1 AND count(DISTINCT text_topic_id) = 1
                AND sum(within_possible_pairs) > 0 AND sum(cross_possible_pairs) > 0
        ) USING ({portfolio})
    """)


def write_panels(con, tag, universes):
    directory = TEXT / tag
    directory.mkdir(exist_ok=True)
    build_context(con, TEXT / f'{tag}.parquet', universes)
    match_family_support(con)
    diagnostics = []
    for design in ('topic', 'author'):
        matched_totals = None
        for taxonomy, classification in TAXONOMIES.items():
            auth = ', corresponding_author_id, corresponding_institution_id' if design == 'author' else ''
            controls = ', '.join(f'any_value({taxonomy}_{name}) AS {name}' for name in CONTEXT)
            con.execute(f"""
                CREATE OR REPLACE TEMP TABLE grouped AS
                SELECT universe, analytic_field, publication_year, {classification} AS topic_id{auth},
                       {controls}, count(*) AS focal_families, sum(member_count) AS total_followons,
                       sum(within_possible_pairs) AS within_possible_pairs, sum(cross_possible_pairs) AS cross_possible_pairs,
                       sum(within_ties) AS within_ties, sum(cross_ties) AS cross_ties
                FROM {design}_families
                GROUP BY universe, analytic_field, publication_year, {classification}{auth}
            """)
            diagnostic = con.execute("""
                SELECT universe, analytic_field, count(*) AS panel_groups,
                       sum(focal_families)::BIGINT AS focal_families,
                       sum(within_possible_pairs) AS within_opportunities, sum(cross_possible_pairs) AS cross_opportunities,
                       sum(within_ties)::BIGINT AS within_ties, sum(cross_ties)::BIGINT AS cross_ties,
                       count(*) FILTER (WHERE within_possible_pairs <= 0 OR cross_possible_pairs <= 0) AS invalid_groups
                FROM grouped GROUP BY ALL ORDER BY universe, analytic_field
            """).fetchdf()
            if len(diagnostic) != 6 * len(universes) or diagnostic.invalid_groups.any():
                raise RuntimeError(f'Invalid group support: {tag}, {design}, {taxonomy}')
            totals = diagnostic.drop(columns=['panel_groups', 'invalid_groups'])
            if matched_totals is not None and not totals.equals(matched_totals):
                raise RuntimeError(f'Focal families or outcome totals differ: {tag}, {design}')
            matched_totals = totals
            diagnostics.append(diagnostic.drop(columns='invalid_groups').assign(
                taxonomy_configuration=tag, design=design, taxonomy=taxonomy,
            ))
            destination = directory / f'{taxonomy}_{design}.parquet'
            temporary = destination.with_suffix('.partial.parquet')
            con.execute("""
                COPY (
                    WITH panel AS (SELECT row_number() OVER () panel_id, * FROM grouped)
                    SELECT * EXCLUDE (within_possible_pairs, cross_possible_pairs, within_ties, cross_ties),
                           0 AS is_cross_journal, 'within' AS pair_type,
                           within_possible_pairs AS possible_pairs, within_ties AS tie_count FROM panel
                    UNION ALL
                    SELECT * EXCLUDE (within_possible_pairs, cross_possible_pairs, within_ties, cross_ties),
                           1 AS is_cross_journal, 'cross' AS pair_type,
                           cross_possible_pairs AS possible_pairs, cross_ties AS tie_count FROM panel
                ) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)
            """, [str(temporary)])
            temporary.replace(destination)
    print(f'Built and matched {tag}', flush=True)
    return pd.concat(diagnostics, ignore_index=True)


def main():
    config = json.loads((OUT / 'configuration.json').read_text())
    tags = [f'k{k}_seed{seed}' for k in config['selected_k'] for seed in config['seeds']]
    logs = OUT / 'logs'
    logs.mkdir(exist_ok=True)
    results, intervals, diagnostics = [], [], []
    with duckdb.connect(config={'threads': 4, 'memory_limit': '8GB', 'preserve_insertion_order': False}) as con:
        initialize(con)
        for tag in tags:
            # The separate journal-source comparison uses only the primary clustering.
            universes = ('full', 'scimago') if tag == SCIMAGO_CONFIGURATION else ('full',)
            diagnostics.append(write_panels(con, tag, universes))
            with (logs / f'{tag}.log').open('w') as log:
                subprocess.run(['Rscript', str(ESTIMATOR), tag, str(OUT)], cwd=ROOT,
                               stdout=log, stderr=subprocess.STDOUT, check=True)
            result = pd.read_csv(OUT / 'taxonomy_parts' / f'{tag}.csv')
            interval = pd.read_csv(OUT / 'taxonomy_parts' / f'{tag}_wild.csv')
            if (len(result) != 28 * len(universes) or set(result['universe']) != set(universes)
                    or not result['converged'].all() or result['coefficient'].isna().any()
                    or len(interval) != 7 or not interval['universe'].eq('full').all()):
                raise RuntimeError(f'Incomplete model results for {tag}')
            results.append(result)
            intervals.append(interval)
            print(f'Estimated {tag}: {len(result)} models', flush=True)
    pd.concat(diagnostics, ignore_index=True).to_csv(OUT / 'matched_sample_by_field.csv', index=False)
    pd.concat(results, ignore_index=True).to_csv(OUT / 'matched_taxonomy_results.csv', index=False)
    pd.concat(intervals, ignore_index=True).to_csv(OUT / 'text_taxonomy_wild_score_intervals.csv', index=False)


if __name__ == '__main__':
    main()
