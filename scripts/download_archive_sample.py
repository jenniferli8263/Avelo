#!/usr/bin/env python3
"""Download a small, consecutive sample from siefkenj/toronto-bikeshare-data.

Requires: pip install requests
Usage: python scripts/download_archive_sample.py --count 12

Archive files are timestamp-named .tar.xz files, each containing a GBFS JSON
station_status snapshot. This script does NOT clone the source repository.
"""

import argparse
import csv
import io
import json
import re
import sys
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

OWNER = "siefkenj"
REPO = "toronto-bikeshare-data"
BRANCH = "main"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
RAW = f"https://raw.githubusercontent.com/{OWNER}/{REPO}/{BRANCH}/station_status"
FIELDS = [
    "observed_at", "station_id", "num_bikes_available", "num_docks_available",
    "is_installed", "is_renting", "is_returning", "last_reported",
    "feed_last_updated", "source", "archive_filename",
]
ARCHIVE_RE = re.compile(r"(?:^|/)(\d{10})\.tar\.xz$")


def get_json(session, url, retries=4, **kwargs):
    # GitHub intermittently returns 5xx when listing very large trees; retry with backoff.
    for attempt in range(retries + 1):
        try:
            response = session.get(url, timeout=90, **kwargs)
        except (requests.ConnectionError, requests.Timeout):
            if attempt == retries:
                raise
        else:
            if response.status_code < 500 or attempt == retries:
                response.raise_for_status()
                return response.json()
        wait = 2 ** (attempt + 1)
        print(f"GitHub request failed; retrying in {wait}s ({attempt + 1}/{retries})", file=sys.stderr)
        time.sleep(wait)


def list_archive_paths(session):
    root = get_json(session, f"{API}/git/trees/{BRANCH}")
    folder = next((x for x in root.get("tree", [])
                   if x.get("path") == "station_status" and x.get("type") == "tree"), None)
    if not folder:
        raise RuntimeError("Could not find station_status in the repository root tree")

    # Git Trees supports large directories better than Contents API (1,000-file cap).
    tree = get_json(session, f"{API}/git/trees/{folder['sha']}", params={"recursive": 1})
    if tree.get("truncated"):
        print("NOTE: GitHub truncated this large directory listing. "
              "Sampling from the available portion, not necessarily the newest dates.", file=sys.stderr)
    paths = []
    for item in tree.get("tree", []):
        m = ARCHIVE_RE.search(item.get("path", ""))
        if item.get("type") == "blob" and m:
            paths.append((int(m.group(1)), item["path"]))
    if not paths:
        raise RuntimeError("No timestamped .tar.xz snapshots found in GitHub's tree listing")
    return sorted(paths)


def choose_window(paths, count, max_gap_seconds=3600):
    """Pick latest continuous available block, avoiding widely separated snapshots."""
    runs = []
    run = []
    for item in paths:
        if run and item[0] - run[-1][0] > max_gap_seconds:
            runs.append(run)
            run = []
        run.append(item)
    if run:
        runs.append(run)
    eligible = [run for run in runs if len(run) >= count]
    if eligible:
        return eligible[-1][-count:]
    longest = max(runs, key=len)
    print(f"WARNING: longest contiguous block has only {len(longest)} snapshots; "
          f"requested {count}.", file=sys.stderr)
    return longest[-count:]


def read_snapshot(archive_bytes):
    """Read JSON inside .tar.xz in memory; never extract unsafe paths to disk."""
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:xz") as archive:
        members = [m for m in archive.getmembers() if m.isfile() and m.name.endswith(".json")]
        if not members:
            raise ValueError("Archive does not contain a JSON file")
        if members[0].size > 20_000_000:
            raise ValueError("Unexpectedly large JSON member")
        with archive.extractfile(members[0]) as file:
            payload = json.load(file)
    return payload


def normalize_snapshot(payload, timestamp, archive_path):
    data = payload.get("data", {})
    stations = data.get("stations")
    if not isinstance(stations, list):
        raise ValueError("Unexpected GBFS structure: expected data.stations list")
    observed = datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()
    rows = []
    for s in stations:
        bike_count = s.get("num_bikes_available", s.get("num_vehicles_available"))
        dock_count = s.get("num_docks_available")
        if not s.get("station_id") or bike_count is None or dock_count is None:
            continue
        rows.append({
            "observed_at": observed,
            "station_id": str(s["station_id"]),
            "num_bikes_available": bike_count,
            "num_docks_available": dock_count,
            "is_installed": s.get("is_installed"),
            "is_renting": s.get("is_renting"),
            "is_returning": s.get("is_returning"),
            "last_reported": s.get("last_reported"),
            "feed_last_updated": payload.get("last_updated"),
            "source": f"{OWNER}/{REPO}",
            "archive_filename": archive_path,
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=12,
                        help="Number of nearby snapshots to download (default: 12)")
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).resolve().parents[1] / "data" / "external" / "archive_sample.csv")
    args = parser.parse_args()
    if not 1 <= args.count <= 500:
        parser.error("--count must be between 1 and 100")

    session = requests.Session()
    session.headers.update({"User-Agent": "Avelo-research-sample/1.0",
                            "Accept": "application/vnd.github+json"})

    available = list_archive_paths(session)
    sample = choose_window(available, args.count)
    print(f"Found {len(available):,} available snapshot filenames; downloading {len(sample)}.")
    if sample:
        print("Selected UTC range:",
              datetime.fromtimestamp(sample[0][0], tz=timezone.utc).isoformat(), "to",
              datetime.fromtimestamp(sample[-1][0], tz=timezone.utc).isoformat())
    rows = []
    for i, (timestamp, path) in enumerate(sample, start=1):
        url = f"{RAW}/{path}"
        response = session.get(url, timeout=60)
        response.raise_for_status()
        batch = normalize_snapshot(read_snapshot(response.content), timestamp, path)
        rows.extend(batch)
        print(f"[{i}/{len(sample)}] {path}: {len(batch)} stations")

    if not rows:
        raise RuntimeError("Downloaded snapshots contained no usable station records")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Saved {len(rows):,} rows to {args.output}")
    print("Reminder: this is a third-party sample; validate timestamp gaps, station IDs, and flags before benchmarking.")


if __name__ == "__main__":
    main()
