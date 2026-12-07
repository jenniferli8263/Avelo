#!/usr/bin/env python3
"""Download every archived station_status snapshot in a date range from
siefkenj/toronto-bikeshare-data and save them as one CSV.

Why this exists: download_archive_sample.py lists files through the GitHub API,
which truncates very large folders, so it could only reach part of the archive
(it ended up with January 2026). This script uses a "partial" git clone to get
the full list of ~100k filenames (without their contents), then downloads only
the files inside the requested range, in parallel, straight into memory.

Requires git on PATH. Standard library only otherwise.

Usage:
    python scripts/fetch_archive_range.py --start 2025-07-07 --end 2025-07-21
    python scripts/fetch_archive_range.py --start 2025-07-07 --end 2025-07-21 --output data/external/summer.csv

Dates are UTC days; --end is exclusive. Output columns match archive_sample.csv,
so backend/build_table.py can read it directly.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
import tarfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

REPO_URL = "https://github.com/siefkenj/toronto-bikeshare-data.git"
RAW_URL = "https://raw.githubusercontent.com/siefkenj/toronto-bikeshare-data/main/"
ROOT = Path(__file__).resolve().parents[1]
CLONE_DIR = ROOT / "data" / "external" / "archive_repo"
NAME_RE = re.compile(r"^station_status/(\d{10})\.tar\.xz$")
FIELDS = [
    "observed_at", "station_id", "num_bikes_available", "num_docks_available",
    "is_installed", "is_renting", "is_returning", "last_reported",
    "feed_last_updated", "source", "archive_filename",
]
WORKERS = 8  # parallel downloads


def git(*args: str) -> str:
    result = subprocess.run(["git", "-C", str(CLONE_DIR), *args],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"git {' '.join(args[:3])} failed:\n{result.stderr.strip()}")
    return result.stdout


def ensure_clone() -> None:
    if (CLONE_DIR / ".git").exists():
        return
    print("Cloning the file list (no file contents yet)...")
    CLONE_DIR.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "--quiet", "--filter=blob:none", "--no-checkout",
                    "--depth", "1", REPO_URL, str(CLONE_DIR)], check=True)


def parse_day(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)


def download(name: str, retries: int = 3) -> bytes:
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(RAW_URL + name, timeout=60) as response:
                return response.read()
        except OSError:
            if attempt == retries:
                raise
            time.sleep(2 ** attempt)


def read_snapshot(data: bytes) -> dict:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as archive:
        member = next(m for m in archive.getmembers() if m.isfile() and m.name.endswith(".json"))
        with archive.extractfile(member) as f:
            return json.load(f)


def rows_for(payload: dict, ts: int, name: str) -> list[dict]:
    observed = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    rows = []
    for s in payload.get("data", {}).get("stations", []):
        bikes = s.get("num_bikes_available", s.get("num_vehicles_available"))
        docks = s.get("num_docks_available")
        if not s.get("station_id") or bikes is None or docks is None:
            continue
        rows.append({
            "observed_at": observed, "station_id": str(s["station_id"]),
            "num_bikes_available": bikes, "num_docks_available": docks,
            "is_installed": s.get("is_installed"), "is_renting": s.get("is_renting"),
            "is_returning": s.get("is_returning"), "last_reported": s.get("last_reported"),
            "feed_last_updated": payload.get("last_updated"),
            "source": "siefkenj/toronto-bikeshare-data", "archive_filename": name,
        })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", required=True, help="first UTC day, YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="UTC day after the last one, YYYY-MM-DD")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "external" / "archive_range.csv")
    args = parser.parse_args()
    start, end = parse_day(args.start).timestamp(), parse_day(args.end).timestamp()

    ensure_clone()
    selected = []
    for name in git("ls-tree", "-r", "--name-only", "HEAD").splitlines():
        m = NAME_RE.match(name)
        if m and start <= int(m.group(1)) < end:
            selected.append((int(m.group(1)), name))
    selected.sort()
    if not selected:
        raise SystemExit("No snapshots in that range.")
    print(f"{len(selected)} snapshots in range; downloading with {WORKERS} parallel workers...")

    def fetch(item):
        ts, name = item
        try:
            return rows_for(read_snapshot(download(name)), ts, name)
        except Exception as exc:  # a missing or corrupt archive file
            print(f"  skipped {name}: {exc}")
            return None

    args.output.parent.mkdir(parents=True, exist_ok=True)
    total = skipped = 0
    with args.output.open("w", newline="", encoding="utf-8") as f, ThreadPoolExecutor(WORKERS) as pool:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for i, rows in enumerate(pool.map(fetch, selected), start=1):  # map keeps time order
            if rows is None:
                skipped += 1
                continue
            writer.writerows(rows)
            total += len(rows)
            if i % 100 == 0 or i == len(selected):
                print(f"  {i}/{len(selected)}")
    print(f"Saved {total:,} rows from {len(selected) - skipped} snapshots to {args.output}")


if __name__ == "__main__":
    main()
