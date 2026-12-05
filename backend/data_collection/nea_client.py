"""Client for NEA / data.gov.sg environment APIs — PSI, PM2.5, rainfall, wind."""
import httpx
import pandas as pd
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

BASE_URL = "https://api.data.gov.sg/v1/environment"
TIMEOUT = 15


async def _get(path: str, params: Optional[dict] = None) -> dict:
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{BASE_URL}{path}", params=params or {}, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()


async def fetch_psi(date_time: Optional[datetime] = None) -> dict:
    params = {}
    if date_time:
        params["date_time"] = date_time.strftime("%Y-%m-%dT%H:%M:%S")
    return await _get("/psi", params)


async def fetch_psi_day(day: str) -> dict:
    """All hourly PSI readings for one SGT calendar day ('YYYY-MM-DD').
    History available from 2016-02-07."""
    return await _get("/psi", {"date": day})


async def fetch_pm25(date_time: Optional[datetime] = None) -> dict:
    params = {}
    if date_time:
        params["date_time"] = date_time.strftime("%Y-%m-%dT%H:%M:%S")
    return await _get("/pm25", params)


async def fetch_rainfall(date: Optional[str] = None) -> dict:
    params = {}
    if date:
        params["date"] = date
    return await _get("/rainfall", params)


async def fetch_wind_speed(date: Optional[str] = None) -> dict:
    params = {}
    if date:
        params["date"] = date
    return await _get("/wind-speed", params)


async def fetch_wind_direction(date: Optional[str] = None) -> dict:
    params = {}
    if date:
        params["date"] = date
    return await _get("/wind-direction", params)


def parse_psi(payload: dict) -> pd.DataFrame:
    """Flatten NEA /psi payload into long-format DataFrame.

    Returns columns: timestamp, region, psi_24h, pm25_1h, pm10_1h
    """
    rows: List[Dict[str, Any]] = []
    for item in payload.get("items", []):
        ts = pd.to_datetime(item["timestamp"]).tz_convert(None)
        readings = item.get("readings", {})
        psi_by_region = readings.get("psi_twenty_four_hourly", {})
        pm25_by_region = readings.get("pm25_one_hourly", {})
        pm10_by_region = readings.get("pm10_one_hourly", {})
        for region in psi_by_region.keys():
            rows.append({
                "timestamp": ts,
                "region": region,
                "psi_24h": psi_by_region.get(region),
                "pm25_1h": pm25_by_region.get(region),
                "pm10_1h": pm10_by_region.get(region),
            })
    return pd.DataFrame(rows)


def parse_rainfall(payload: dict) -> pd.DataFrame:
    """Return long-format rainfall per station over the day."""
    rows = []
    for item in payload.get("items", []):
        ts = pd.to_datetime(item["timestamp"]).tz_convert(None)
        for r in item.get("readings", []):
            rows.append({
                "timestamp": ts,
                "station_id": r["station_id"],
                "rainfall_mm": r["value"],
            })
    return pd.DataFrame(rows)


def parse_wind_speed(payload: dict) -> pd.DataFrame:
    rows = []
    for item in payload.get("items", []):
        ts = pd.to_datetime(item["timestamp"]).tz_convert(None)
        for r in item.get("readings", []):
            rows.append({
                "timestamp": ts,
                "station_id": r["station_id"],
                "wind_speed_knots": r["value"],
            })
    return pd.DataFrame(rows)


def parse_wind_direction(payload: dict) -> pd.DataFrame:
    rows = []
    for item in payload.get("items", []):
        ts = pd.to_datetime(item["timestamp"]).tz_convert(None)
        for r in item.get("readings", []):
            rows.append({
                "timestamp": ts,
                "station_id": r["station_id"],
                "wind_direction_deg": r["value"],
            })
    return pd.DataFrame(rows)
