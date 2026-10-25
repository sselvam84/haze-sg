"""NASA FIRMS client — active fire hotspots over SE Asia."""
import httpx
from datetime import date
from typing import Optional
import os

FIRMS_BASE = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"
# Bounding box covering Sumatra + Borneo fire source regions
SE_ASIA_BBOX = "94.0,-6.0,119.0,8.0"


async def fetch_hotspots(
    source: str = "VIIRS_SNPP_NRT",
    day_range: int = 1,
    area: str = SE_ASIA_BBOX,
    api_key: Optional[str] = None,
) -> str:
    """Return CSV text of fire hotspots for the given bounding box."""
    key = api_key or os.getenv("NASA_FIRMS_API_KEY", "")
    url = f"{FIRMS_BASE}/{key}/{source}/{area}/{day_range}"
    async with httpx.AsyncClient() as client:
        r = await client.get(url, timeout=30)
        r.raise_for_status()
        return r.text
