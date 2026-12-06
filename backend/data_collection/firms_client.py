"""NASA FIRMS client — active fire hotspots over SE Asia (Sumatra, Borneo, Malaysia).

Requires NASA_FIRMS_API_KEY env var (free registration at
https://firms.modaps.eosdis.nasa.gov/api/area/).

Uses VIIRS S-NPP so the 2012→2026 series comes from one sensor: standard-processing
archive (VIIRS_SNPP_SP) where available, near-real-time (VIIRS_SNPP_NRT) after that.
S-NPP NRT stopped on 2026-11-02, so days it doesn't cover fall back to the identical
VIIRS instrument on NOAA-20 (same orbit plane, ~50 min apart) — see SOURCE_PREFERENCE.
"""
import os
from datetime import date
from io import StringIO
from pathlib import Path
from typing import Optional

import httpx
import pandas as pd

from backend.data_collection.fire_regions import REGIONS, assign_region

FIRMS_BASE = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"
AVAILABILITY_URL = "https://firms.modaps.eosdis.nasa.gov/api/data_availability/csv"
# Bounding box: Sumatra + peninsular Malaysia + Borneo — the fire source regions
SE_ASIA_BBOX = "94.0,-6.0,119.0,8.0"
TIMEOUT = 120


def _key(api_key: Optional[str] = None) -> str:
    key = api_key or os.getenv("NASA_FIRMS_API_KEY", "")
    if not key:
        raise RuntimeError("NASA_FIRMS_API_KEY not set — register at firms.modaps.eosdis.nasa.gov/api/area/")
    return key


async def fetch_availability(client: httpx.AsyncClient) -> dict[str, tuple[date, date]]:
    """{source: (min_date, max_date)} for every FIRMS product."""
    r = await client.get(f"{AVAILABILITY_URL}/{_key()}/ALL", timeout=TIMEOUT)
    r.raise_for_status()
    df = pd.read_csv(StringIO(r.text))
    return {row.data_id: (date.fromisoformat(row.min_date), date.fromisoformat(row.max_date))
            for row in df.itertuples()}


# First product whose availability window covers the day wins. Archive before NRT;
# S-NPP before NOAA-20 to keep the historical series single-sensor where possible.
SOURCE_PREFERENCE = ("VIIRS_SNPP_SP", "VIIRS_SNPP_NRT", "VIIRS_NOAA20_SP", "VIIRS_NOAA20_NRT")


def source_for(day: date, availability: dict[str, tuple[date, date]]) -> str:
    """Best VIIRS product covering `day`. Days newer than every window (NRT lag) use the
    last preference, since that's the product still being updated."""
    for src in SOURCE_PREFERENCE:
        lo, hi = availability.get(src, (date.max, date.min))
        if lo <= day <= hi:
            return src
    return SOURCE_PREFERENCE[-1]


async def fetch_hotspots_csv(
    source: str = "VIIRS_SNPP_NRT",
    day_range: int = 1,
    area: str = SE_ASIA_BBOX,
    start: Optional[date] = None,
    api_key: Optional[str] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> str:
    """Detections for `day_range` days starting at `start` (UTC dates), or the most
    recent `day_range` days when start is None. Keep day_range=1 for archive pulls —
    multi-day archive requests over this bbox frequently time out."""
    url = f"{FIRMS_BASE}/{_key(api_key)}/{source}/{area}/{day_range}"
    if start:
        url += f"/{start.isoformat()}"
    if client is None:
        async with httpx.AsyncClient() as c:
            r = await c.get(url, timeout=TIMEOUT)
    else:
        r = await client.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    if r.text.lstrip().startswith(("Invalid", "Error")):
        raise RuntimeError(f"FIRMS error: {r.text[:120]}")
    return r.text


COUNTRY_FILE_URL = "https://firms.modaps.eosdis.nasa.gov/data/country/viirs-snpp/{year}/viirs-snpp_{year}_{country}.csv"
# Countries whose territory falls inside SE_ASIA_BBOX (Brunei has no yearly file; negligible fires)
BBOX_COUNTRIES = ["Indonesia", "Malaysia", "Thailand"]


async def download_country_year(year: int, country: str, dest_dir: Path) -> Optional[Path]:
    """Yearly VIIRS S-NPP archive for one country (no API key; complete years only).
    Much faster than ~365 per-day API calls. Returns None if the file isn't published."""
    dest = dest_dir / f"viirs-snpp_{year}_{country}.csv"
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    async with httpx.AsyncClient() as client:
        async with client.stream("GET", COUNTRY_FILE_URL.format(year=year, country=country),
                                 timeout=httpx.Timeout(300, connect=30)) as r:
            if r.status_code == 404:
                return None
            r.raise_for_status()
            with open(tmp, "wb") as f:
                async for chunk in r.aiter_bytes(1 << 20):
                    f.write(chunk)
    tmp.rename(dest)
    return dest


def clip_to_bbox(df: pd.DataFrame, bbox: str = SE_ASIA_BBOX) -> pd.DataFrame:
    w, s, e, n = (float(x) for x in bbox.split(","))
    return df[df["longitude"].between(w, e) & df["latitude"].between(s, n)]


def parse_hotspots(csv_text: str, source_label: str = "VIIRS_SNPP_NRT") -> pd.DataFrame:
    """Per-detection DataFrame of vegetation fires, tagged with source region.

    Drops low-confidence VIIRS detections and non-vegetation types (volcanoes,
    static industrial sources, offshore flares) when the product reports them.
    """
    if not csv_text or not csv_text.strip():
        return pd.DataFrame()
    return parse_hotspots_df(pd.read_csv(StringIO(csv_text)), source_label)


def parse_hotspots_df(df: pd.DataFrame, source_label: str) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.copy()
    df["acq_datetime"] = pd.to_datetime(
        df["acq_date"] + " " + df["acq_time"].astype(str).str.zfill(4),
        format="%Y-%m-%d %H%M",
        errors="coerce",
    )
    if "confidence" in df.columns:
        df["confidence"] = df["confidence"].astype(str)
        df = df[df["confidence"].str.lower() != "l"]
    if "type" in df.columns:
        df = df[df["type"] == 0]
    if "brightness" not in df.columns and "bright_ti4" in df.columns:
        df = df.rename(columns={"bright_ti4": "brightness"})
    df["source"] = source_label
    df["region"] = assign_region(df["latitude"], df["longitude"])
    keep = ["acq_datetime", "latitude", "longitude", "brightness", "frp", "confidence", "source", "region"]
    return df[[c for c in keep if c in df.columns]].dropna(subset=["acq_datetime"])


def aggregate_region_daily(df: pd.DataFrame, day: date, source: str) -> pd.DataFrame:
    """Detections for one fetched UTC day -> one row per region (zeros included).

    Dates are UTC acquisition days, i.e. the ~13:30 SGT daytime pass plus the ~01:30
    SGT night pass that follows it. Bucketing by UTC day keeps each FIRMS 1-day pull
    self-contained, so partial-day rows never collide on upsert.
    """
    regions = list(REGIONS) + ["other"]
    out = pd.DataFrame({"region": regions})
    if not df.empty:
        agg = df.groupby("region").agg(
            hotspot_count=("latitude", "count"), total_frp=("frp", "sum")
        ).reset_index()
        out = out.merge(agg, on="region", how="left")
    else:
        out["hotspot_count"] = 0
        out["total_frp"] = 0.0
    out["hotspot_count"] = out["hotspot_count"].fillna(0).astype(int)
    out["total_frp"] = out["total_frp"].fillna(0.0)
    out["date"] = pd.Timestamp(day)
    out["source"] = source
    return out[["date", "region", "hotspot_count", "total_frp", "source"]]
