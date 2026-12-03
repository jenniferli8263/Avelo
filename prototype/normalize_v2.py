"""Convert GBFS v2 station_status snapshots to v3 shape and append them to a CSV."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from collector import INFORMATION_URL, append_rows, build_rows, fetch_stations


def epoch_to_rfc3339(timestamp: int | float | None) -> str | None:
    """Convert a v2 POSIX timestamp to the RFC 3339 string v3 uses."""
    # Feeds use 0 as a "never reported" sentinel; treat it like a missing value.
    if not timestamp:
        return None
    moment = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    return moment.isoformat().replace("+00:00", "Z")


def v2_status_to_v3(status: dict[str, Any]) -> dict[str, Any]:
    """Rename and retype one v2 station_status entry to match v3."""
    vehicle_types = status.get("num_bikes_available_types") or {}
    converted = {
        "station_id": str(status.get("station_id", "")),
        "num_vehicles_available": status.get("num_bikes_available"),
        "vehicle_types_available": [
            {"vehicle_type_id": type_id, "count": count}
            for type_id, count in vehicle_types.items()
        ],
        "num_vehicles_disabled": status.get("num_bikes_disabled"),
        "num_docks_available": status.get("num_docks_available"),
        "num_docks_disabled": status.get("num_docks_disabled"),
        "is_installed": bool(status["is_installed"]) if "is_installed" in status else None,
        "is_renting": bool(status["is_renting"]) if "is_renting" in status else None,
        "is_returning": bool(status["is_returning"]) if "is_returning" in status else None,
        "last_reported": epoch_to_rfc3339(status.get("last_reported")),
    }
    return converted


def v2_feed_to_v3(payload: dict[str, Any]) -> dict[str, Any]:
    """Convert a whole v2 station_status payload to a v3-shaped payload."""
    try:
        stations = payload["data"]["stations"]
        last_updated = payload["last_updated"]
    except (KeyError, TypeError) as exc:
        raise ValueError("Not a GBFS v2 station_status payload") from exc

    return {
        "last_updated": epoch_to_rfc3339(last_updated),
        "ttl": payload.get("ttl", 0),
        "version": "3.0",
        "data": {"stations": [v2_status_to_v3(station) for station in stations]},
    }


def collect_input_files(paths: list[Path]) -> list[Path]:
    """Expand directories to the JSON files inside them."""
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(sorted(path.glob("*.json")))
        else:
            files.append(path)
    return files


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Normalize GBFS v2 station_status JSON files to v3 and append them "
            "to a CSV in the same format as collector.py."
        )
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        type=Path,
        help="v2 station_status JSON files, or directories containing them",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).with_name("snapshots_v2.csv"),
        help="CSV destination (default: snapshots_v2.csv beside this script)",
    )
    parser.add_argument(
        "--json-dir",
        type=Path,
        help="Also write each converted v3 payload as JSON into this directory",
    )
    parser.add_argument(
        "--information-url", default=INFORMATION_URL, help=argparse.SUPPRESS
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    files = collect_input_files(args.inputs)
    if not files:
        raise SystemExit("No JSON files found")

    snapshots = []
    for path in files:
        with path.open(encoding="utf-8") as input_file:
            snapshots.append((path, v2_feed_to_v3(json.load(input_file))))
    # Append in time order so the CSV reads chronologically.
    snapshots.sort(key=lambda item: item[1]["last_updated"])

    # v2 dumps carry no station metadata, so join against today's v3 feed.
    station_information = fetch_stations(args.information_url)

    if args.json_dir:
        args.json_dir.mkdir(parents=True, exist_ok=True)

    total = 0
    for path, feed in snapshots:
        observed_at = datetime.fromisoformat(feed["last_updated"].replace("Z", "+00:00"))
        rows = build_rows(feed["data"]["stations"], station_information, observed_at)
        append_rows(args.output, rows)
        total += len(rows)
        if args.json_dir:
            (args.json_dir / path.name).write_text(json.dumps(feed), encoding="utf-8")

    print(f"Appended {total:,} rows from {len(snapshots)} file(s) to {args.output}")


if __name__ == "__main__":
    main()
