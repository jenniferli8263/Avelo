# Avelo GBFS ingestion — implementation starter

This is an **additive implementation**: it does not overwrite the existing `collector.py`. Put `collector_db.py`, `schema.sql`, `Dockerfile`, and `requirements.txt` in the root of your Avelo repository. Keep the repository's existing dependencies in `requirements.txt` if there are others.

## 1. Create Neon PostgreSQL database

1. Create a PostgreSQL project in the [Neon console](https://console.neon.tech/); choose a region near the future Google Cloud Run Job.
2. Open **SQL Editor** and run the complete `schema.sql` file. This creates four tables: `stations`, `station_metadata_versions`, `collection_runs`, and `availability_snapshots`.
3. Click **Connect**, copy a PostgreSQL connection string with TLS (`sslmode=require`), and store it privately. The pooled string is fine for this short-lived collector; a direct connection is also fine for migrations.
4. Do **not** paste real credentials into GitHub or commit a `.env` file. Note Neon's current Free plan has limited storage/compute; uncompressed JSONB snapshots may exceed it quickly.

## 2. Validate the collector locally

From your Avelo repository:

```bash
python -m venv .venv
source .venv/bin/activate      # Windows PowerShell: .venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
python collector_db.py --dry-run
```

This retrieves and validates both public GBFS feeds but does not write to the database.

Set the actual Neon connection string in an environment variable **locally** (example for bash/zsh):

```bash
export DATABASE_URL='postgresql://...<your private Neon connection string>...'
python collector_db.py
```

The job inserts at most one row per station per **five-minute UTC collection slot**. A second execution within the same slot is safely ignored. The exact collection time remains stored in `observed_at`.

In Neon SQL Editor, verify:

```sql
SELECT COUNT(*) FROM stations;
SELECT COUNT(*) FROM availability_snapshots;
SELECT collection_slot, received_stations, inserted_stations, stale_stations, outcome
FROM collection_runs ORDER BY started_at DESC LIMIT 10;
SELECT station_id, collection_slot, num_vehicles_available, num_docks_available
FROM availability_snapshots ORDER BY collection_slot DESC LIMIT 10;
```

## 3. Deploy Cloud Run Job + Cloud Scheduler (after local test succeeds)

The deployed Python code runs **inside Cloud Run Jobs**; Cloud Scheduler only triggers it. Neon is the separate remote database.

1. Create a [Google Cloud](https://console.cloud.google.com/) project with billing enabled.
2. Enable Cloud Run, Cloud Build, Artifact Registry, Cloud Scheduler, and Secret Manager APIs.
3. Create a Google Cloud Secret Manager secret named `avelo-database-url` with your actual Neon connection string. Grant the Cloud Run **runtime service account** `Secret Manager Secret Accessor` permission for that secret.
4. Install and authenticate the [gcloud CLI](https://cloud.google.com/sdk/docs/install). From the repository directory containing the Dockerfile, deploy from source:

```bash
gcloud run jobs deploy avelo-gbfs-collector \
  --source . \
  --region us-east1 \
  --tasks 1 \
  --max-retries 1 \
  --task-timeout 240s \
  --set-secrets DATABASE_URL=avelo-database-url:latest
```

The Google Cloud runtime service account must have access to that secret; service-account/IAM configuration may be required before this command succeeds. Build permissions are also needed.

5. Execute **once manually** and inspect logs and Neon tables:

```bash
gcloud run jobs execute avelo-gbfs-collector --region us-east1 --wait
```

6. In **Cloud Run > Jobs > avelo-gbfs-collector > Triggers > Add Scheduler Trigger**, choose `2-59/5 * * * *` in time zone `Etc/UTC`, and a service account authorized to invoke the job (`roles/run.invoker`). This fires nominally at minutes 2, 7, 12, ... 57. Google Cloud's official guide: https://docs.cloud.google.com/run/docs/execute/jobs-on-schedule
7. Monitor Cloud Run job logs and `collection_runs`. Schedules may still retry/delay jobs; the primary key prevents duplicates within a five-minute slot.

**Important:** Never enable the schedule before confirming that a manual Cloud Run Job successfully writes to Neon. Monitor Neon's Free-plan storage and compute quotas. The database is not created or connected by these files; you must run the schema in your own project.

## 4. Data preservation strategy

- `availability_snapshots` stores the frequently queried fields **and the entire original station-status JSON** (`raw_status`). This increases storage but preserves optional new GBFS fields.
- `stations` stores current readable metadata plus the entire original information record.
- `station_metadata_versions` stores past metadata versions **only when their raw information changes**; snapshots link back to the exact version via `metadata_sha256`.
- `collection_runs` stores the feed version, TTL, feed update times, and job audit data.
- Optional future addition: retrieve and preserve `vehicle_types.json` when offered by Bike Share Toronto, so `vehicle_type_id` values can be mapped to conventional/e-bike types. The current starter collects type counts and IDs but does **not** capture the separate vehicle type definitions.
- Failed requests before database insertion are logged to stdout / Cloud Run logs, not inserted into `collection_runs` (which records committed runs). A later monitoring enhancement could record failures in a separate audit system.

## 5. Schema migrations

PostgreSQL supports migrations such as:

```sql
ALTER TABLE availability_snapshots ADD COLUMN num_ebikes_available INTEGER;
```

Existing rows will have NULL initially. If the GBFS field was in `raw_status`, a backfill is possible. Consider maintaining each schema change as a checked-in migration rather than editing the original `schema.sql` once deployed.

## 6. What hasn't been verified here

The live Toronto GBFS endpoints and your private Neon/Google Cloud accounts were not accessible from this environment. The source code was syntax-checked and normalization tested against an illustrative GBFS v3 payload, but there was **no live end-to-end database or Cloud Run execution**. Validate the actual feed and provider configuration with `--dry-run` before deploying.
