#!/usr/bin/env python3
"""Build text clusterings at the OpenAlex topic count and twice that count in each field."""

import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from sklearn.cluster import MiniBatchKMeans
from threadpoolctl import threadpool_limits


ROOT = Path.cwd()
ANALYSIS = ROOT / 'revision/analysis'
DATA = ANALYSIS / 'data'
TEXT = DATA / 'text'
OUT = ANALYSIS / 'within_field_taxonomy'
MAIN_PANEL = ROOT / 'results/direct_outcome_gap/temporal_coordination_topic_year.parquet'
SEEDS = (17, 29, 43)
TRAINING_SEED = 20261108
FIRST_YEAR, LAST_YEAR = 2016, 2023
YEAR_COUNT = LAST_YEAR - FIRST_YEAR + 1
MULTIPLIERS = (1, 2)


def focal_opportunities(work_ids):
    """Align Full OpenAlex focal-family opportunities with projection rows."""
    within = np.zeros(len(work_ids), dtype=np.float64)
    cross = np.zeros_like(within)
    with duckdb.connect(config={'threads': 4, 'memory_limit': '6GB'}) as con:
        con.register('text_rows', pa.table({
            'work_id': work_ids, 'text_row': np.arange(len(work_ids), dtype=np.int32),
        }))
        con.execute(f"ATTACH '{DATA}/journal_analysis.duckdb' AS prepared (READ_ONLY)")
        batches = con.execute("""
            WITH main_keys AS (
                SELECT DISTINCT universe, analytic_field, publication_year, topic_id
                FROM read_parquet(?) WHERE universe = 'full'
            )
            SELECT text_row, within_possible_pairs, cross_possible_pairs
            FROM prepared.families
            JOIN main_keys USING (universe, analytic_field, publication_year, topic_id)
            JOIN text_rows USING (work_id)
        """, [str(MAIN_PANEL)]).to_arrow_reader(batch_size=200_000)
        for batch in batches:
            rows = batch.column('text_row').to_numpy()
            within[rows] = batch.column('within_possible_pairs').to_numpy()
            cross[rows] = batch.column('cross_possible_pairs').to_numpy()
    return within, cross


def cell_statistics(labels, years, within, cross, classification_count):
    eligible_years = (years >= FIRST_YEAR) & (years <= LAST_YEAR)
    cells = labels[eligible_years] * YEAR_COUNT + years[eligible_years] - FIRST_YEAR
    n_cells = classification_count * YEAR_COUNT
    articles = np.bincount(cells, minlength=n_cells)
    within_pairs = np.bincount(cells, weights=within[eligible_years], minlength=n_cells)
    cross_pairs = np.bincount(cells, weights=cross[eligible_years], minlength=n_cells)
    eligible = (articles >= 20) & (within_pairs > 0) & (cross_pairs > 0)
    sizes = articles[eligible]
    return {
        'eligible_cells': int(eligible.sum()),
        'eligible_classifications': int(eligible.reshape(-1, YEAR_COUNT).any(axis=1).sum()),
        'cell_articles_p25': float(np.quantile(sizes, 0.25)),
        'cell_articles_median': float(np.median(sizes)),
        'cell_articles_p75': float(np.quantile(sizes, 0.75)),
        'articles_in_eligible_cells': int(sizes.sum()),
    }


def fit_clusters(vectors, training, k, seed):
    model = MiniBatchKMeans(
        n_clusters=k, random_state=seed, batch_size=8192, n_init=3,
        max_iter=100, reassignment_ratio=0.001,
    ).fit(training)
    labels = np.empty(len(vectors), dtype=np.int32)
    for start in range(0, len(vectors), 100_000):
        block = slice(start, start + 100_000)
        labels[block] = model.predict(vectors[block])
    return labels


def main():
    assignments_dir = OUT / 'data/text'
    assignments_dir.mkdir(parents=True, exist_ok=True)
    metadata = pq.read_table(TEXT / 'text_records.parquet', columns=[
        'work_id', 'analytic_field', 'publication_year', 'topic_id',
    ])
    projection = np.load(TEXT / 'text_projection.npy', mmap_mode='r')
    if projection.shape != (len(metadata), 64):
        raise ValueError(f'Unexpected text projection shape: {projection.shape}')
    work_ids = metadata['work_id']
    fields = metadata['analytic_field'].to_numpy()
    years = metadata['publication_year'].to_numpy()
    with duckdb.connect() as con:
        field_k = dict(con.execute("""
            SELECT analytic_field, count(DISTINCT topic_id)
            FROM read_parquet(?) WHERE universe = 'full' GROUP BY analytic_field
        """, [str(MAIN_PANEL)]).fetchall())
    within, cross = focal_opportunities(work_ids)
    training_rows = np.random.default_rng(TRAINING_SEED).choice(
        len(metadata), min(240_000, len(metadata)), replace=False,
    )
    output_labels = {
        (multiplier, seed): np.full(len(metadata), -1, dtype=np.int32)
        for multiplier in MULTIPLIERS for seed in SEEDS
    }
    results, training_counts = [], {}

    with threadpool_limits(limits=4):
        for field in sorted(set(fields)):
            rows = np.flatnonzero(fields == field)
            training = projection[training_rows[fields[training_rows] == field]]
            training_counts[field] = len(training)
            vectors = projection[rows]
            support = (years[rows], within[rows], cross[rows])
            topic_labels, topics = pd.factorize(metadata['topic_id'].take(pa.array(rows)).to_pandas())
            if (topic_labels < 0).any():
                raise ValueError(f'Missing OpenAlex topic in {field}')
            benchmark = cell_statistics(topic_labels, *support, len(topics))
            results.append({'analytic_field': field, 'taxonomy': 'openalex', **benchmark})
            for multiplier in MULTIPLIERS:
                k = multiplier * field_k[field]
                for seed in SEEDS:
                    labels = fit_clusters(vectors, training, k, seed)
                    output_labels[multiplier, seed][rows] = labels
                    stats = cell_statistics(labels, *support, k)
                    results.append({
                        'analytic_field': field, 'taxonomy': 'text', 'k_multiplier': multiplier,
                        'k': k, 'seed': seed, **stats,
                    })
                    print(f"{field} k={k} seed={seed}: {stats['eligible_cells']:,} cells", flush=True)

    for (multiplier, seed), labels in output_labels.items():
        if (labels < 0).any():
            raise ValueError(f'Missing text cluster for {multiplier}x, seed {seed}')
        output = assignments_dir / f'k{multiplier * sum(field_k.values())}_seed{seed}.parquet'
        temporary = output.with_suffix('.partial.parquet')
        pq.write_table(pa.table({'work_id': work_ids, 'text_cluster_id': labels}), temporary, compression='zstd')
        temporary.replace(output)

    summary = pd.DataFrame(results).astype({'k_multiplier': 'Int64', 'k': 'Int64', 'seed': 'Int64'})
    summary.to_csv(OUT / 'granularity_by_field.csv', index=False)
    configuration = {
        'seeds': list(SEEDS), 'openalex_topics_by_field': dict(sorted(field_k.items())),
        'selected_k': [multiplier * sum(field_k.values()) for multiplier in MULTIPLIERS],
        'cluster_multipliers': list(MULTIPLIERS),
        'training_seed': TRAINING_SEED, 'training_articles_by_field': training_counts,
        'selection': 'Set each field\'s k to its distinct primary topic count in the Full OpenAlex main panel, then double each field\'s k.',
        'eligibility': 'Full OpenAlex, 2016–2023, at least 20 text-covered source articles, and positive focal-family citation opportunities for both boundaries.',
        'text_features': 'Reuse the shared 64-dimensional title-and-abstract projection. Fit MiniBatchKMeans separately within each OpenAlex broad field.',
    }
    (OUT / 'configuration.json').write_text(json.dumps(configuration, indent=2) + '\n')
    print(summary.groupby(['taxonomy', 'k_multiplier', 'seed'], dropna=False)['eligible_cells'].sum().to_string(), flush=True)


if __name__ == '__main__':
    main()
