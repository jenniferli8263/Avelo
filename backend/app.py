"""Phase 2 (the app): FastAPI backend that recommends Bike Share Toronto stations.

For each request it:
  1. fetches live station data from the public GBFS feed (cached briefly),
  2. keeps the nearest stations within a 15-minute walk,
  3. looks up the chance of a usable bike/dock on arrival in forecast_table.json,
  4. drops stations below the 50% floor and ranks the rest by
     cost = walk minutes + lambda * (1 - p).

Run (from the repo root):
    uvicorn backend.app:app --reload
Then open:
    http://127.0.0.1:8000/recommend               (defaults to Union Station)
    http://127.0.0.1:8000/recommend?lat=43.6629&lon=-79.3957&mode=dock
    http://127.0.0.1:8000/docs                    (interactive API page)
"""

from __future__ import annotations

import json
import math
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

GBFS = "https://toronto.publicbikesystem.net/customer/gbfs/v3.0/"
STATUS_TTL_S = 60          # reuse live counts for up to a minute
INFO_TTL_S = 6 * 3600      # station names/locations rarely change
WALK_SPEED_M_S = 1.3
DETOUR = 1.3               # street grid: walking distance ~30% longer than a straight line
MAX_WALK_MIN = 15          # forecasts only go out to 15 minutes
MAX_CANDIDATES = 12
MIN_P = 0.5                # the app never recommends a station below this
STALE_AFTER_S = 12 * 60    # older station reports get no forecast
UNION_STATION = (43.6453, -79.3806)

TABLE_PATH = Path(__file__).with_name("forecast_table.json")
MODEL = json.loads(TABLE_PATH.read_text(encoding="utf-8"))
TABLE = MODEL["table"]
HORIZONS = MODEL["horizons_min"]
MAX_BUCKET = MODEL["max_bucket"]
PERIODS = MODEL["periods"]

try:
    from zoneinfo import ZoneInfo

    TORONTO = ZoneInfo("America/Toronto")
except Exception:  # Windows without tzdata: fall back to EST
    TORONTO = timezone(timedelta(hours=-5))

app = FastAPI(title="Avelo API", version="0.1")
app.add_middleware(  # lets the frontend dev server call this API
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------- live data

_cache: dict[str, tuple[float, list[dict]]] = {}
_cache_lock = threading.Lock()


def fetch_stations(feed: str, ttl_s: int) -> list[dict]:
    with _cache_lock:
        hit = _cache.get(feed)
        if hit and time.time() - hit[0] < ttl_s:
            return hit[1]
    request = urllib.request.Request(GBFS + feed, headers={"User-Agent": "Avelo-MVP/0.1"})
    with urllib.request.urlopen(request, timeout=15) as response:
        stations = json.load(response)["data"]["stations"]
    with _cache_lock:
        _cache[feed] = (time.time(), stations)
    return stations


def station_name(info: dict) -> str:
    name = info.get("name")
    if isinstance(name, list):  # GBFS v3: [{"text": ..., "language": ...}, ...]
        english = next((n for n in name if n.get("language") == "en"), name[0] if name else {})
        return english.get("text", info["station_id"])
    return name or info["station_id"]


def parse_time(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


# ---------------------------------------------------------------- forecasting

def distance_m(lat1, lon1, lat2, lon2) -> float:
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def period_now(now: datetime) -> str:
    hour = now.astimezone(TORONTO).hour
    return next(name for name, (lo, hi) in PERIODS.items() if lo <= hour <= hi)


def forecast(mode: str, horizon: int, count: int, period: str) -> float | None:
    entry = TABLE.get(mode, {}).get(str(horizon), {}).get(str(min(count, MAX_BUCKET)))
    if entry is None:
        return None
    return entry["by_period"].get(period, entry)["p"]


def round_up_horizon(minutes: float) -> int | None:
    return next((h for h in HORIZONS if minutes <= h), None)


# ---------------------------------------------------------------- API

@app.get("/health")
def health():
    return {"ok": True, "model_version": MODEL["model_version"], "data_range_utc": MODEL["data_range_utc"]}


@app.get("/recommend")
def recommend(
    lat: float = Query(UNION_STATION[0], description="your latitude"),
    lon: float = Query(UNION_STATION[1], description="your longitude"),
    mode: Literal["bike", "dock"] = Query("bike", description="find a bike, or find a dock"),
    lambda_min: float = Query(10, ge=0, le=60, description="minutes a failed trip costs you (5 fastest, 10 balanced, 20 most reliable)"),
):
    now = datetime.now(timezone.utc)
    period = period_now(now)
    info = {s["station_id"]: s for s in fetch_stations("station_information.json", INFO_TTL_S)}
    status = {s["station_id"]: s for s in fetch_stations("station_status.json", STATUS_TTL_S)}

    nearby = []
    for sid, st in info.items():
        walk_min = distance_m(lat, lon, st["lat"], st["lon"]) * DETOUR / WALK_SPEED_M_S / 60
        if walk_min <= MAX_WALK_MIN and sid in status:
            nearby.append((walk_min, sid))
    nearby.sort()

    results = []
    for walk_min, sid in nearby[:MAX_CANDIDATES]:
        st, live = info[sid], status[sid]
        count = live.get("num_vehicles_available", live.get("num_bikes_available")) if mode == "bike" else live.get("num_docks_available")
        allowed = live.get("is_installed", False) and (live.get("is_renting") if mode == "bike" else live.get("is_returning"))
        reported = parse_time(live.get("last_reported"))
        data_age_s = (now - reported).total_seconds() if reported else None

        p = horizon = cost = None
        if not allowed or count is None:
            state = "not_available"
        elif data_age_s is None or data_age_s > STALE_AFTER_S:
            state = "stale"   # show the live count only, no forecast
        else:
            # Arrival time counts from when the data was reported; capped at the
            # longest horizon so a 14-min walk on 2-min-old data still gets one.
            horizon = round_up_horizon(min(walk_min + data_age_s / 60, HORIZONS[-1]))
            p = forecast(mode, horizon, count, period) if horizon else None
            if p is None:
                state = "no_forecast"
            elif p < MIN_P:
                state = "unlikely"
            else:
                state = "ok"
                cost = walk_min + lambda_min * (1 - p)

        results.append({
            "station_id": sid,
            "name": station_name(st),
            "lat": st["lat"],
            "lon": st["lon"],
            "walk_min": round(walk_min, 1),
            "count_now": count,
            "state": state,
            # Fields below follow the MP2 forecast contract
            "mode": "pickup" if mode == "bike" else "return",
            "issued_at": now.isoformat(timespec="seconds"),
            "target_at": (now + timedelta(minutes=walk_min)).isoformat(timespec="seconds"),
            "horizon_min": horizon,
            "data_age_s": None if data_age_s is None else round(data_age_s),
            "p_success": None if p is None else round(p, 3),
            "cost": None if cost is None else round(cost, 2),
            "forecast_source": MODEL["model"],
            "model_version": MODEL["model_version"],
        })

    ranked = sorted((r for r in results if r["state"] == "ok"), key=lambda r: r["cost"])
    others = sorted((r for r in results if r["state"] != "ok"), key=lambda r: r["walk_min"])
    best = ranked[0] if ranked else None
    nearest = min(results, key=lambda r: r["walk_min"]) if results else None

    reason = None
    if best and nearest and best["station_id"] != nearest["station_id"]:
        extra = best["walk_min"] - nearest["walk_min"]
        reason = f"{extra:.0f} min longer walk than the nearest station, but more likely to have a {mode}"
    elif best:
        reason = f"Nearest station, and likely to have a {mode}"

    return {
        "issued_at": now.isoformat(timespec="seconds"),
        "location": {"lat": lat, "lon": lon},
        "mode": mode,
        "lambda_min": lambda_min,
        "period": period,
        "model": {"source": MODEL["model"], "version": MODEL["model_version"], "trained_on_utc": MODEL["data_range_utc"]},
        "best": best,
        "reason": reason if best else "No nearby station is likely enough to have a " + mode,
        "stations": ranked + others,
    }
