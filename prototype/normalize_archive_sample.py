"""Normalize data/external/archive_sample.csv (GBFS v2 values) to the snapshots.csv schema."""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from collector import CSV_FIELDS, INFORMATION_URL, build_rows, fetch_stations
from normalize_v2 import v2_status_to_v3

EXTERNAL_DIR = Path(__file__).resolve().parents[1] / "data" / "external"
INT_FIELDS = [
    "num_bikes_available",
    "num_docks_available",
    "is_installed",
    "is_renting",
    "is_returning",
    "last_reported",
]


def archive_row_to_v2(row: dict[str, str]) -> dict[str, Any]:
    """Turn one archive CSV row back into the v2 station_status dict it came from."""
    status: dict[str, Any] = {"station_id": row["station_id"]}
    for field in INT_FIELDS:
        if row.get(field) not in (None, ""):
            status[field] = int(row[field])
    return status


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Normalize the GitHub archive sample to the snapshots.csv schema."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=EXTERNAL_DIR / "archive_sample.csv",
        help="Archive sample CSV (default: data/external/archive_sample.csv)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=EXTERNAL_DIR / "normalized_archive_sample.csv",
        help="Destination CSV, overwritten on each run "
        "(default: data/external/normalized_archive_sample.csv)",
    )
    parser.add_argument(
        "--information-url", default=INFORMATION_URL, help=argparse.SUPPRESS
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    snapshots: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with args.input.open(newline="", encoding="utf-8") as input_file:
        for row in csv.DictReader(input_file):
            snapshots[row["observed_at"]].append(
                v2_status_to_v3(archive_row_to_v2(row))
            )

    # The archive has no station metadata, so join against today's v3 feed.
    station_information = fetch_stations(args.information_url)

    rows: list[dict[str, Any]] = []
    for observed_at in sorted(snapshots, key=datetime.fromisoformat):
        rows.extend(
            build_rows(
                snapshots[observed_at],
                station_information,
                datetime.fromisoformat(observed_at),
            )
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows):,} rows from {len(snapshots)} snapshot(s) to {args.output}")


if __name__ == "__main__":
    main()
