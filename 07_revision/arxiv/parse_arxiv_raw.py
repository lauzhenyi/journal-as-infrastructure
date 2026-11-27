#!/usr/bin/env python3
"""Parse immutable arXivRaw OAI-PMH XML batches into a Parquet dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Optional

import pyarrow as pa
import pyarrow.parquet as pq


OAI_NS = "http://www.openarchives.org/OAI/2.0/"
ARXIV_RAW_NS = "http://arxiv.org/OAI/arXivRaw/"
WHITESPACE = re.compile(r"\s+")

SCHEMA = pa.schema(
    [
        ("arxiv_id", pa.string()),
        ("oai_identifier", pa.string()),
        ("oai_datestamp", pa.string()),
        ("set_specs", pa.list_(pa.string())),
        ("deleted", pa.bool_()),
        ("submitter", pa.string()),
        ("v1_date", pa.string()),
        ("latest_version_date", pa.string()),
        ("version_count", pa.int16()),
        ("version_labels", pa.list_(pa.string())),
        ("version_dates", pa.list_(pa.string())),
        ("title_latest", pa.string()),
        ("authors_raw", pa.string()),
        ("abstract_latest", pa.string()),
        ("categories", pa.list_(pa.string())),
        ("doi_raw", pa.string()),
        ("journal_ref_raw", pa.string()),
        ("comments_latest", pa.string()),
        ("license_latest", pa.string()),
        ("harvest_response_date", pa.string()),
        ("source_batch", pa.string()),
        ("source_sha256", pa.string()),
    ]
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set-spec", default="physics:hep-th")
    parser.add_argument(
        "--data-root",
        type=Path,
        default=Path("/Volumes/Extreme SSD/arxiv_attempt_stage_20260920"),
    )
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def local_name(set_spec: str) -> str:
    return set_spec.replace(":", "_").replace("/", "_")


def clean_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = WHITESPACE.sub(" ", value).strip()
    return cleaned or None


def child_text(parent: Optional[ET.Element], tag: str) -> Optional[str]:
    if parent is None:
        return None
    return clean_text(parent.findtext(f"{{{ARXIV_RAW_NS}}}{tag}"))


def parse_arxiv_date(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    parsed = parsedate_to_datetime(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_batch(path: Path) -> list[dict]:
    root = ET.parse(path).getroot()
    error = root.find(f"{{{OAI_NS}}}error")
    if error is not None:
        code = error.attrib.get("code", "unknown")
        message = clean_text("".join(error.itertext()))
        raise RuntimeError(f"OAI-PMH error {code} in {path}: {message}")

    response_date = clean_text(root.findtext(f"{{{OAI_NS}}}responseDate"))
    source_hash = sha256_file(path)
    rows: list[dict] = []
    for record in root.findall(f".//{{{OAI_NS}}}record"):
        header = record.find(f"{{{OAI_NS}}}header")
        if header is None:
            continue
        oai_identifier = clean_text(header.findtext(f"{{{OAI_NS}}}identifier"))
        set_specs = [
            value
            for value in (
                clean_text(item.text) for item in header.findall(f"{{{OAI_NS}}}setSpec")
            )
            if value
        ]
        deleted = header.attrib.get("status") == "deleted"
        raw = record.find(f".//{{{ARXIV_RAW_NS}}}arXivRaw")
        versions = raw.findall(f"{{{ARXIV_RAW_NS}}}version") if raw is not None else []
        version_labels = [item.attrib.get("version", "") for item in versions]
        version_dates = [
            parse_arxiv_date(clean_text(item.findtext(f"{{{ARXIV_RAW_NS}}}date")))
            for item in versions
        ]
        valid_version_dates = [value for value in version_dates if value]
        categories_raw = child_text(raw, "categories")
        arxiv_id = child_text(raw, "id")
        if not arxiv_id and oai_identifier and oai_identifier.startswith("oai:arXiv.org:"):
            arxiv_id = oai_identifier.removeprefix("oai:arXiv.org:")

        rows.append(
            {
                "arxiv_id": arxiv_id,
                "oai_identifier": oai_identifier,
                "oai_datestamp": clean_text(header.findtext(f"{{{OAI_NS}}}datestamp")),
                "set_specs": set_specs,
                "deleted": deleted,
                "submitter": child_text(raw, "submitter"),
                "v1_date": valid_version_dates[0] if valid_version_dates else None,
                "latest_version_date": valid_version_dates[-1] if valid_version_dates else None,
                "version_count": len(versions),
                "version_labels": version_labels,
                "version_dates": version_dates,
                "title_latest": child_text(raw, "title"),
                "authors_raw": child_text(raw, "authors"),
                "abstract_latest": child_text(raw, "abstract"),
                "categories": categories_raw.split() if categories_raw else [],
                "doi_raw": child_text(raw, "doi"),
                "journal_ref_raw": child_text(raw, "journal-ref"),
                "comments_latest": child_text(raw, "comments"),
                "license_latest": child_text(raw, "license"),
                "harvest_response_date": response_date,
                "source_batch": path.name,
                "source_sha256": source_hash,
            }
        )
    return rows


def atomic_json_write(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def main() -> int:
    args = parse_args()
    slug = local_name(args.set_spec)
    raw_dir = args.data_root / "raw" / slug
    processed_dir = args.data_root / "processed" / slug
    processed_dir.mkdir(parents=True, exist_ok=True)
    batch_paths = sorted(raw_dir.glob("batch_*.xml"))
    if not batch_paths:
        raise SystemExit(f"No batch XML files found in {raw_dir}")

    total_rows = 0
    total_deleted = 0
    files_written = 0
    for path in batch_paths:
        destination = processed_dir / f"{path.stem}.parquet"
        if destination.exists() and not args.overwrite:
            metadata = pq.read_metadata(destination)
            total_rows += metadata.num_rows
            deleted_column = pq.read_table(destination, columns=["deleted"])["deleted"]
            total_deleted += sum(bool(value.as_py()) for value in deleted_column)
            continue
        rows = parse_batch(path)
        table = pa.Table.from_pylist(rows, schema=SCHEMA)
        temporary = destination.with_suffix(destination.suffix + ".part")
        pq.write_table(table, temporary, compression="zstd", compression_level=7)
        os.replace(temporary, destination)
        total_rows += len(rows)
        total_deleted += sum(bool(row["deleted"]) for row in rows)
        files_written += 1
        print(f"Parsed {path.name}: {len(rows):,} rows.", flush=True)

    summary = {
        "set_spec": args.set_spec,
        "raw_batch_count": len(batch_paths),
        "processed_batch_count": len(list(processed_dir.glob("batch_*.parquet"))),
        "row_count": total_rows,
        "deleted_record_count": total_deleted,
        "files_written_this_run": files_written,
        "v1_date_source": "first arXivRaw version date",
        "text_version_warning": "title_latest and abstract_latest are harvest-time latest metadata, not v1 text",
        "raw_directory": str(raw_dir),
        "processed_directory": str(processed_dir),
    }
    atomic_json_write(processed_dir / "_metadata_summary.json", summary)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
