"""NASA FIRMS client — active fire hotspots over SE Asia (Sumatra, Borneo).

Requires NASA_FIRMS_API_KEY env var (free registration at
https://firms.modaps.eosdis.nasa.gov/api/area/).
"""
import httpx
import pandas as pd
from io import StringIO
from typing import Optional
import os

FIRMS_BASE = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"
# Bounding box: Sumatra + peninsular Malaysia + Borneo — the fire source regions
SE_ASIA_BBOX = "94.0,-6.0,119.0,8.0"
TIMEOUT = 60


async def fetch_hotspots_csv(
    source: str = "VIIRS_SNPP_NRT",
    day_range: int = 1,
    area: str = SE_ASIA_BBOX,
    api_key: Optional[str] = None,
) -> str:
    key = api_key or os.getenv("NASA_FIRMS_API_KEY", "")
    if not key:
        raise RuntimeError("NASA_FIRMS_API_KEY not set — register at firms.modaps.eosdis.nasa.gov/api/area/")
    url = f"{FIRMS_BASE}/{key}/{source}/{area}/{day_range}"
    async with httpx.AsyncClient() as client:
        r = await client.get(url, timeout=TIMEOUT)
        r.raise_for_status()
        return r.text


def parse_hotspots(csv_text: str, source_label: str = "VIIRS_SNPP_NRT") -> pd.DataFrame:
    if not csv_text or csv_text.strip().startswith("Invalid"):
        return pd.DataFrame()
    df = pd.read_csv(StringIO(csv_text))
    if df.empty:
        return df
    # Normalize datetime
    df["acq_datetime"] = pd.to_datetime(
        df["acq_date"] + " " + df["acq_time"].astype(str).str.zfill(4),
        format="%Y-%m-%d %H%M",
        errors="coerce",
    )
    df["source"] = source_label
    keep = ["acq_datetime", "latitude", "longitude", "brightness", "frp", "confidence", "source"]
    present = [c for c in keep if c in df.columns]
    return df[present]


def aggregate_daily(df: pd.DataFrame) -> pd.DataFrame:
    """Collapse per-detection df into daily counts + FRP totals."""
    if df.empty:
        return pd.DataFrame(columns=["date", "hotspot_count", "total_frp", "mean_frp"])
    df = df.copy()
    df["date"] = df["acq_datetime"].dt.floor("D")
    agg = df.groupby("date").agg(
        hotspot_count=("latitude", "count"),
        total_frp=("frp", "sum"),
        mean_frp=("frp", "mean"),
    ).reset_index()
    return agg
