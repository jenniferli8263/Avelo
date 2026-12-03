"""Collect one Bike Share Toronto station snapshot and append it to a CSV."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

STATUS_URL = (
    "https://toronto.publicbikesystem.net/customer/gbfs/v3.0/" "station_status.json"
)
INFORMATION_URL = (
    "https://toronto.publicbikesystem.net/customer/gbfs/v3.0/"
    "station_information.json"
)

CSV_FIELDS = [
    "observed_at",
    "station_id",
    "station_name",
    "lat",
    "lon",
    "capacity",
    "num_bikes_available",
    "num_docks_available",
    "num_bikes_disabled",
    "num_docks_disabled",
    "is_installed",
    "is_renting",
    "is_returning",
    "last_reported",
]


def fetch_stations(url: str) -> list[dict[str, Any]]:
    """Fetch and minimally validate a GBFS station feed."""
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    payload = response.json()

    try:
        stations = payload["data"]["stations"]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"Unexpected GBFS response from {url}") from exc

    if not isinstance(stations, list):
        raise ValueError(f"Expected data.stations to be a list in {url}")
    return stations


# Normalizes station name locales
def get_station_name(info):
    names = info.get("name", [])

    if isinstance(names, str):
        return names

    return next(
        (name["text"] for name in names if name.get("language") == "en"),
        names[0].get("text") if names else None,
    )


def build_rows(
    statuses: list[dict[str, Any]],
    station_information: list[dict[str, Any]],
    observed_at: datetime | None = None,
) -> list[dict[str, Any]]:
    """Join station status with metadata and flatten it for CSV storage."""
    captured_at = observed_at or datetime.now(timezone.utc)
    captured_at_text = (
        captured_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    info_by_id = {
        str(station["station_id"]): station
        for station in station_information
        if station.get("station_id") is not None
    }

    rows: list[dict[str, Any]] = []
    for status in statuses:
        station_id = str(status.get("station_id", ""))
        info = info_by_id.get(station_id, {})
        rows.append(
            {
                "observed_at": captured_at_text,
                "station_id": station_id,
                "station_name": get_station_name(info),
                "lat": info.get("lat"),
                "lon": info.get("lon"),
                "capacity": info.get("capacity"),
                "num_bikes_available": status.get("num_vehicles_available"),
                "num_docks_available": status.get("num_docks_available"),
                "num_bikes_disabled": status.get("num_vehicles_disabled"),
                "num_docks_disabled": status.get("num_docks_disabled"),
                "is_installed": status.get("is_installed"),
                "is_renting": status.get("is_renting"),
                "is_returning": status.get("is_returning"),
                "last_reported": status.get("last_reported"),
            }
        )
    return rows


def append_rows(output_path: Path, rows: list[dict[str, Any]]) -> None:
    """Append rows, creating the CSV header when needed."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not output_path.exists() or output_path.stat().st_size == 0

    if not needs_header:
        with output_path.open(newline="", encoding="utf-8") as existing_file:
            existing_header = next(csv.reader(existing_file), [])
        if existing_header != CSV_FIELDS:
            raise ValueError(
                f"{output_path} has an unexpected header; refusing to mix schemas"
            )

    with output_path.open("a", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=CSV_FIELDS)
        if needs_header:
            writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Append one Bike Share Toronto station snapshot to a CSV."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).with_name("snapshots.csv"),
        help="CSV destination (default: snapshots.csv beside this script)",
    )
    parser.add_argument("--status-url", default=STATUS_URL, help=argparse.SUPPRESS)
    parser.add_argument(
        "--information-url", default=INFORMATION_URL, help=argparse.SUPPRESS
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    statuses = fetch_stations(args.status_url)
    station_information = fetch_stations(args.information_url)
    rows = build_rows(statuses, station_information)
    append_rows(args.output, rows)
    print(f"Appended {len(rows):,} station observations to {args.output}")


if __name__ == "__main__":
    main()
