#!/usr/bin/env python3
"""Run and collect the within-field taxonomy model comparisons."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

import pandas as pd


ROOT = Path.cwd()
SOURCE = Path(__file__).resolve().parent
OUT = ROOT / 'revision/analysis/within_field_taxonomy'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['connection', 'uptake'])
    args = parser.parse_args()
    if args.mode == 'connection':
        subprocess.run([sys.executable, str(SOURCE / '07_28_estimate_within_field_taxonomies.py')],
                       cwd=ROOT, check=True)
        return

    configuration = json.loads((OUT / 'configuration.json').read_text())
    tags = [f'k{k}_seed{seed}' for k in configuration['selected_k']
            for seed in configuration['seeds']]
    logs = OUT / 'logs'
    logs.mkdir(exist_ok=True)
    (OUT / 'later_parts').mkdir(exist_ok=True)

    def estimate(tag):
        with (logs / f'uptake_{tag}.log').open('w') as log:
            subprocess.run(['Rscript', str(SOURCE / '07_19_estimate_later_uptake_taxonomies.R'), tag],
                           cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)
        result = pd.read_csv(OUT / 'later_parts' / f'{tag}.csv')
        expected = 4 if tag == tags[0] else 2
        if len(result) != expected or not result.converged.all():
            raise RuntimeError(f'Incomplete uptake results for {tag}')
        return result

    with ThreadPoolExecutor(max_workers=3) as pool:
        frames = list(pool.map(estimate, tags))
    benchmark = frames[0].query("taxonomy == 'openalex'")
    for tag, frame in zip(tags[1:], frames[1:]):
        counts = frame.set_index('universe').raw_families
        if not counts.equals(benchmark.set_index('universe').raw_families):
            raise RuntimeError(f'Uptake family counts differ for {tag}')
    frames.extend(benchmark.assign(configuration=tag) for tag in tags[1:])
    path = OUT / 'later_uptake_matched_taxonomy_results.csv'
    temporary = path.with_suffix('.partial.csv')
    pd.concat(frames, ignore_index=True).to_csv(temporary, index=False)
    temporary.replace(path)


if __name__ == '__main__':
    main()
