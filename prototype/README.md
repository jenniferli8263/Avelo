# Bike Share Toronto data prototype

This prototype collects the live Bike Share Toronto GBFS station feed and
explores whether repeated snapshots are usable as a station-demand dataset.

## Files

- `collector.py` fetches station status plus station metadata and appends one
  row per station to `snapshots.csv`.
- `snapshots.csv` contains locally collected observations and is ignored by Git.
- `snapshots_sample.csv` contains two snapshots for running the notebook after cloning.
- `data_exploration.ipynb` checks coverage and missing values, estimates trips,
  and plots demand by hour and station.

## Setup

From the repository root:

```sh
cd prototype
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Collect snapshots

Run the collector once:

```sh
python collector.py
```

Each run appends a complete station snapshot. For useful hourly demand
estimates, run it every 5 minutes with `./run_collector.sh` or with cron:

```cron
*/5 * * * * cd /absolute/path/to/Avelo/prototype && .venv/bin/python collector.py >> collector.log 2>&1
```

The output path defaults to `snapshots.csv` beside `collector.py`, so collection
does not depend on the shell's working directory. Use `--output PATH` to change
it.

## Explore the data

Start Jupyter:

```sh
jupyter lab data_exploration.ipynb
```

Run all cells. The notebook uses `snapshots.csv` when available and falls back
to `snapshots_sample.csv`. It reports:

- station observations and collection snapshots
- estimated departures (the prototype's trip proxy)
- date range and number of unique stations
- missing values by column
- estimated departures by hour of day
- busiest stations by observed bike movement
- a station-demand map

The notebook compares current bike availability with observations 5, 7, 10,
and 15 minutes later. From `prototype/`, download an optional historical
sample to include the archive checks:

```sh
python ../scripts/download_archive_sample.py
python normalize_archive_sample.py  # optional, for analysis in the snapshots.csv schema
```

## Important limitation

The GBFS endpoint is a **live station-status feed**, not trip history. The
notebook estimates departures when a station's available-bike count falls
between consecutive snapshots. Returns and operator rebalancing can also change
that count, so these are demand proxies rather than authoritative trip records.

This is suitable for testing coverage, collection reliability, and broad demand
patterns. Claims about the exact number of trips should use an official
completed-trip dataset instead.
