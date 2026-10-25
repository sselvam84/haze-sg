"""Client for NEA / data.gov.sg APIs — PSI, weather, rainfall."""
import httpx
from datetime import datetime
from typing import Optional


BASE_URL = "https://api.data.gov.sg/v1/environment"


async def fetch_psi(date_time: Optional[datetime] = None) -> dict:
    params = {}
    if date_time:
        params["date_time"] = date_time.strftime("%Y-%m-%dT%H:%M:%S")
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{BASE_URL}/psi", params=params, timeout=10)
        r.raise_for_status()
        return r.json()


async def fetch_pm25(date_time: Optional[datetime] = None) -> dict:
    params = {}
    if date_time:
        params["date_time"] = date_time.strftime("%Y-%m-%dT%H:%M:%S")
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{BASE_URL}/pm25", params=params, timeout=10)
        r.raise_for_status()
        return r.json()


async def fetch_rainfall(date: Optional[str] = None) -> dict:
    params = {}
    if date:
        params["date"] = date
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{BASE_URL}/rainfall", params=params, timeout=10)
        r.raise_for_status()
        return r.json()


async def fetch_wind(date_time: Optional[datetime] = None) -> dict:
    params = {}
    if date_time:
        params["date_time"] = date_time.strftime("%Y-%m-%dT%H:%M:%S")
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{BASE_URL}/wind-speed", params=params, timeout=10)
        r.raise_for_status()
        return r.json()
