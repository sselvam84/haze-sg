"""Open-Meteo client — Singapore hourly weather + daily weather at fire source regions.

All hourly timestamps are requested in UTC so they line up with NEA PSI readings
(which are stored as naive UTC). Daily region weather uses UTC days to match the
FIRMS daily aggregation.
"""
import asyncio

import httpx
import pandas as pd

from backend.data_collection.fire_regions import REGIONS

SG_LAT = 1.3521
SG_LON = 103.8198
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
TIMEOUT = 120
HOURLY_VARS = "windspeed_10m,winddirection_10m,precipitation,temperature_2m,relativehumidity_2m"
DAILY_VARS = "precipitation_sum,temperature_2m_max,relative_humidity_2m_mean"


async def _get(url: str, params: dict, retries: int = 5):
    """GET with retry/backoff — the archive API intermittently times out on connect and
    returns 429 when the per-minute quota (weighted by request size) is hit."""
    async with httpx.AsyncClient() as client:
        for attempt in range(retries):
            try:
                r = await client.get(url, params=params, timeout=TIMEOUT)
                if r.status_code == 429:
                    raise httpx.HTTPStatusError("rate limited", request=r.request, response=r)
                r.raise_for_status()
                return r.json()
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                if attempt == retries - 1:
                    raise
                wait = 65 if isinstance(e, httpx.HTTPStatusError) else 5 * (attempt + 1)
                await asyncio.sleep(wait)


async def fetch_forecast(days: int = 7, past_days: int = 3) -> dict:
    return await _get(FORECAST_URL, {
        "latitude": SG_LAT, "longitude": SG_LON, "hourly": HOURLY_VARS,
        "forecast_days": days, "past_days": past_days, "timezone": "UTC",
    })


async def fetch_archive(start_date: str, end_date: str) -> dict:
    """start_date and end_date in 'YYYY-MM-DD' format."""
    return await _get(ARCHIVE_URL, {
        "latitude": SG_LAT, "longitude": SG_LON, "hourly": HOURLY_VARS,
        "start_date": start_date, "end_date": end_date, "timezone": "UTC",
    })


def parse_hourly(payload: dict) -> pd.DataFrame:
    hourly = payload.get("hourly", {})
    df = pd.DataFrame({
        "timestamp": pd.to_datetime(hourly.get("time", [])),
        "wind_speed": hourly.get("windspeed_10m", []),       # km/h from Open-Meteo
        "wind_direction": hourly.get("winddirection_10m", []),
        "rainfall_mm": hourly.get("precipitation", []),
        "temperature_c": hourly.get("temperature_2m", []),
        "humidity_pct": hourly.get("relativehumidity_2m", []),
    })
    # Convert km/h -> m/s to match met convention
    df["wind_speed"] = df["wind_speed"] / 3.6
    return df


def _region_params() -> dict:
    names = list(REGIONS)
    return {
        "latitude": ",".join(str(REGIONS[n][0]) for n in names),
        "longitude": ",".join(str(REGIONS[n][1]) for n in names),
        "daily": DAILY_VARS,
        "timezone": "UTC",
    }


async def fetch_region_daily_archive(start_date: str, end_date: str) -> list[dict]:
    """One payload per region (same order as REGIONS)."""
    return await _get(ARCHIVE_URL, {**_region_params(), "start_date": start_date, "end_date": end_date})


async def fetch_region_daily_forecast(days: int = 16, past_days: int = 7) -> list[dict]:
    return await _get(FORECAST_URL, {**_region_params(), "forecast_days": days, "past_days": past_days})


def parse_region_daily(payloads: list[dict] | dict) -> pd.DataFrame:
    if isinstance(payloads, dict):
        payloads = [payloads]
    frames = []
    for name, p in zip(REGIONS, payloads):
        d = p.get("daily", {})
        frames.append(pd.DataFrame({
            "date": pd.to_datetime(d.get("time", [])),
            "region": name,
            "precip_mm": d.get("precipitation_sum", []),
            "tmax_c": d.get("temperature_2m_max", []),
            "rh_mean": d.get("relative_humidity_2m_mean", []),
        }))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
