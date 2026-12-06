"""FastAPI app — read-only API serving current PSI + forecasts to the frontend.

Deployed as a Vercel Python function (see api/index.py). The hourly fetch → retrain →
forecast cycle runs separately (GitHub Actions → scripts/run_pipeline.py) and writes to
the same database, so this process never trains models.
"""
from datetime import datetime, timedelta
from typing import Optional

from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.utils.database import engine

app = FastAPI(title="Haze SG API", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)

# Data changes at most hourly; let Vercel's edge cache absorb traffic.
CACHE_HEADER = "public, s-maxage=300, stale-while-revalidate=600"


@app.middleware("http")
async def _cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/") and response.status_code == 200:
        response.headers["Cache-Control"] = CACHE_HEADER
    return response


@app.exception_handler(DBAPIError)
async def _db_unavailable(request: Request, exc: DBAPIError):
    return JSONResponse(status_code=503, content={"detail": "database unavailable"},
                        headers={"Cache-Control": "no-store"})


@app.get("/health")
def health():
    return {"status": "ok", "time": datetime.utcnow().isoformat()}


@app.get("/api/v1/status")
def status():
    """Freshness of the stored data — lets the UI (and monitoring) flag a stalled pipeline."""
    with engine.begin() as conn:
        last_psi = conn.execute(text("SELECT MAX(timestamp) FROM psi_readings")).scalar()
        last_fc = conn.execute(text("SELECT MAX(issued_at) FROM forecasts")).scalar()
    now = datetime.utcnow()

    def age(t) -> Optional[float]:
        if t is None:
            return None
        if isinstance(t, str):  # SQLite returns aggregates as text
            t = datetime.fromisoformat(t)
        return round((now - t).total_seconds() / 3600, 1)

    psi_age, fc_age = age(last_psi), age(last_fc)
    return {
        "now": now,
        "last_psi_reading": last_psi,
        "last_forecast_issued": last_fc,
        "psi_age_hours": psi_age,
        "forecast_age_hours": fc_age,
        "stale": psi_age is None or fc_age is None or psi_age > 3 or fc_age > 3,
    }


def _band(psi: Optional[float]) -> str:
    if psi is None:
        return "unknown"
    if psi <= 50: return "Good"
    if psi <= 100: return "Moderate"
    if psi <= 200: return "Unhealthy"
    if psi <= 300: return "Very Unhealthy"
    return "Hazardous"


@app.get("/api/v1/psi/current")
def current_psi():
    """Latest PSI reading per region + national average."""
    with engine.begin() as conn:
        rows = conn.execute(text("""
            SELECT region, psi_24h, pm25_1h, timestamp
            FROM psi_readings
            WHERE timestamp = (SELECT MAX(timestamp) FROM psi_readings)
              AND region != 'national'
        """)).mappings().all()
    if not rows:
        return {"timestamp": None, "regions": {}, "national": None}

    regions = {r["region"]: {"psi_24h": r["psi_24h"], "pm25_1h": r["pm25_1h"]} for r in rows}
    psi_vals = [r["psi_24h"] for r in rows if r["psi_24h"] is not None]
    national = sum(psi_vals) / len(psi_vals) if psi_vals else None
    return {
        "timestamp": rows[0]["timestamp"],
        "regions": regions,
        "national": {"psi_24h": national, "band": _band(national)},
    }


PRIMARY_MODEL = "gbm_direct"   # see backend/models/gbm_model.py; arimax_fire runs alongside


@app.get("/api/v1/forecast")
def latest_forecast(hours: int = Query(72, ge=1, le=168),
                    region: str = Query("national"),
                    model: str = Query(PRIMARY_MODEL)):
    """Most recent forecast series from `model` (falls back to the latest of any model,
    so the site keeps working if the primary model ever fails to issue)."""
    with engine.begin() as conn:
        latest = conn.execute(text("""
            SELECT issued_at, model_name FROM forecasts WHERE region = :r
            ORDER BY CASE WHEN model_name = :m THEN 0 ELSE 1 END, issued_at DESC
            LIMIT 1
        """), {"r": region, "m": model}).first()
        if latest is None:
            return {"issued_at": None, "forecasts": []}
        last_issued, model_used = latest
        rows = conn.execute(text("""
            SELECT target_timestamp, psi_forecast, ci_lower, ci_upper
            FROM forecasts
            WHERE issued_at = :issued AND region = :r AND model_name = :m
            ORDER BY target_timestamp
            LIMIT :limit
        """), {"issued": last_issued, "r": region, "m": model_used,
               "limit": hours}).mappings().all()

    return {
        "issued_at": last_issued,
        "region": region,
        "model": model_used,
        "forecasts": [
            {
                "timestamp": r["target_timestamp"],
                "psi": round(r["psi_forecast"], 1),
                "ci_lower": round(r["ci_lower"], 1),
                "ci_upper": round(r["ci_upper"], 1),
                "band": _band(r["psi_forecast"]),
            } for r in rows
        ],
    }


@app.get("/api/v1/history")
def history(hours: int = Query(72, ge=1, le=720), region: str = Query("national")):
    """Historical PSI series for charting (national = avg across regions)."""
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    with engine.begin() as conn:
        if region == "national":
            rows = conn.execute(text("""
                SELECT timestamp, AVG(psi_24h) AS psi
                FROM psi_readings
                WHERE timestamp >= :cutoff AND region != 'national'
                GROUP BY timestamp
                ORDER BY timestamp
            """), {"cutoff": cutoff}).mappings().all()
        else:
            rows = conn.execute(text("""
                SELECT timestamp, psi_24h AS psi
                FROM psi_readings
                WHERE timestamp >= :cutoff AND region = :r
                ORDER BY timestamp
            """), {"cutoff": cutoff, "r": region}).mappings().all()
    return {
        "region": region,
        "series": [{"timestamp": r["timestamp"], "psi": r["psi"]} for r in rows],
    }


@app.get("/api/v1/fires/daily")
def fires_daily(days: int = Query(30, ge=1, le=3650)):
    """Observed daily fire activity (VIIRS) per source region."""
    cutoff = datetime.utcnow() - timedelta(days=days)
    with engine.begin() as conn:
        rows = conn.execute(text("""
            SELECT date, region, hotspot_count, total_frp
            FROM fire_region_daily
            WHERE date >= :cutoff
            ORDER BY date, region
        """), {"cutoff": cutoff}).mappings().all()
    return {"series": [dict(r) for r in rows]}


@app.get("/api/v1/fires/forecast")
def fires_forecast():
    """Latest 7-day fire-activity (FRP) forecast per key source region."""
    with engine.begin() as conn:
        last_issued = conn.execute(text("SELECT MAX(issued_at) FROM fire_forecasts")).scalar()
        if last_issued is None:
            return {"issued_at": None, "forecasts": []}
        rows = conn.execute(text("""
            SELECT date, region, frp_forecast, ci_lower, ci_upper
            FROM fire_forecasts WHERE issued_at = :issued
            ORDER BY region, date
        """), {"issued": last_issued}).mappings().all()
    return {"issued_at": last_issued, "forecasts": [dict(r) for r in rows]}


@app.get("/api/v1/fires/hotspots")
def fire_hotspots(hours: int = Query(48, ge=1, le=720)):
    """Recent individual detections for the map overlay."""
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    with engine.begin() as conn:
        rows = conn.execute(text("""
            SELECT acq_datetime, latitude, longitude, frp, region
            FROM fire_hotspots WHERE acq_datetime >= :cutoff
        """), {"cutoff": cutoff}).mappings().all()
    return {"hotspots": [dict(r) for r in rows]}
