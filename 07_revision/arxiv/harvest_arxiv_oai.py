#!/usr/bin/env python3
"""Harvest an arXiv OAI-PMH set while preserving every raw XML response."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


BASE_URL = "https://oaipmh.arxiv.org/oai"
OAI_NS = "http://www.openarchives.org/OAI/2.0/"
MIN_REQUEST_INTERVAL_SECONDS = 3.0
DEFAULT_USER_AGENT = "core-peripheral-arxiv-research/0.1"


@dataclass(frozen=True)
class BatchInfo:
    path: str
    batch_number: int
    response_date: str
    record_count: int
    deleted_record_count: int
    first_identifier: Optional[str]
    last_identifier: Optional[str]
    resumption_token: Optional[str]
    sha256: str
    size_bytes: int
    downloaded_at_utc: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set-spec", default="physics:hep-th", help="OAI-PMH setSpec, for example physics:hep-th")
    parser.add_argument("--metadata-prefix", default="arXivRaw")
    parser.add_argument(
        "--data-root",
        type=Path,
        default=Path("/Volumes/Extreme SSD/arxiv_attempt_stage_20260920"),
    )
    parser.add_argument(
        "--max-new-batches",
        type=int,
        default=0,
        help="Stop after this many new batches; zero means continue until complete.",
    )
    parser.add_argument("--request-interval", type=float, default=3.2)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--max-retries", type=int, default=6)
    parser.add_argument("--minimum-free-gib", type=float, default=5.0)
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT)
    return parser.parse_args()


def local_name(set_spec: str) -> str:
    return set_spec.replace(":", "_").replace("/", "_")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_batch(path: Path, batch_number: int) -> BatchInfo:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise RuntimeError(f"Invalid XML in {path}: {exc}") from exc

    error = root.find(f"{{{OAI_NS}}}error")
    if error is not None:
        code = error.attrib.get("code", "unknown")
        message = " ".join("".join(error.itertext()).split())
        raise RuntimeError(f"OAI-PMH error {code}: {message}")

    list_records = root.find(f"{{{OAI_NS}}}ListRecords")
    if list_records is None:
        raise RuntimeError(f"No ListRecords element in {path}")

    identifiers: list[str] = []
    deleted_count = 0
    for record in list_records.findall(f"{{{OAI_NS}}}record"):
        header = record.find(f"{{{OAI_NS}}}header")
        if header is None:
            continue
        if header.attrib.get("status") == "deleted":
            deleted_count += 1
        identifier = header.findtext(f"{{{OAI_NS}}}identifier")
        if identifier:
            identifiers.append(identifier.strip())

    token_text = list_records.findtext(f"{{{OAI_NS}}}resumptionToken")
    token = token_text.strip() if token_text and token_text.strip() else None
    response_date = root.findtext(f"{{{OAI_NS}}}responseDate", default="").strip()
    return BatchInfo(
        path=str(path),
        batch_number=batch_number,
        response_date=response_date,
        record_count=len(identifiers),
        deleted_record_count=deleted_count,
        first_identifier=identifiers[0] if identifiers else None,
        last_identifier=identifiers[-1] if identifiers else None,
        resumption_token=token,
        sha256=sha256_file(path),
        size_bytes=path.stat().st_size,
        downloaded_at_utc=datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
    )


def atomic_json_write(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def atomic_jsonl_write(path: Path, batches: list[BatchInfo]) -> None:
    temporary = path.with_suffix(path.suffix + ".part")
    with temporary.open("w", encoding="utf-8") as handle:
        for batch in batches:
            handle.write(json.dumps(asdict(batch), sort_keys=True) + "\n")
    os.replace(temporary, path)


def build_request_url(set_spec: str, metadata_prefix: str, token: Optional[str]) -> str:
    if token:
        query = {"verb": "ListRecords", "resumptionToken": token}
    else:
        query = {"verb": "ListRecords", "metadataPrefix": metadata_prefix, "set": set_spec}
    return f"{BASE_URL}?{urllib.parse.urlencode(query)}"


def download_with_retries(
    url: str,
    destination: Path,
    user_agent: str,
    timeout: float,
    max_retries: int,
) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "application/xml"})
    temporary = destination.with_suffix(destination.suffix + ".part")

    for attempt in range(max_retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response, temporary.open("wb") as output:
                shutil.copyfileobj(response, output)
            os.replace(temporary, destination)
            return
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            temporary.unlink(missing_ok=True)
            if attempt >= max_retries:
                raise RuntimeError(f"Request failed after {max_retries + 1} attempts: {exc}") from exc
            delay = min(120.0, 5.0 * (2**attempt))
            print(f"Request failed ({exc}); retrying in {delay:.0f} seconds.", flush=True)
            time.sleep(delay)


def main() -> int:
    args = parse_args()
    if args.request_interval < MIN_REQUEST_INTERVAL_SECONDS:
        raise SystemExit("--request-interval must be at least 3.0 seconds under the arXiv terms of use.")
    if args.max_new_batches < 0:
        raise SystemExit("--max-new-batches cannot be negative.")

    slug = local_name(args.set_spec)
    raw_dir = args.data_root / "raw" / slug
    log_dir = args.data_root / "logs"
    temp_dir = args.data_root / "tmp"
    for directory in (raw_dir, log_dir, temp_dir):
        directory.mkdir(parents=True, exist_ok=True)

    existing_files = sorted(raw_dir.glob("batch_*.xml"))
    existing_info = [inspect_batch(path, index) for index, path in enumerate(existing_files, start=1)]
    manifest_path = log_dir / f"harvest_{slug}_manifest.jsonl"
    atomic_jsonl_write(manifest_path, existing_info)
    if existing_info and existing_info[-1].resumption_token is None:
        print(f"Harvest is already complete with {len(existing_info):,} batches.")
        return 0

    next_token = existing_info[-1].resumption_token if existing_info else None
    next_batch_number = len(existing_info) + 1
    total_records = sum(item.record_count for item in existing_info)
    total_deleted = sum(item.deleted_record_count for item in existing_info)
    batch_infos = list(existing_info)
    new_batches = 0
    last_request_started: Optional[float] = None
    state_path = log_dir / f"harvest_{slug}.json"

    while True:
        if args.max_new_batches and new_batches >= args.max_new_batches:
            break

        free_bytes = shutil.disk_usage(args.data_root).free
        if free_bytes < args.minimum_free_gib * 1024**3:
            raise RuntimeError(
                f"Only {free_bytes / 1024**3:.2f} GiB remain at {args.data_root}; "
                f"the safety floor is {args.minimum_free_gib:.2f} GiB."
            )

        if last_request_started is not None:
            remaining = args.request_interval - (time.monotonic() - last_request_started)
            if remaining > 0:
                time.sleep(remaining)

        destination = raw_dir / f"batch_{next_batch_number:06d}.xml"
        url = build_request_url(args.set_spec, args.metadata_prefix, next_token)
        print(f"Downloading batch {next_batch_number:06d}...", flush=True)
        last_request_started = time.monotonic()
        download_with_retries(url, destination, args.user_agent, args.timeout, args.max_retries)

        try:
            info = inspect_batch(destination, next_batch_number)
        except Exception:
            failed_path = destination.with_suffix(".invalid.xml")
            os.replace(destination, failed_path)
            raise

        total_records += info.record_count
        total_deleted += info.deleted_record_count
        new_batches += 1
        batch_infos.append(info)
        next_token = info.resumption_token
        atomic_jsonl_write(manifest_path, batch_infos)

        state = {
            "set_spec": args.set_spec,
            "metadata_prefix": args.metadata_prefix,
            "base_url": BASE_URL,
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            "complete": next_token is None,
            "batch_count": next_batch_number,
            "record_count_including_possible_cross_batch_duplicates": total_records,
            "deleted_record_count": total_deleted,
            "next_resumption_token": next_token,
            "last_batch": asdict(info),
            "request_interval_seconds": args.request_interval,
        }
        atomic_json_write(state_path, state)
        print(
            f"Saved {info.record_count:,} records; cumulative records={total_records:,}; "
            f"next_token={'yes' if next_token else 'no'}.",
            flush=True,
        )

        if next_token is None:
            break
        next_batch_number += 1

    completed_batch_count = len(existing_info) + new_batches
    print(
        f"Stopped with {completed_batch_count:,} batches and {total_records:,} harvested records. "
        f"Complete={next_token is None}.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
