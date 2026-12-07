import csv
from collections import Counter
from datetime import datetime
from statistics import median

times, stations, rows, zero_bikes = set(), set(), 0, 0
with open("data/external/archive_sample.csv", newline="", encoding="utf-8") as f:
    for r in csv.DictReader(f):
        rows += 1
        times.add(r["observed_at"])
        stations.add(r["station_id"])
        zero_bikes += r["num_bikes_available"] == "0"

ts = sorted(datetime.fromisoformat(t) for t in times)
gaps = sorted((b - a).total_seconds() / 60 for a, b in zip(ts, ts[1:]))
print("rows:", rows, "| stations:", len(stations), "| snapshots:", len(ts))
print("range (UTC):", ts[0], "->", ts[-1])
print("minutes between snapshots: min %.1f | p10 %.1f | median %.1f | p90 %.1f | max %.1f" % (
    gaps[0], gaps[len(gaps) // 10], median(gaps), gaps[len(gaps) * 9 // 10], gaps[-1]))
print("share of station-snapshots with 0 bikes:", round(zero_bikes / rows, 3))