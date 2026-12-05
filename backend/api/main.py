"""FastAPI app — serves current PSI + forecast to the frontend."""
import asyncio
import os
from datetime import datetime, timedelta
from typing import Optional

import pandas as pd
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from backend.utils.database import engine, init_db

app = FastAPI(title="Haze SG API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def _startup():
    init_db()
    # Single-service deploys (Railway) run the hourly retrain inside the API process.
    if os.getenv("RUN_SCHEDULER") == "1":
        from backend.scheduler import hourly_cycle, start_scheduler
        app.state.scheduler = start_scheduler()
        asyncio.create_task(hourly_cycle())   # warm start: forecast immediately


@app.get("/health")
def health():
    return {"status": "ok", "time": datetime.utcnow().isoformat()}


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


@app.get("/api/v1/forecast")
def latest_forecast(hours: int = Query(72, ge=1, le=168),
                    region: str = Query("national")):
    """Return the most recent forecast series for the given horizon."""
    with engine.begin() as conn:
        last_issued = conn.execute(text(
            "SELECT MAX(issued_at) FROM forecasts WHERE region = :r"
        ), {"r": region}).scalar()
        if last_issued is None:
            return {"issued_at": None, "forecasts": []}
        rows = conn.execute(text("""
            SELECT target_timestamp, psi_forecast, ci_lower, ci_upper
            FROM forecasts
            WHERE issued_at = :issued AND region = :r
            ORDER BY target_timestamp
            LIMIT :limit
        """), {"issued": last_issued, "r": region, "limit": hours}).mappings().all()

    return {
        "issued_at": last_issued,
        "region": region,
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
