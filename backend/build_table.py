"""Phase 1 (training): turn archived GBFS snapshots into a forecast lookup table.

The "model" is a calibrated persistence baseline: for a station that has N bikes
(or docks) now, how often does it still have at least one usable bike (or dock)
h minutes later? Probabilities are estimated per horizon (5/10/15 min), current
count (0..5, 6+) and time-of-day period, then smoothed toward the all-day value
when a group has few examples.

The archive snapshots are irregularly spaced (roughly 5-57 min apart), so each
snapshot is paired with the later snapshot whose elapsed time is closest to the
horizon, within +/- TOLERANCE_MIN.

Before building the final table, the script holds out the last ~20% of the time
range and reports how the table compares with plain persistence ("the live count
stays the same") on that unseen period.

Standard library only (no pandas), so it runs where compiled packages are blocked.

Usage:
    python backend/build_table.py
    python backend/build_table.py --input data/external/archive_sample.csv --output backend/forecast_table.json
"""

from __future__ import annotations

import argparse
import csv
import json
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HORIZONS_MIN = (5, 10, 15)
TOLERANCE_MIN = 2.5
MAX_BUCKET = 6  # counts of 6 or more share one bucket
SMOOTHING = 20  # pseudo-observations pulling a small group toward its all-day value
HOLDOUT_FRACTION = 0.2

# Time-of-day periods in Toronto local time: (name, first hour, last hour inclusive)
PERIODS = (
    ("night", 0, 6),
    ("am_peak", 7, 9),
    ("midday", 10, 15),
    ("pm_peak", 16, 19),
    ("evening", 20, 23),
)

ROOT = Path(__file__).resolve().parents[1]

try:
    from zoneinfo import ZoneInfo

    TORONTO = ZoneInfo("America/Toronto")
except Exception:  # Windows without the tzdata package: fall back to EST
    TORONTO = timezone(timedelta(hours=-5))


def period_of(ts: datetime) -> str:
    hour = ts.astimezone(TORONTO).hour
    return next(name for name, lo, hi in PERIODS if lo <= hour <= hi)


def as_bool(value: str | None) -> bool:
    return str(value).strip().lower() in ("true", "1")


def as_int(value: str | None) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def load_snapshots(path: Path) -> dict[datetime, dict[str, dict]]:
    """{observed_at: {station_id: {"bikes", "docks", "can_rent", "can_return"}}}"""
    snapshots: dict[datetime, dict[str, dict]] = defaultdict(dict)
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            bikes = as_int(row.get("num_bikes_available") or row.get("num_vehicles_available"))
            docks = as_int(row.get("num_docks_available"))
            if bikes is None:
                continue
            installed = as_bool(row.get("is_installed"))
            ts = datetime.fromisoformat(row["observed_at"].replace("Z", "+00:00"))
            snapshots[ts][row["station_id"]] = {
                "bikes": bikes,
                "docks": docks,
                "can_rent": installed and as_bool(row.get("is_renting")),
                "can_return": installed and as_bool(row.get("is_returning")),
            }
    return snapshots


def pair_snapshots(times: list[datetime]) -> dict[int, list[tuple[datetime, datetime]]]:
    """For each horizon, pair each snapshot with the later one closest to t + horizon."""
    pairs: dict[int, list[tuple[datetime, datetime]]] = {h: [] for h in HORIZONS_MIN}
    for t in times:
        for h in HORIZONS_MIN:
            target = t + timedelta(minutes=h)
            i = bisect_left(times, target)
            candidates = [times[k] for k in (i - 1, i) if 0 <= k < len(times) and times[k] > t]
            if not candidates:
                continue
            best = min(candidates, key=lambda c: abs((c - target).total_seconds()))
            if abs((best - target).total_seconds()) <= TOLERANCE_MIN * 60:
                pairs[h].append((t, best))
    return pairs


MODES = {
    # mode: (count field, permission flag)
    "bike": ("bikes", "can_rent"),
    "dock": ("docks", "can_return"),
}


def examples(snapshots, pairs):
    """Yield (mode, horizon, bucket, period, now_ok, outcome, t) for every station pair."""
    for h, hpairs in pairs.items():
        for t, future_t in hpairs:
            now_snap, fut_snap = snapshots[t], snapshots[future_t]
            period = period_of(t)
            for station_id, now in now_snap.items():
                fut = fut_snap.get(station_id)
                if fut is None:
                    continue
                for mode, (count_key, flag_key) in MODES.items():
                    if now[count_key] is None or fut[count_key] is None:
                        continue
                    # Stations that can't rent/return now are never recommended,
                    # so they don't belong in the table.
                    if not now[flag_key]:
                        continue
                    bucket = min(now[count_key], MAX_BUCKET)
                    outcome = fut[count_key] >= 1 and fut[flag_key]
                    yield mode, h, bucket, period, now[count_key] >= 1, outcome, t


def fit(example_iter):
    """Count successes per (mode, horizon, bucket) overall and per period."""
    overall = defaultdict(lambda: [0, 0])  # key -> [successes, n]
    by_period = defaultdict(lambda: [0, 0])
    for mode, h, bucket, period, _now_ok, outcome, _t in example_iter:
        for counts in (overall[(mode, h, bucket)], by_period[(mode, h, bucket, period)]):
            counts[0] += outcome
            counts[1] += 1
    return overall, by_period


def to_table(overall, by_period) -> dict:
    """Nested JSON-friendly table with smoothed probabilities."""
    table: dict = {}
    for (mode, h, bucket), (k, n) in sorted(overall.items()):
        p_all = k / n
        entry = {"p": round(p_all, 4), "n": n, "by_period": {}}
        for name, _lo, _hi in PERIODS:
            pk, pn = by_period.get((mode, h, bucket, name), (0, 0))
            p = (pk + SMOOTHING * p_all) / (pn + SMOOTHING)
            entry["by_period"][name] = {"p": round(p, 4), "n": pn}
        table.setdefault(mode, {}).setdefault(str(h), {})[str(bucket)] = entry
    return table


def lookup(table, mode, h, count, period):
    entry = table.get(mode, {}).get(str(h), {}).get(str(min(count, MAX_BUCKET)))
    if entry is None:
        return None
    return entry["by_period"].get(period, entry)["p"]


def evaluate(snapshots, pairs, times):
    """Fit on the earlier period, score table vs persistence on the held-out later period."""
    cutoff = times[0] + (times[-1] - times[0]) * (1 - HOLDOUT_FRACTION)
    train = [e for e in examples(snapshots, pairs) if e[-1] < cutoff]
    test = [e for e in examples(snapshots, pairs) if e[-1] >= cutoff]
    table = to_table(*fit(train))

    print(f"\nHoldout check: trained before {cutoff:%Y-%m-%d %H:%M} UTC, tested after it")
    print(f"{'mode':5} {'h':>3} {'n_test':>8} | {'Brier persist':>13} {'Brier table':>11} | "
          f"{'false-go persist':>16} {'false-go table':>14} | {'1-3 left: false-go':>18}")
    for mode in MODES:
        for h in HORIZONS_MIN:
            rows = [e for e in test if e[0] == mode and e[1] == h]
            if not rows:
                continue
            brier_p = brier_t = 0.0
            go_p = fg_p = go_t = fg_t = low_go = low_fg = 0
            for _m, _h, bucket, period, now_ok, outcome, _t in rows:
                p = lookup(table, mode, h, bucket, period)
                p = p if p is not None else float(now_ok)
                brier_p += (float(now_ok) - outcome) ** 2
                brier_t += (p - outcome) ** 2
                if now_ok:  # persistence says go whenever the count is >= 1
                    go_p += 1
                    fg_p += not outcome
                    if bucket <= 3:
                        low_go += 1
                        low_fg += not outcome
                if p >= 0.5:  # the app's 50% floor
                    go_t += 1
                    fg_t += not outcome
            n = len(rows)
            print(f"{mode:5} {h:>3} {n:>8} | {brier_p / n:>13.4f} {brier_t / n:>11.4f} | "
                  f"{fg_p / max(go_p, 1):>16.2%} {fg_t / max(go_t, 1):>14.2%} | "
                  f"{low_fg / max(low_go, 1):>18.2%}")
    print("Lower Brier is better. 'false-go' = recommended, but nothing usable on arrival.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, default=ROOT / "data" / "external" / "archive_sample.csv")
    parser.add_argument("--output", type=Path, default=ROOT / "backend" / "forecast_table.json")
    args = parser.parse_args()

    snapshots = load_snapshots(args.input)
    times = sorted(snapshots)
    if len(times) < 3:
        raise SystemExit("Need at least 3 snapshots to build a table.")
    pairs = pair_snapshots(times)
    print(f"Loaded {len(times)} snapshots, {times[0]} -> {times[-1]} (UTC)")
    for h in HORIZONS_MIN:
        print(f"  {h:>2}-min horizon: {len(pairs[h])} snapshot pairs")

    evaluate(snapshots, pairs, times)

    overall, by_period = fit(examples(snapshots, pairs))
    output = {
        "model": "calibrated-persistence",
        "model_version": "cp-v1",
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": str(args.input.name),
        "data_range_utc": [times[0].isoformat(), times[-1].isoformat()],
        "horizons_min": list(HORIZONS_MIN),
        "max_bucket": MAX_BUCKET,
        "periods": {name: [lo, hi] for name, lo, hi in PERIODS},
        "table": to_table(overall, by_period),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=1), encoding="utf-8")
    print(f"\nWrote {args.output}")

    print("\nP(usable bike on arrival) by bikes now, all-day:")
    for h in HORIZONS_MIN:
        cells = output["table"]["bike"].get(str(h), {})
        line = "  ".join(f"{b}:{cells[b]['p']:.2f}" for b in sorted(cells, key=int))
        print(f"  {h:>2} min  {line}")


if __name__ == "__main__":
    main()
