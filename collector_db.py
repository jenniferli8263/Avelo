"""Collect one Bike Share Toronto GBFS v3.0 snapshot into PostgreSQL.

Keeps all original station fields as JSONB alongside frequently queried columns.
The existing collector.py remains untouched; this is an additive DB collector.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os
from typing import Any
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
BASE = "https://toronto.publicbikesystem.net/customer/gbfs/v3.0"
STATUS_URL = f"{BASE}/station_status.json"
INFORMATION_URL = f"{BASE}/station_information.json"
LOG = logging.getLogger("avelo.collector")
UTC = timezone.utc


def utc_now() -> datetime:
    return datetime.now(UTC)


def parse_timestamp(value: Any) -> datetime:
    # v3 uses ISO 8601 strings; also tolerate legacy Unix epochs.
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        ts = datetime.fromtimestamp(value, tz=UTC)
    elif isinstance(value, str):
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            raise ValueError(f"Timestamp missing timezone: {value!r}")
    else:
        raise ValueError(f"Invalid timestamp: {value!r}")
    return ts.astimezone(UTC)


def optional_timestamp(value: Any) -> datetime | None:
    return None if value is None else parse_timestamp(value)


def five_minute_slot(timestamp: datetime) -> datetime:
    return timestamp.replace(
        minute=5 * (timestamp.minute // 5), second=0, microsecond=0
    )


def nonnegative_int(value: Any, field: str, *, optional: bool = False) -> int | None:
    if value is None and optional:
        return None
    if type(value) is not int or value < 0:
        raise ValueError(f"Expected nonnegative integer for {field}: {value!r}")
    return value


def required_bool(value: Any, field: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"Expected boolean for {field}: {value!r}")
    return value


def localized_text(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        for entry in value:
            if (
                isinstance(entry, dict)
                and entry.get("language") == "en"
                and isinstance(entry.get("text"), str)
            ):
                return entry["text"]
        for entry in value:
            if isinstance(entry, dict) and isinstance(entry.get("text"), str):
                return entry["text"]
    return None


def metadata_hash(information: dict[str, Any]) -> str:
    serialized = json.dumps(
        information, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def request_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=1.0,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        respect_retry_after_header=True,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def fetch_feed(session: requests.Session, url: str) -> dict[str, Any]:
    response = session.get(url, timeout=(5, 20))
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise ValueError(f"Malformed GBFS response: {url}")
    stations = payload["data"].get("stations")
    if not isinstance(stations, list) or not stations:
        raise ValueError(f"Missing or empty data.stations in {url}")
    return payload


def validate_and_prepare(
    status_feed: dict[str, Any],
    information_feed: dict[str, Any],
    started_at: datetime,
    observed_at: datetime,
) -> tuple[list[tuple], list[tuple], list[tuple], int]:
    """Return current metadata, versioned metadata, availability, and stale count."""
    infos: dict[str, dict[str, Any]] = {}
    metadata_rows = []
    metadata_history = []
    info_feed_updated = optional_timestamp(information_feed.get("last_updated"))
    for info in information_feed["data"]["stations"]:
        if not isinstance(info, dict) or not isinstance(info.get("station_id"), str):
            raise ValueError(f"Invalid station metadata ID: {info!r}")
        station_id = info["station_id"]
        if not station_id or station_id in infos:
            raise ValueError(f"Duplicate or blank metadata station ID: {station_id!r}")
        infos[station_id] = info
        name = localized_text(info.get("name"))
        lat, lon = info.get("lat"), info.get("lon")
        if (
            not isinstance(name, str)
            or not name
            or not isinstance(lat, (int, float))
            or isinstance(lat, bool)
            or not -90 <= lat <= 90
        ):
            raise ValueError(f"Invalid name or latitude for {station_id}")
        if (
            not isinstance(lon, (int, float))
            or isinstance(lon, bool)
            or not -180 <= lon <= 180
        ):
            raise ValueError(f"Invalid longitude for {station_id}")
        cap = nonnegative_int(info.get("capacity"), "capacity", optional=True)
        digest = metadata_hash(info)
        metadata_rows.append(
            (
                station_id,
                name,
                localized_text(info.get("short_name")),
                float(lat),
                float(lon),
                cap,
                info.get("address"),
                info.get("cross_street"),
                info.get("post_code"),
                info.get("region_id"),
                info.get("station_opening_hours"),
                info.get("is_virtual_station"),
                info.get("is_valet_station"),
                info.get("is_charging_station"),
                info_feed_updated,
                Jsonb(info),
            )
        )
        metadata_history.append((station_id, digest, observed_at, Jsonb(info)))

    snapshots = []
    seen: set[str] = set()
    stale = 0
    slot = five_minute_slot(started_at)
    for status in status_feed["data"]["stations"]:
        if not isinstance(status, dict) or not isinstance(
            status.get("station_id"), str
        ):
            raise ValueError(f"Invalid station status ID: {status!r}")
        station_id = status["station_id"]
        if not station_id or station_id in seen:
            raise ValueError(f"Duplicate or blank status station ID: {station_id!r}")
        seen.add(station_id)
        if station_id not in infos:
            raise ValueError(f"Missing metadata for status station {station_id}")
        info = infos[station_id]
        last_reported = parse_timestamp(status.get("last_reported"))
        is_stale = observed_at - last_reported > timedelta(minutes=5)
        stale += int(is_stale)
        snapshots.append(
            (
                station_id,
                slot,
                observed_at,
                last_reported,
                nonnegative_int(
                    status.get("num_vehicles_available"), "num_vehicles_available"
                ),
                nonnegative_int(
                    status.get("num_docks_available"),
                    "num_docks_available",
                    optional=True,
                ),
                nonnegative_int(
                    status.get("num_vehicles_disabled"),
                    "num_vehicles_disabled",
                    optional=True,
                ),
                nonnegative_int(
                    status.get("num_docks_disabled"),
                    "num_docks_disabled",
                    optional=True,
                ),
                required_bool(status.get("is_installed"), "is_installed"),
                required_bool(status.get("is_renting"), "is_renting"),
                required_bool(status.get("is_returning"), "is_returning"),
                (
                    Jsonb(status["vehicle_types_available"])
                    if "vehicle_types_available" in status
                    else None
                ),
                (
                    Jsonb(status["vehicle_docks_available"])
                    if "vehicle_docks_available" in status
                    else None
                ),
                nonnegative_int(info.get("capacity"), "capacity", optional=True),
                metadata_hash(info),
                is_stale,
                Jsonb(status),
            )
        )
    return metadata_rows, metadata_history, snapshots, stale


def persist(
    database_url: str,
    status_feed: dict[str, Any],
    info_feed: dict[str, Any],
    started_at: datetime,
    observed_at: datetime,
    metadata_rows: list[tuple],
    versions: list[tuple],
    snapshots: list[tuple],
    stale_count: int,
) -> int:
    run_id = uuid4()
    slot = five_minute_slot(started_at)
    with psycopg.connect(database_url, connect_timeout=15) as conn:
        with conn.cursor() as cur:
            # Only update station metadata when the source JSON actually changes.
            cur.executemany(
                """
                INSERT INTO stations (
                    station_id, name, short_name, latitude, longitude, capacity,
                    address, cross_street, post_code, region_id, station_opening_hours,
                    is_virtual_station, is_valet_station, is_charging_station,
                    information_feed_updated_at, raw_information
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (station_id) DO UPDATE SET
                    name = EXCLUDED.name, short_name = EXCLUDED.short_name,
                    latitude = EXCLUDED.latitude, longitude = EXCLUDED.longitude,
                    capacity = EXCLUDED.capacity, address = EXCLUDED.address,
                    cross_street = EXCLUDED.cross_street, post_code = EXCLUDED.post_code,
                    region_id = EXCLUDED.region_id,
                    station_opening_hours = EXCLUDED.station_opening_hours,
                    is_virtual_station = EXCLUDED.is_virtual_station,
                    is_valet_station = EXCLUDED.is_valet_station,
                    is_charging_station = EXCLUDED.is_charging_station,
                    information_feed_updated_at = EXCLUDED.information_feed_updated_at,
                    raw_information = EXCLUDED.raw_information,
                    updated_at = now()
                WHERE stations.raw_information IS DISTINCT FROM EXCLUDED.raw_information
            """,
                metadata_rows,
            )

            cur.executemany(
                """
                INSERT INTO station_metadata_versions
                    (station_id, metadata_sha256, first_seen_at, raw_information)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT DO NOTHING
            """,
                versions,
            )

            # Create run first: the snapshot foreign key references it.
            cur.execute(
                """
                INSERT INTO collection_runs (
                    run_id, collection_slot, started_at, observed_at, finished_at,
                    status_feed_updated_at, information_feed_updated_at,
                    feed_ttl_seconds, gbfs_version, received_stations,
                    inserted_stations, stale_stations, outcome
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0, %s, 'success'
                )
            """,
                (
                    run_id,
                    slot,
                    started_at,
                    observed_at,
                    utc_now(),
                    optional_timestamp(status_feed.get("last_updated")),
                    optional_timestamp(info_feed.get("last_updated")),
                    status_feed.get("ttl"),
                    status_feed.get("version"),
                    len(snapshots),
                    stale_count,
                ),
            )
            cur.executemany(
                """
                INSERT INTO availability_snapshots (
                    station_id, collection_slot, observed_at, last_reported,
                    num_vehicles_available, num_docks_available,
                    num_vehicles_disabled, num_docks_disabled,
                    is_installed, is_renting, is_returning,
                    vehicle_types_available, vehicle_docks_available,
                    capacity_at_observation, metadata_sha256, is_stale,
                    raw_status, run_id
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                ) ON CONFLICT (station_id, collection_slot) DO NOTHING
            """,
                [(*row, run_id) for row in snapshots],
            )
            inserted = max(cur.rowcount, 0)
            cur.execute(
                """
                UPDATE collection_runs
                SET inserted_stations = %s,
                    finished_at = %s,
                    outcome = CASE WHEN %s = 0 THEN 'duplicate' ELSE 'success' END
                WHERE run_id = %s
            """,
                (inserted, utc_now(), inserted, run_id),
            )
        # Context manager commits all writes together, or rolls back on failure.
    return inserted


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect one GBFS snapshot into PostgreSQL"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Fetch and validate without DB writes"
    )
    parser.add_argument("--status-url", default=STATUS_URL)
    parser.add_argument("--information-url", default=INFORMATION_URL)
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    started_at = utc_now()
    try:
        with request_session() as session:
            status_feed = fetch_feed(session, args.status_url)
            observed_at = utc_now()  # As close as possible to the status feed retrieval
            info_feed = fetch_feed(session, args.information_url)
        metadata_rows, versions, snapshots, stale = validate_and_prepare(
            status_feed, info_feed, started_at, observed_at
        )
        LOG.info(
            "Validated %s stations (%s stale) for slot %s",
            len(snapshots),
            stale,
            five_minute_slot(started_at),
        )
        if args.dry_run:
            LOG.info("DRY RUN: database not modified")
            return
        database_url = DATABASE_URL
        if not database_url:
            raise RuntimeError("DATABASE_URL environment variable is missing")
        inserted = persist(
            database_url,
            status_feed,
            info_feed,
            started_at,
            observed_at,
            metadata_rows,
            versions,
            snapshots,
            stale,
        )
        LOG.info(
            "Inserted %s snapshots; %s skipped as duplicates",
            inserted,
            len(snapshots) - inserted,
        )
    except Exception:
        LOG.exception("GBFS collection failed")
        raise


if __name__ == "__main__":
    main()
