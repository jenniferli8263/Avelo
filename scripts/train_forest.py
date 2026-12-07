#!/usr/bin/env python3
"""First learned model for Avelo: a random forest that estimates the chance a station
still has a usable bike (or dock) 5, 10 or 15 minutes from now.

Also trains two variants: the forest with isotonic calibration ("forest_cal", fit on
the last 15% of the training period) and gradient-boosted trees ("boost"), and checks
how go/no-go mistakes change if 'go' needs a chance above 50%, 70%, 80%, 90% or 95%.

All are compared on the same held-out later period against two baselines:
  persistence  "the live count stays the same" (what the official app implies)
  table        the calibrated lookup table from backend/build_table.py (cp-v1):
               historical success rate per current count (0..5, 6+) and time of day

Train on the first 80% of the time range, test on the last 20% (no shuffling).
Snapshot pairing uses the same rule as build_table.py (closest later snapshot
within +/- 2.5 min of the horizon), so all three are scored on identical examples.

Inputs the forest gets (the table only gets the first and the time-of-day period):
  count now, the other count (docks for bike mode), fill ratio,
  change since the previous snapshot and how long ago that was,
  hour of day, day of week, horizon,
  the 5 nearest stations: total count, how many are empty, their recent change.

Outputs:
  printed results table (copy into slides)
  results/model_results.csv
  results/reliability_15min.png   (do 80% forecasts come true 80% of the time?)
  results/feature_importance.csv

Usage:
    python scripts/train_forest.py
    python scripts/train_forest.py --input data/external/archive_range.csv --stations data/live/stations.csv
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.isotonic import IsotonicRegression

ROOT = Path(__file__).resolve().parents[1]
HORIZONS = (5, 10, 15)
TOLERANCE_MIN = 2.5
PREV_MAX_GAP_MIN = 20   # ignore "previous snapshot" if it is older than this
MAX_BUCKET = 6
SMOOTHING = 20
HOLDOUT_FRACTION = 0.2
K_NEIGHBORS = 5
MIN_P = 0.5             # the app's "go" threshold
CUTOFFS = (0.5, 0.7, 0.8, 0.9, 0.95)   # alternative "go" thresholds to compare
CALIB_FRACTION = 0.15   # last 15% of the training period is held back to calibrate the forest
MODEL_ORDER = ("persistence", "table", "forest", "forest_cal", "boost", "forest_v2_cal")
PERIODS = (("night", 0, 6), ("am_peak", 7, 9), ("midday", 10, 15), ("pm_peak", 16, 19), ("evening", 20, 23))
FEATURES = [
    "h", "count_now", "other_now", "fill", "delta_prev", "gap_prev_min", "has_prev",
    "hour", "dow", "weekend", "nbr_count", "nbr_empty", "nbr_delta",
]
# v2 = v1 + longer trends + this station's own history (computed from training days only)
TREND_FEATURES = ["delta30", "has30", "delta60", "has60", "nbr_delta30"]
HISTORY_FEATURES = ["st_empty", "st_empty_period", "st_fail_low"]
FEATURES_V2 = FEATURES + TREND_FEATURES + HISTORY_FEATURES
HISTORY_SMOOTHING = 50   # pseudo-observations pulling a station with little history toward the average


# ------------------------------------------------------------------ loading

def as_flag(series: pd.Series) -> np.ndarray:
    return series.astype(str).str.strip().str.lower().isin(["true", "1", "1.0", "t"]).to_numpy()


def load_wide(path: Path):
    """Snapshots as time x station matrices (NaN where a station is missing)."""
    cols = ["observed_at", "station_id", "num_bikes_available", "num_docks_available",
            "is_installed", "is_renting", "is_returning"]
    df = pd.read_csv(path, usecols=cols, dtype={"station_id": str})
    t = pd.to_datetime(df["observed_at"], utc=True)
    times, ti = np.unique(t.dt.tz_convert(None).to_numpy(dtype="datetime64[ns]"), return_inverse=True)
    stations, si = np.unique(df["station_id"].to_numpy(), return_inverse=True)
    shape = (len(times), len(stations))

    def matrix(values):
        m = np.full(shape, np.nan, dtype=np.float32)
        m[ti, si] = values
        return m

    installed = as_flag(df["is_installed"])
    wide = {
        "bike": matrix(pd.to_numeric(df["num_bikes_available"], errors="coerce").to_numpy()),
        "dock": matrix(pd.to_numeric(df["num_docks_available"], errors="coerce").to_numpy()),
        "bike_ok": matrix(installed & as_flag(df["is_renting"])),
        "dock_ok": matrix(installed & as_flag(df["is_returning"])),
    }
    return pd.DatetimeIndex(times).tz_localize("UTC"), stations, wide


def nearest_neighbors(stations: np.ndarray, stations_csv: Path):
    """Indices of the K nearest stations for each station, and which stations have coordinates."""
    info = pd.read_csv(stations_csv, dtype={"station_id": str}).set_index("station_id")
    lat = info["latitude"].reindex(stations).to_numpy(dtype=float)
    lon = info["longitude"].reindex(stations).to_numpy(dtype=float)
    has_coord = ~np.isnan(lat) & ~np.isnan(lon)
    x = np.where(has_coord, lon, 0) * 111.32 * np.cos(np.radians(43.7))
    y = np.where(has_coord, lat, 0) * 110.57
    dist = np.hypot(x[:, None] - x[None, :], y[:, None] - y[None, :])
    dist[~has_coord, :] = np.inf
    dist[:, ~has_coord] = np.inf
    np.fill_diagonal(dist, np.inf)
    names = info["name"].reindex(stations).fillna("").to_numpy() if "name" in info else np.full(len(stations), "")
    geo = {"x_km": x, "y_km": y, "names": names}
    return np.argsort(dist, axis=1)[:, :K_NEIGHBORS], has_coord, geo


# ------------------------------------------------------------------ examples

def future_index(tsec: np.ndarray, h: int) -> np.ndarray:
    """For each snapshot, the later snapshot closest to t + h (or -1 if none within tolerance)."""
    n = len(tsec)
    idx = np.arange(n)
    target = tsec + h * 60
    k = np.searchsorted(tsec, target)
    c1, c2 = np.clip(k - 1, 0, n - 1), np.clip(k, 0, n - 1)
    j = np.where(np.abs(tsec[c2] - target) < np.abs(tsec[c1] - target), c2, c1)
    ok = (j > idx) & (np.abs(tsec[j] - target) <= TOLERANCE_MIN * 60)
    return np.where(ok, j, -1)


def past_index(tsec: np.ndarray, minutes: int, tol_min: float) -> np.ndarray:
    """For each snapshot, the earlier snapshot closest to t - minutes (or -1 if none within tol_min)."""
    n = len(tsec)
    idx = np.arange(n)
    target = tsec - minutes * 60
    k = np.searchsorted(tsec, target)
    c1, c2 = np.clip(k - 1, 0, n - 1), np.clip(k, 0, n - 1)
    j = np.where(np.abs(tsec[c2] - target) < np.abs(tsec[c1] - target), c2, c1)
    ok = (j < idx) & (np.abs(tsec[j] - target) <= tol_min * 60)
    return np.where(ok, j, -1)


def add_station_history(source: pd.DataFrame, targets: list[pd.DataFrame]) -> None:
    """Give each row its station's track record, learned from `source` rows only.

    st_empty         share of the time this station was at 0
    st_empty_period  same, in this time-of-day period
    st_fail_low      when this station had 1-3, how often it had none on arrival
    All are smoothed toward the network average so stations with little history aren't extreme.
    """
    m = HISTORY_SMOOTHING
    empty = (source["count_now"] == 0).astype(float)
    prior_empty = empty.mean()
    by_st = empty.groupby(source["sidx"]).agg(["sum", "count"])
    st_empty = (by_st["sum"] + m * prior_empty) / (by_st["count"] + m)

    by_sp = empty.groupby([source["sidx"], source["period"]]).agg(["sum", "count"]).reset_index()
    by_sp["base"] = by_sp["sidx"].map(st_empty)
    by_sp["p"] = (by_sp["sum"] + m * by_sp["base"]) / (by_sp["count"] + m)
    st_empty_period = by_sp.set_index(["sidx", "period"])["p"]

    low = source[source["count_now"].between(1, 3)]
    fail = (~low["y"].astype(bool)).astype(float)
    prior_fail = fail.mean() if len(fail) else 0.0
    by_low = fail.groupby(low["sidx"]).agg(["sum", "count"])
    st_fail = (by_low["sum"] + m * prior_fail) / (by_low["count"] + m)

    for df in targets:
        df["st_empty"] = df["sidx"].map(st_empty).fillna(prior_empty).to_numpy()
        key = pd.MultiIndex.from_arrays([df["sidx"], df["period"]])
        df["st_empty_period"] = pd.Series(st_empty_period.reindex(key).to_numpy(), index=df.index) \
            .fillna(df["st_empty"])
        df["st_fail_low"] = df["sidx"].map(st_fail).fillna(prior_fail).to_numpy()


def period_of(hour: np.ndarray) -> np.ndarray:
    out = np.empty(hour.shape, dtype=object)
    for name, lo, hi in PERIODS:
        out[(hour >= lo) & (hour <= hi)] = name
    return out


def build_examples(times, wide, mode, nbr, has_coord) -> pd.DataFrame:
    count, ok = wide[mode], wide[f"{mode}_ok"]
    other = wide["dock" if mode == "bike" else "bike"]
    tsec = times.as_unit("ns").asi8 / 1e9
    local = times.tz_convert("America/Toronto")
    hour_all = (local.hour + local.minute / 60).to_numpy()
    dow_all = local.day_of_week.to_numpy()

    prev = np.arange(len(times)) - 1
    gap = np.full(len(times), np.nan)
    gap[1:] = (tsec[1:] - tsec[:-1]) / 60
    prev_ok = (prev >= 0) & (gap <= PREV_MAX_GAP_MIN)
    past30 = past_index(tsec, 30, tol_min=10)
    past60 = past_index(tsec, 60, tol_min=15)

    def change_since(Cn, past_rows):
        has = past_rows >= 0
        Cpast = np.where(has[:, None], count[np.maximum(past_rows, 0)], np.nan)
        return np.nan_to_num(Cn - Cpast), has.astype(np.float32)

    frames = []
    for h in HORIZONS:
        J = future_index(tsec, h)
        I = np.flatnonzero(J >= 0)
        J = J[I]
        Cn, Cf, Fn, Ff = count[I], count[J], ok[I], ok[J]
        P = np.where(prev_ok[I], prev[I], 0)
        Cp = np.where(prev_ok[I][:, None], count[P], np.nan)
        delta = np.nan_to_num(Cn - Cp)

        nbr_now = Cn[:, nbr]                      # (times, stations, K)
        nbr_delta = np.nansum(delta[:, nbr], axis=2)
        d30, has30 = change_since(Cn, past30[I])
        d60, has60 = change_since(Cn, past60[I])
        nbr_d30 = np.nansum(d30[:, nbr], axis=2)
        mask =(~np.isnan(Cn) & (Fn == 1) & ~np.isnan(Cf) & ~np.isnan(Ff) & has_coord[None, :])

        shape = Cn.shape
        bcast = lambda v: np.broadcast_to(np.asarray(v)[:, None], shape)[mask]
        On = other[I]
        total = Cn + On
        frames.append(pd.DataFrame({
            "h": np.float32(h),
            "count_now": Cn[mask],
            "other_now": np.nan_to_num(On)[mask],
            "fill": np.nan_to_num(Cn / np.where(total > 0, total, np.nan))[mask],
            "delta_prev": delta[mask],
            "gap_prev_min": bcast(np.where(prev_ok[I], gap[I], 0)),
            "has_prev": bcast(prev_ok[I].astype(np.float32)),
            "hour": bcast(hour_all[I]),
            "dow": bcast(dow_all[I]),
            "weekend": bcast((dow_all[I] >= 5).astype(np.float32)),
            "nbr_count": np.nansum(nbr_now, axis=2)[mask],
            "nbr_empty": (nbr_now == 0).sum(axis=2)[mask],
            "nbr_delta": nbr_delta[mask],
            "delta30": d30[mask],
            "has30": bcast(has30),
            "delta60": d60[mask],
            "has60": bcast(has60),
            "nbr_delta30": nbr_d30[mask],
            "t_issue": bcast(tsec[I]),
            "sidx": np.broadcast_to(np.arange(shape[1])[None, :], shape)[mask].astype(np.int32),
            "y": ((Cf >= 1) & (Ff == 1))[mask],
        }))
    df = pd.concat(frames, ignore_index=True)
    df["bucket"] = np.minimum(df["count_now"], MAX_BUCKET).astype(int)
    df["period"] = period_of(np.floor(df["hour"].to_numpy()))
    return df


# ------------------------------------------------------------------ baselines

def table_predict(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    """Same calibrated lookup table as build_table.py, fit on train only."""
    overall = train.groupby(["h", "bucket"])["y"].agg(k="sum", n="count")
    overall["p_all"] = overall["k"] / overall["n"]
    by_period = train.groupby(["h", "bucket", "period"])["y"].agg(pk="sum", pn="count").reset_index()
    by_period = by_period.merge(overall["p_all"].reset_index(), on=["h", "bucket"])
    by_period["p"] = (by_period["pk"] + SMOOTHING * by_period["p_all"]) / (by_period["pn"] + SMOOTHING)
    merged = test[["h", "bucket", "period"]].merge(by_period[["h", "bucket", "period", "p"]], how="left",
                                                   on=["h", "bucket", "period"])
    merged = merged.merge(overall["p_all"].reset_index(), how="left", on=["h", "bucket"])
    p = merged["p"].fillna(merged["p_all"]).to_numpy()
    persistence = (test["count_now"].to_numpy() >= 1).astype(float)
    return np.where(np.isnan(p), persistence, p)


# ------------------------------------------------------------------ scoring

def score(p: np.ndarray, y: np.ndarray) -> dict:
    go = p >= MIN_P
    return {
        "brier": float(np.mean((p - y) ** 2)),
        "go_rate": float(go.mean()),
        "false_go": float((~y[go]).mean()) if go.any() else np.nan,      # sent there, nothing usable
        "missed": float(y[~go].mean()) if (~go).any() else np.nan,       # told no, but it would have worked
    }


GROUPS = {
    "all": lambda d: np.ones(len(d), bool),
    "0 now": lambda d: d["count_now"].to_numpy() == 0,
    "1-2 now": lambda d: d["count_now"].between(1, 2).to_numpy(),
    "3+ now": lambda d: d["count_now"].to_numpy() >= 3,
}


def evaluate(test: pd.DataFrame, preds: dict, mode: str) -> list[dict]:
    rows = []
    for h in HORIZONS:
        th = test["h"].to_numpy() == h
        for gname, gfun in GROUPS.items():
            m = th & gfun(test)
            if not m.any():
                continue
            y = test["y"].to_numpy()[m]
            for model, p in preds.items():
                rows.append({"mode": mode, "h": h, "group": gname, "model": model, "n": int(m.sum()),
                             "actual_success": float(y.mean()), **score(p[m], y)})
    return rows


def print_results(rows: list[dict], mode: str) -> None:
    r = pd.DataFrame([x for x in rows if x["mode"] == mode])
    print(f"\n=== {mode.upper()} mode: held-out test period ===")
    print("Brier: lower is better. false-go: share of 'go' calls where nothing usable was there.")
    print("missed: share of 'don't go' calls where it would have worked.\n")
    for metric in ("brier", "false_go", "missed"):
        models = [m for m in MODEL_ORDER if m in set(r["model"])]
        wide = r.pivot_table(index=["h", "group"], columns="model", values=metric, sort=False)
        wide = wide[models]
        n = r[r["model"] == "forest"].set_index(["h", "group"])["n"]
        wide.insert(0, "n", n)
        fmt = "{:.4f}".format if metric == "brier" else "{:.2%}".format
        print(f"-- {metric} --")
        print(wide.to_string(formatters={c: fmt for c in models}))
        print()


def cutoff_sweep(test: pd.DataFrame, preds: dict, mode: str) -> list[dict]:
    """Go/no-go mistakes when 'go' requires p >= cutoff, for each model and cutoff."""
    rows = []
    y_all = test["y"].to_numpy()
    for h in HORIZONS:
        th = test["h"].to_numpy() == h
        for gname in ("all", "1-2 now"):
            m = th & GROUPS[gname](test)
            y = y_all[m]
            for cutoff in CUTOFFS:
                for model, p in preds.items():
                    go = p[m] >= cutoff
                    rows.append({
                        "mode": mode, "h": h, "group": gname, "cutoff": cutoff, "model": model, "n": int(m.sum()),
                        "go_rate": float(go.mean()),
                        "false_go": float((~y[go]).mean()) if go.any() else np.nan,
                        # of the cases that would have failed, how many did the model warn about?
                        "failures_caught": float((~go[~y]).mean()) if (~y).any() else np.nan,
                    })
    return rows


def print_sweep(rows: list[dict], mode: str, h: int = 15) -> None:
    r = pd.DataFrame([x for x in rows if x["mode"] == mode and x["h"] == h])
    models = [m for m in MODEL_ORDER if m in set(r["model"])]
    print(f"\n=== {mode.upper()} mode, {h} min: what changes if 'go' needs a higher chance? ===")
    print("go_rate: share of stations the app would still recommend.")
    print("false_go: of those, share with nothing usable on arrival.")
    print("failures_caught: of the stations that did fail, share the model warned about (said 'don't go').\n")
    for gname in ("all", "1-2 now"):
        for metric in ("go_rate", "false_go", "failures_caught"):
            wide = r[r["group"] == gname].pivot_table(index="cutoff", columns="model", values=metric)[models]
            print(f"-- {gname} stations: {metric} --")
            print(wide.to_string(float_format="{:.2%}".format))
            print()


def where_it_fails(test: pd.DataFrame, stations: np.ndarray, names: np.ndarray, mode: str, outdir: Path,
                   h: int = 15) -> None:
    """Which stations and hours produce the wrong 'go' calls (station shows >= 1 now, nothing on arrival)."""
    m = (test["h"].to_numpy() == h) & (test["count_now"].to_numpy() >= 1)
    d = test.loc[m, ["sidx", "hour", "y"]].copy()
    d["wrong_go"] = ~d["y"].astype(bool)
    total = int(d["wrong_go"].sum())

    st = d.groupby("sidx").agg(go_calls=("wrong_go", "size"), wrong_go=("wrong_go", "sum"))
    st["wrong_go_rate"] = st["wrong_go"] / st["go_calls"]
    st["share_of_all_wrong_go"] = st["wrong_go"] / max(total, 1)
    st.insert(0, "name", names[st.index])
    st.insert(0, "station_id", stations[st.index])
    st = st.sort_values("wrong_go", ascending=False)
    st.to_csv(outdir / f"failures_by_station_{mode}.csv", index=False)

    hr = d.assign(hour=np.floor(d["hour"]).astype(int)).groupby("hour").agg(
        go_calls=("wrong_go", "size"), wrong_go=("wrong_go", "sum"))
    hr["wrong_go_rate"] = hr["wrong_go"] / hr["go_calls"]
    hr.to_csv(outdir / f"failures_by_hour_{mode}.csv")

    cum = st["share_of_all_wrong_go"].cumsum().to_numpy()
    n_half = int(np.searchsorted(cum, 0.5)) + 1
    print(f"\n=== {mode.upper()} mode, {h} min: where do wrong 'go' calls happen? (live count >= 1, nothing on arrival) ===")
    print(f"{total:,} wrong 'go' calls across {len(st)} stations. Half of them come from just {n_half} stations "
          f"({n_half / len(st):.0%} of stations); the top 10 account for {cum[min(9, len(cum) - 1)]:.0%}.\n")
    print("Top 10 stations:")
    print(st.head(10)[["station_id", "name", "go_calls", "wrong_go", "wrong_go_rate", "share_of_all_wrong_go"]]
          .to_string(index=False, formatters={"wrong_go_rate": "{:.1%}".format,
                                              "share_of_all_wrong_go": "{:.1%}".format}))
    print("\nBy hour of day (Toronto time):")
    print(hr.to_string(formatters={"wrong_go_rate": "{:.1%}".format}))


def simulate_trips(test: pd.DataFrame, preds: dict, has_coord: np.ndarray, geo: dict, mode: str, outdir: Path,
                   n_moments: int = 400, origins_per_moment: int = 100, lam: float = 10.0,
                   cutoffs: tuple = (0.5, 0.8), seed: int = 0) -> None:
    """Replay test-period moments: a rider at a random spot near a station picks where to walk.

    Policies:
      live count     walk to the nearest station that shows >= 1 now (what the official app supports)
      <model> @c%    the app's rule: among stations with p >= c, minimise walk + lam * (1 - p).
                     If no station reaches c, the rider falls back to 'live count' (counted in no_pick).
    Walking: straight-line distance * 1.3 detour at 1.3 m/s (same as backend/app.py), up to 15 min.
    Each station is judged at the horizon its walk rounds up to (5/10/15 min). The archive does not
    always have a snapshot pair at every horizon; a missing horizon borrows the nearest one available.
    A failed trip adds the walk from the empty station to the nearest station that has one
    15 min after the start (an approximation of the recovery, capped at 30 min).
    """
    rng = np.random.default_rng(seed)
    x, y = geo["x_km"], geo["y_km"]
    S = len(x)
    models = [m for m in ("table", "forest_cal", "boost", "forest_v2_cal") if m in preds]
    df = test[["t_issue", "h", "sidx", "y", "count_now"]].copy()
    for m in models:
        df["p_" + m] = preds[m]
    groups = {k: g for k, g in df.groupby(["t_issue", "h"])}
    fallback = {5: (5, 10, 15), 10: (10, 15, 5), 15: (15, 10, 5)}
    full = sorted({t for (t, h) in groups if h in (10, 15)})
    moments = rng.choice(full, size=min(n_moments, len(full)), replace=False)
    policies = ["live count"] + [f"{m} @{round(c * 100)}%" for c in cutoffs for m in models]
    coord_idx = np.flatnonzero(has_coord)
    to_min = 1000 * 1.3 / 1.3 / 60   # km of straight line -> walking minutes

    def at_horizon(arrs: dict, hz: np.ndarray) -> np.ndarray:
        return np.select([hz == 5, hz == 10, hz == 15], [arrs[5], arrs[10], arrs[15]], default=np.nan)

    trips = []
    for t in moments:
        rawY, rawP, C = {}, {m: {} for m in models}, np.full(S, np.nan)
        avail = [h for h in HORIZONS if (t, h) in groups]
        for h in avail:
            g = groups[(t, h)]
            s = g["sidx"].to_numpy()
            rawY[h] = np.full(S, np.nan)
            rawY[h][s] = g["y"].to_numpy(dtype=float)
            C[s] = g["count_now"].to_numpy()
            for m in models:
                rawP[m][h] = np.full(S, np.nan)
                rawP[m][h][s] = g["p_" + m].to_numpy()
        src = {h: next(hh for hh in fallback[h] if hh in avail) for h in HORIZONS}
        Y = {h: rawY[src[h]] for h in HORIZONS}
        P = {m: {h: rawP[m][src[h]] for h in HORIZONS} for m in models}
        for _ in range(origins_per_moment):
            home = rng.choice(coord_idx)
            r, ang = 0.5 * np.sqrt(rng.random()), rng.random() * 2 * np.pi
            walk = np.hypot(x - (x[home] + r * np.cos(ang)), y - (y[home] + r * np.sin(ang))) * to_min
            walk[~has_coord] = np.inf
            hz = np.where(walk <= 5, 5, np.where(walk <= 10, 10, 15))
            arrive_ok = at_horizon(Y, hz)
            usable = (walk <= 15) & ~np.isnan(arrive_ok)
            if not usable.any():
                continue

            live = usable & (C >= 1)
            nearest_live = np.flatnonzero(live)[np.argmin(walk[live])] if live.any() else None
            picks = {"live count": (nearest_live, False)}
            for m in models:
                p = at_horizon(P[m], hz)
                for c in cutoffs:
                    elig = usable & (p >= c)
                    if elig.any():
                        idx = np.flatnonzero(elig)
                        picks[f"{m} @{round(c * 100)}%"] = (idx[np.argmin(walk[idx] + lam * (1 - p[idx]))], False)
                    else:
                        picks[f"{m} @{round(c * 100)}%"] = (nearest_live, True)   # no pick: rider goes to nearest
            hard = nearest_live is not None and C[nearest_live] <= 2

            for policy, (s, no_pick) in picks.items():
                if s is None:
                    trips.append({"policy": policy, "hard": hard, "picked": False, "no_pick": True})
                    continue
                ok = bool(arrive_ok[s] == 1)
                extra = 0.0
                if not ok:
                    d = np.hypot(x - x[s], y - y[s]) * to_min
                    d[(Y[15] != 1) | ~has_coord] = np.inf
                    d[s] = np.inf
                    extra = float(min(d.min(), 30.0))
                trips.append({"policy": policy, "hard": hard, "picked": True, "no_pick": no_pick, "success": ok,
                              "walk": float(walk[s]), "extra": extra, "changed_pick": s != nearest_live})

    t = pd.DataFrame(trips)
    t.to_csv(outdir / f"trip_replay_{mode}.csv", index=False)
    order = policies

    def summarise(sub: pd.DataFrame) -> pd.DataFrame:
        rows = []
        for policy in order:
            g = sub[sub["policy"] == policy]
            pk = g[g["picked"]]
            rows.append({
                "policy": policy,
                "trips": len(g),
                "no_pick": g["no_pick"].astype(bool).mean() if len(g) else np.nan,
                "failed": 1 - pk["success"].astype(bool).mean() if len(pk) else np.nan,
                "walk_min": pk["walk"].mean() if len(pk) else np.nan,
                "total_min": (pk["walk"] + pk["extra"]).mean() if len(pk) else np.nan,
                "lost_min_per_100": 100 * pk["extra"].mean() if len(pk) else np.nan,
                "differs_from_live": pk["changed_pick"].astype(bool).mean() if len(pk) else np.nan,
            })
        return pd.DataFrame(rows)

    fmt = {"no_pick": "{:.1%}".format, "failed": "{:.2%}".format, "walk_min": "{:.2f}".format,
           "total_min": "{:.2f}".format, "lost_min_per_100": "{:.1f}".format, "differs_from_live": "{:.1%}".format}
    print(f"\n=== {mode.upper()} mode: replayed trips ({len(moments)} test moments x {origins_per_moment} riders, "
          f"lambda = {lam:g} min) ===")
    print("failed: share of trips that found nothing usable on arrival.  walk_min: walk to the chosen station.")
    print("total_min: walk plus the extra walk after a failure.  lost_min_per_100: failure minutes per 100 trips.")
    print(f"no_pick: no station reached the cutoff, so the rider fell back to the nearest one showing a {mode}.")
    print(f"differs_from_live: went to a different station than the nearest one showing a {mode}.\n")
    for label, sub in (("All trips", t), (f"Hard trips: nearest station showing a {mode} has only 1-2", t[t["hard"]])):
        print(f"-- {label} --")
        print(summarise(sub).to_string(index=False, formatters=fmt))
        print()
    pd.concat([summarise(t).assign(subset="all"), summarise(t[t["hard"]]).assign(subset="hard")]) \
        .to_csv(outdir / f"trip_replay_summary_{mode}.csv", index=False)


def reliability_plot(test_by_mode: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, len(test_by_mode), figsize=(5.5 * len(test_by_mode), 5), squeeze=False)
    bins = np.linspace(0, 1, 11)
    for ax, (mode, (test, preds)) in zip(axes[0], test_by_mode.items()):
        m = test["h"].to_numpy() == 15
        y = test["y"].to_numpy()[m].astype(float)
        ax.plot([0, 1], [0, 1], color="#999", lw=1, ls="--", label="perfectly calibrated")
        for name, color in (("table", "#2a6fdb"), ("forest", "#e07b00"), ("forest_cal", "#1a9e5c"),
                            ("boost", "#9b4dca"), ("forest_v2_cal", "#d62728")):
            if name not in preds:
                continue
            p = preds[name][m]
            idx = np.clip(np.digitize(p, bins) - 1, 0, len(bins) - 2)
            xs, ys = [], []
            for b in range(len(bins) - 1):
                sel = idx == b
                if sel.sum() >= 200:
                    xs.append(p[sel].mean())
                    ys.append(y[sel].mean())
            ax.plot(xs, ys, marker="o", color=color, label=name)
        ax.set_title(f"{mode}: 15-min forecasts (test period)")
        ax.set_xlabel("predicted chance of a usable " + mode)
        ax.set_ylabel("how often it actually happened")
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.legend(loc="upper left", frameon=False)
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    print(f"Wrote {path}")


# ------------------------------------------------------------------ main

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, default=ROOT / "data" / "external" / "archive_range.csv")
    parser.add_argument("--stations", type=Path, default=ROOT / "data" / "live" / "stations.csv")
    parser.add_argument("--outdir", type=Path, default=ROOT / "results")
    parser.add_argument("--train-rows", type=int, default=600_000, help="random sample of training rows")
    parser.add_argument("--trees", type=int, default=150)
    args = parser.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)

    print(f"Loading {args.input} ...")
    times, stations, wide = load_wide(args.input)
    nbr, has_coord, geo = nearest_neighbors(stations, args.stations)
    print(f"{len(times)} snapshots, {len(stations)} stations ({has_coord.sum()} with coordinates), "
          f"{times[0]} -> {times[-1]}")
    cutoff = times[0] + (times[-1] - times[0]) * (1 - HOLDOUT_FRACTION)
    print(f"Train: before {cutoff:%Y-%m-%d %H:%M} UTC   Test: after it")

    all_rows, sweep_rows, importances, importances_v2, for_plot = [], [], [], [], {}
    for mode in ("bike", "dock"):
        df = build_examples(times, wide, mode, nbr, has_coord)
        is_train = df["t_issue"].to_numpy() < cutoff.timestamp()
        train, test = df[is_train], df[~is_train].reset_index(drop=True)
        print(f"\n[{mode}] {len(train):,} training examples, {len(test):,} test examples")

        # The models learn from the earlier 85% of the training period; the last 15% is
        # used only to calibrate the forest, so calibration never sees the test days.
        t_train = train["t_issue"].to_numpy()
        calib_cut = t_train.min() + (t_train.max() - t_train.min()) * (1 - CALIB_FRACTION)
        fit_part, calib_part = train[t_train < calib_cut], train[t_train >= calib_cut]
        sample = fit_part.sample(min(args.train_rows, len(fit_part)), random_state=0)
        # Station history for v2 comes from training-period rows the forest does NOT train on,
        # so the model can't just memorise its own answers. Test days are never used.
        sample, calib_part, test = sample.copy(), calib_part.copy(), test.copy()
        add_station_history(fit_part.drop(sample.index), [sample, calib_part, test])

        forest = RandomForestClassifier(n_estimators=args.trees, min_samples_leaf=50, max_features="sqrt",
                                        n_jobs=-1, random_state=0)
        print(f"[{mode}] training random forest on {len(sample):,} rows ...")
        forest.fit(sample[FEATURES], sample["y"])

        print(f"[{mode}] calibrating the forest on {len(calib_part):,} later training rows ...")
        calibrator = IsotonicRegression(y_min=0, y_max=1, out_of_bounds="clip")
        calibrator.fit(forest.predict_proba(calib_part[FEATURES])[:, 1], calib_part["y"].astype(float))

        print(f"[{mode}] training gradient boosting on the same rows ...")
        boost = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.1, min_samples_leaf=50,
                                               early_stopping=False, random_state=0)
        boost.fit(sample[FEATURES], sample["y"])

        print(f"[{mode}] training random forest v2 (adds 30/60-min trends and station history) ...")
        forest_v2 = RandomForestClassifier(n_estimators=args.trees, min_samples_leaf=50, max_features="sqrt",
                                           n_jobs=-1, random_state=0)
        forest_v2.fit(sample[FEATURES_V2], sample["y"])
        calibrator_v2 = IsotonicRegression(y_min=0, y_max=1, out_of_bounds="clip")
        calibrator_v2.fit(forest_v2.predict_proba(calib_part[FEATURES_V2])[:, 1], calib_part["y"].astype(float))

        p_forest = forest.predict_proba(test[FEATURES])[:, 1]
        preds = {
            "persistence": (test["count_now"].to_numpy() >= 1).astype(float),
            "table": table_predict(train, test),
            "forest": p_forest,
            "forest_cal": calibrator.predict(p_forest),
            "boost": boost.predict_proba(test[FEATURES])[:, 1],
            "forest_v2_cal": calibrator_v2.predict(forest_v2.predict_proba(test[FEATURES_V2])[:, 1]),
        }
        rows = evaluate(test, preds, mode)
        all_rows += rows
        print_results(rows, mode)
        sweep = cutoff_sweep(test, preds, mode)
        sweep_rows += sweep
        print_sweep(sweep, mode)
        where_it_fails(test, stations, geo["names"], mode, args.outdir)
        simulate_trips(test, preds, has_coord, geo, mode, args.outdir)
        importances += [{"mode": mode, "feature": f, "importance": v}
                        for f, v in zip(FEATURES, forest.feature_importances_)]
        importances_v2 += [{"mode": mode, "feature": f, "importance": v}
                           for f, v in zip(FEATURES_V2, forest_v2.feature_importances_)]
        for_plot[mode] = (test, preds)

    pd.DataFrame(all_rows).to_csv(args.outdir / "model_results.csv", index=False)
    pd.DataFrame(sweep_rows).to_csv(args.outdir / "cutoff_sweep.csv", index=False)
    print(f"Wrote {args.outdir / 'cutoff_sweep.csv'}")
    imp = pd.DataFrame(importances).pivot(index="feature", columns="mode", values="importance")
    imp = imp.sort_values("bike", ascending=False)
    imp.to_csv(args.outdir / "feature_importance.csv")
    print("Feature importance (share of the forest's splits):")
    print(imp.to_string(float_format="{:.3f}".format))
    imp2 = pd.DataFrame(importances_v2).pivot(index="feature", columns="mode", values="importance")
    imp2 = imp2.sort_values("bike", ascending=False)
    imp2.to_csv(args.outdir / "feature_importance_v2.csv")
    print("\nFeature importance, forest v2 (with trends and station history):")
    print(imp2.to_string(float_format="{:.3f}".format))
    print(f"\nWrote {args.outdir / 'model_results.csv'}, {args.outdir / 'feature_importance.csv'} "
          f"and {args.outdir / 'feature_importance_v2.csv'}")
    reliability_plot(for_plot, args.outdir / "reliability_15min.png")


if __name__ == "__main__":
    main()
