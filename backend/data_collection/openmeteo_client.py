"""Open-Meteo client — historical & forecast wind, rain, temperature for Singapore."""
import httpx
import pandas as pd

SG_LAT = 1.3521
SG_LON = 103.8198
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
TIMEOUT = 30


async def fetch_forecast(days: int = 7) -> dict:
    params = {
        "latitude": SG_LAT,
        "longitude": SG_LON,
        "hourly": "windspeed_10m,winddirection_10m,precipitation,temperature_2m,relativehumidity_2m",
        "forecast_days": days,
        "timezone": "Asia/Singapore",
    }
    async with httpx.AsyncClient() as client:
        r = await client.get(FORECAST_URL, params=params, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()


async def fetch_archive(start_date: str, end_date: str) -> dict:
    """start_date and end_date in 'YYYY-MM-DD' format."""
    params = {
        "latitude": SG_LAT,
        "longitude": SG_LON,
        "hourly": "windspeed_10m,winddirection_10m,precipitation,temperature_2m,relativehumidity_2m",
        "start_date": start_date,
        "end_date": end_date,
        "timezone": "Asia/Singapore",
    }
    async with httpx.AsyncClient() as client:
        r = await client.get(ARCHIVE_URL, params=params, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()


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
