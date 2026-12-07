#!/usr/bin/env python3
"""Export our own collected snapshots from Neon to local CSV files for modelling.

Read-only: it only runs SELECT/COPY queries. It skips the raw JSON columns so the
download stays small (roughly 30 MB per day of data instead of several hundred).

Writes two files (both gitignored under data/):
  data/live/snapshots.csv  one row per station per 5-minute collection slot, with the
                           same column names as the archive CSV, so
                           backend/build_table.py can read it directly
  data/live/stations.csv   station id, name, location and capacity

Needs DATABASE_URL in the environment or in a .env file at the repo root
(the same Neon connection string the collector uses; never commit it).

Usage:
    python scripts/export_neon.py                                # everything
    python scripts/export_neon.py --start 2026-11-20 --end 2026-12-07
    python backend/build_table.py --input data/live/snapshots.csv --output data/live/forecast_table_dec.json
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]

SNAPSHOT_QUERY = """
    SELECT
        collection_slot        AS observed_at,      -- regular 5-min grid; real fetch time is fetched_at
        station_id,
        num_vehicles_available AS num_bikes_available,
        num_docks_available,
        num_vehicles_disabled,
        num_docks_disabled,
        capacity_at_observation,
        is_installed,
        is_renting,
        is_returning,
        last_reported,
        is_stale,
        observed_at            AS fetched_at
    FROM availability_snapshots
    WHERE collection_slot >= {start}::timestamptz AND collection_slot < {end}::timestamptz
    ORDER BY collection_slot, station_id
"""

STATIONS_QUERY = """
    SELECT station_id, name, latitude, longitude, capacity, region_id,
           is_virtual_station, is_charging_station
    FROM stations
    ORDER BY station_id
"""


def copy_to_csv(conn: psycopg.Connection, query_text: str, params: dict, path: Path) -> int:
    """Stream a query to CSV with COPY (fast, and never holds all rows in memory)."""
    stmt = sql.SQL("COPY ({}) TO STDOUT WITH (FORMAT csv, HEADER true)").format(
        sql.SQL(query_text).format(**{k: sql.Literal(v) for k, v in params.items()})
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    with conn.cursor() as cur, path.open("wb") as f:
        with cur.copy(stmt) as copy:
            for chunk in copy:
                f.write(chunk)
                size += len(chunk)
    return size


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", default="2000-01-01", help="first UTC day to include, YYYY-MM-DD")
    parser.add_argument("--end", default="2100-01-01", help="UTC day after the last one, YYYY-MM-DD")
    parser.add_argument("--outdir", type=Path, default=ROOT / "data" / "live")
    args = parser.parse_args()

    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    url = os.getenv("DATABASE_URL")
    if not url:
        raise SystemExit("Set DATABASE_URL (in your shell or in a .env file at the repo root).")

    with psycopg.connect(url, connect_timeout=15) as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute(
                "SELECT min(collection_slot), max(collection_slot), count(DISTINCT collection_slot), count(*) "
                "FROM availability_snapshots WHERE collection_slot >= %s AND collection_slot < %s",
                (args.start, args.end),
            )
            first, last, slots, rows = cur.fetchone()
        if not rows:
            raise SystemExit("No snapshots in that range.")
        print(f"{rows:,} rows over {slots:,} collection slots, {first} -> {last} (UTC)")
        expected = int((last - first).total_seconds() // 300) + 1
        print(f"Slot coverage: {slots:,} of {expected:,} expected 5-min slots ({slots / expected:.1%})")

        out = args.outdir / "snapshots.csv"
        size = copy_to_csv(conn, SNAPSHOT_QUERY, {"start": args.start, "end": args.end}, out)
        print(f"Wrote {out} ({size / 1e6:.1f} MB)")
        out = args.outdir / "stations.csv"
        copy_to_csv(conn, STATIONS_QUERY, {}, out)
        print(f"Wrote {out}")


if __name__ == "__main__":
    main()
