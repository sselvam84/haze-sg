"""Open-Meteo client — historical & forecast wind/rain for Singapore."""
import httpx

SG_LAT = 1.3521
SG_LON = 103.8198
BASE_URL = "https://api.open-meteo.com/v1"


async def fetch_forecast_wind_rain(days: int = 7) -> dict:
    params = {
        "latitude": SG_LAT,
        "longitude": SG_LON,
        "hourly": "windspeed_10m,winddirection_10m,precipitation",
        "forecast_days": days,
        "timezone": "Asia/Singapore",
    }
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{BASE_URL}/forecast", params=params, timeout=15)
        r.raise_for_status()
        return r.json()


async def fetch_historical_wind_rain(start_date: str, end_date: str) -> dict:
    params = {
        "latitude": SG_LAT,
        "longitude": SG_LON,
        "hourly": "windspeed_10m,winddirection_10m,precipitation",
        "start_date": start_date,
        "end_date": end_date,
        "timezone": "Asia/Singapore",
    }
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{BASE_URL}/archive", params=params, timeout=30)
        r.raise_for_status()
        return r.json()
