-- Avelo historical station-availability storage (PostgreSQL 15+).
-- Run once in Neon's SQL Editor. Safe to re-run (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS stations (
    station_id              TEXT PRIMARY KEY,
    name                    TEXT NOT NULL,
    short_name              TEXT,
    latitude                DOUBLE PRECISION NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude               DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    capacity                INTEGER CHECK (capacity >= 0),
    address                 TEXT,
    cross_street            TEXT,
    post_code               TEXT,
    region_id               TEXT,
    station_opening_hours   TEXT,
    is_virtual_station      BOOLEAN,
    is_valet_station        BOOLEAN,
    is_charging_station     BOOLEAN,
    information_feed_updated_at TIMESTAMPTZ,
    raw_information         JSONB NOT NULL,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Keep complete older station metadata only when it changes (not at every collection).
CREATE TABLE IF NOT EXISTS station_metadata_versions (
    station_id          TEXT NOT NULL REFERENCES stations(station_id),
    metadata_sha256     CHAR(64) NOT NULL,
    first_seen_at       TIMESTAMPTZ NOT NULL,
    raw_information     JSONB NOT NULL,
    PRIMARY KEY (station_id, metadata_sha256)
);

-- One record for every successful collector invocation, including a retry that
-- inserted 0 rows. Failures before the DB transaction are sent to job logs.
CREATE TABLE IF NOT EXISTS collection_runs (
    run_id                  UUID PRIMARY KEY,
    collection_slot         TIMESTAMPTZ NOT NULL,
    started_at              TIMESTAMPTZ NOT NULL,
    observed_at             TIMESTAMPTZ NOT NULL,
    finished_at             TIMESTAMPTZ NOT NULL,
    status_feed_updated_at  TIMESTAMPTZ,
    information_feed_updated_at TIMESTAMPTZ,
    feed_ttl_seconds        INTEGER,
    gbfs_version            TEXT,
    received_stations       INTEGER NOT NULL CHECK (received_stations >= 0),
    inserted_stations       INTEGER NOT NULL CHECK (inserted_stations >= 0),
    stale_stations          INTEGER NOT NULL CHECK (stale_stations >= 0),
    outcome                 TEXT NOT NULL CHECK (outcome IN ('success', 'duplicate')),
    notes                   TEXT
);
CREATE INDEX IF NOT EXISTS collection_runs_slot_idx
    ON collection_runs (collection_slot DESC);

-- One station observation per 5-minute time bucket.
CREATE TABLE IF NOT EXISTS availability_snapshots (
    station_id                  TEXT NOT NULL REFERENCES stations(station_id),
    collection_slot             TIMESTAMPTZ NOT NULL,
    run_id                      UUID NOT NULL REFERENCES collection_runs(run_id),
    observed_at                 TIMESTAMPTZ NOT NULL,
    last_reported               TIMESTAMPTZ NOT NULL,
    num_vehicles_available      INTEGER NOT NULL CHECK (num_vehicles_available >= 0),
    num_docks_available         INTEGER CHECK (num_docks_available >= 0), -- NULL for some virtual stations
    num_vehicles_disabled       INTEGER CHECK (num_vehicles_disabled >= 0),
    num_docks_disabled          INTEGER CHECK (num_docks_disabled >= 0),
    is_installed                BOOLEAN NOT NULL,
    is_renting                  BOOLEAN NOT NULL,
    is_returning                BOOLEAN NOT NULL,
    vehicle_types_available     JSONB,
    vehicle_docks_available     JSONB,
    capacity_at_observation     INTEGER CHECK (capacity_at_observation >= 0),
    metadata_sha256             CHAR(64) NOT NULL,
    is_stale                    BOOLEAN NOT NULL,
    raw_status                  JSONB NOT NULL,
    PRIMARY KEY (station_id, collection_slot),
    FOREIGN KEY (station_id, metadata_sha256)
        REFERENCES station_metadata_versions(station_id, metadata_sha256)
);
-- PK already helps retrieve a particular station over a time range.
-- Extra index helps retrieve all stations at a given time.
CREATE INDEX IF NOT EXISTS snapshots_slot_idx
    ON availability_snapshots (collection_slot DESC);
