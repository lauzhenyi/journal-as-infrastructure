#!/usr/bin/env python3
"""Link parsed arXiv metadata to the local OpenAlex extract by non-arXiv DOI."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Optional

import duckdb
import pandas as pd
import pyarrow.parquet as pq


DOI_PATTERN = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.IGNORECASE)
ARXIV_DOI_PREFIX = "10.48550/arxiv."


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set-spec", default="physics:hep-th")
    parser.add_argument(
        "--data-root",
        type=Path,
        default=Path("/Volumes/Extreme SSD/arxiv_attempt_stage_20260920"),
    )
    parser.add_argument(
        "--openalex-root",
        type=Path,
        default=Path("/Volumes/Extreme SSD/openalex_20260203"),
    )
    parser.add_argument("--cohort-start", type=int)
    parser.add_argument("--cohort-end", type=int)
    parser.add_argument("--output-dir", type=Path)
    return parser.parse_args()


def local_name(set_spec: str) -> str:
    return set_spec.replace(":", "_").replace("/", "_")


def normalize_doi(value: object) -> Optional[str]:
    if value is None or pd.isna(value):
        return None
    match = DOI_PATTERN.search(str(value))
    if not match:
        return None
    doi = match.group(0).lower().rstrip(".,;")
    if doi.startswith(ARXIV_DOI_PREFIX):
        return None
    return doi


def main() -> int:
    args = parse_args()
    slug = local_name(args.set_spec)
    processed_glob = str(args.data_root / "processed" / slug / "batch_*.parquet")
    if not list((args.data_root / "processed" / slug).glob("batch_*.parquet")):
        raise SystemExit(f"No parsed arXiv metadata found for {args.set_spec}")

    output_dir = args.output_dir or Path.cwd() / "revision/analysis/data/arxiv"
    output_dir.mkdir(parents=True, exist_ok=True)
    start = args.cohort_start
    end = args.cohort_end
    if start is not None and end is not None and start > end:
        raise SystemExit("--cohort-start must be no later than --cohort-end")
    suffix = "all" if start is None and end is None else f"{start or 'open'}_{end or 'open'}"
    matches_path = output_dir / f"doi_matches_{slug}_{suffix}.parquet"
    summary_path = matches_path.with_suffix(".json")

    connection = duckdb.connect()
    arxiv = connection.execute(
        """
        SELECT arxiv_id, v1_date, title_latest, authors_raw, doi_raw, journal_ref_raw
        FROM read_parquet(?)
        WHERE NOT deleted AND v1_date IS NOT NULL
          AND (? IS NULL OR try_cast(substr(v1_date, 1, 4) AS INTEGER) >= ?)
          AND (? IS NULL OR try_cast(substr(v1_date, 1, 4) AS INTEGER) <= ?)
        """,
        [processed_glob, start, start, end, end],
    ).fetch_df()
    arxiv["doi_normalized"] = arxiv["doi_raw"].map(normalize_doi)
    candidates = arxiv[arxiv["doi_normalized"].notna()].copy()
    connection.register("arxiv_doi_candidates", candidates)

    openalex_glob = str(args.openalex_root / "analytic_work" / "**" / "*.parquet")
    connection.read_parquet(openalex_glob, hive_partitioning=True).create_view("openalex_work")
    matches = connection.execute(
        """
        WITH linked AS (
            SELECT
                a.arxiv_id,
                a.v1_date,
                a.title_latest AS arxiv_title,
                a.authors_raw,
                a.doi_raw AS arxiv_doi_raw,
                a.journal_ref_raw,
                a.doi_normalized,
                w.work_id,
                w.openalex_id,
                w.doi AS openalex_doi,
                w.title AS openalex_title,
                w.publication_date,
                w.publication_year,
                w.work_type,
                w.source_id,
                w.source_name,
                w.source_type,
                w.publication_version,
                w.primary_location_is_published,
                date_diff(
                    'day',
                    try_cast(substr(a.v1_date, 1, 10) AS DATE),
                    w.publication_date
                ) AS publication_lag_days,
                row_number() OVER (
                    PARTITION BY a.arxiv_id
                    ORDER BY
                        w.primary_location_is_published DESC NULLS LAST,
                        w.publication_date ASC NULLS LAST,
                        w.work_id
                ) AS match_rank,
                count(*) OVER (PARTITION BY a.arxiv_id) AS openalex_candidate_count
            FROM arxiv_doi_candidates AS a
            INNER JOIN openalex_work AS w
                ON a.doi_normalized = lower(regexp_replace(w.doi, '^https?://(dx\\.)?doi\\.org/', ''))
            WHERE w.source_type = 'journal'
              AND (w.primary_location_is_published
                   OR lower(coalesce(w.publication_version, '')) = 'publishedversion')
        )
        SELECT *,
            CASE
                WHEN primary_location_is_published
                     OR lower(coalesce(publication_version, '')) = 'publishedversion'
                THEN true ELSE false
            END AS formal_publication_candidate,
            'doi' AS match_method
        FROM linked
        WHERE match_rank = 1
        """
    ).to_arrow_table()
    temporary_matches = matches_path.with_suffix(matches_path.suffix + ".part")
    pq.write_table(matches, temporary_matches, compression="zstd", compression_level=7)
    os.replace(temporary_matches, matches_path)

    match_frame = matches.to_pandas()
    matched_records = len(match_frame)
    formal_publication_candidates = int(match_frame["formal_publication_candidate"].sum())
    ambiguous_doi_matches = int((match_frame["openalex_candidate_count"] > 1).sum())
    publication_date_missing = int(match_frame["publication_date"].isna().sum())
    publication_on_or_before_v1 = int((match_frame["publication_lag_days"] <= 0).sum())
    positive_lags = match_frame.loc[
        match_frame["publication_lag_days"] > 0, "publication_lag_days"
    ]
    payload = {
        "set_spec": args.set_spec,
        "cohort_start": args.cohort_start,
        "cohort_end": args.cohort_end,
        "cohort_records": int(len(arxiv)),
        "records_with_non_arxiv_doi": int(len(candidates)),
        "doi_matched_records": matched_records,
        "formal_publication_candidates": formal_publication_candidates,
        "ambiguous_doi_matches": ambiguous_doi_matches,
        "publication_date_missing": publication_date_missing,
        "publication_on_or_before_v1": publication_on_or_before_v1,
        "median_positive_publication_lag_days": (
            float(positive_lags.median()) if len(positive_lags) else None
        ),
        "warning": (
            "This is a high-precision DOI pass, not a complete publication crosswalk. "
            "Unmatched records require title-author matching and selective validation."
        ),
        "matches_file": matches_path.name,
    }
    temporary = summary_path.with_suffix(summary_path.suffix + ".part")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, summary_path)
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
