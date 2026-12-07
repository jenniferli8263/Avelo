"""Is the archive sample 'alive'? Per day: how often station counts change between
consecutive snapshots, and how stale each station's own last_reported time is.

Usage: python scripts/check_activity.py [path/to/csv]
"""

import csv
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median

path = sys.argv[1] if len(sys.argv) > 1 else "data/external/archive_sample.csv"
EST = timezone(timedelta(hours=-5))

snaps = defaultdict(dict)  # time -> station -> (bikes, last_reported)
with open(path, newline="", encoding="utf-8") as f:
    for r in csv.DictReader(f):
        t = datetime.fromisoformat(r["observed_at"].replace("Z", "+00:00"))
        lr = r.get("last_reported") or ""
        try:
            lr_t = datetime.fromtimestamp(float(lr), tz=timezone.utc)
        except ValueError:
            lr_t = datetime.fromisoformat(lr.replace("Z", "+00:00")) if lr else None
        snaps[t][r["station_id"]] = (r["num_bikes_available"], lr_t)

times = sorted(snaps)
by_day = defaultdict(lambda: {"pairs": 0, "changed": 0, "compared": 0, "stale_min": []})
for a, b in zip(times, times[1:]):
    day = a.astimezone(EST).strftime("%a %b %d")
    d = by_day[day]
    d["pairs"] += 1
    for sid, (bikes, lr) in snaps[a].items():
        if sid in snaps[b]:
            d["compared"] += 1
            d["changed"] += snaps[b][sid][0] != bikes
        if lr:
            d["stale_min"].append((a - lr).total_seconds() / 60)

print(f"{'day (Toronto)':14} {'pairs':>5} {'% stations changed per gap':>27} {'median last_reported age (min)':>31}")
for day, d in by_day.items():
    pct = 100 * d["changed"] / max(d["compared"], 1)
    age = median(d["stale_min"]) if d["stale_min"] else float("nan")
    print(f"{day:14} {d['pairs']:>5} {pct:>26.2f}% {age:>31.1f}")
