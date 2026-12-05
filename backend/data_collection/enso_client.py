"""NOAA CPC Oceanic Niño Index (ONI) — monthly ENSO strength.

ONI is a 3-month running mean of Niño-3.4 SST anomalies; each value is stamped on
the centre month of its season (e.g. JAS 2026 -> 2026-08). El Niño (ONI > +0.5)
brings drought to Sumatra/Kalimantan and is the main driver of severe haze years.
"""
import httpx
import pandas as pd

ONI_URL = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"
SEASON_CENTRE = {"DJF": 1, "JFM": 2, "FMA": 3, "MAM": 4, "AMJ": 5, "MJJ": 6,
                 "JJA": 7, "JAS": 8, "ASO": 9, "SON": 10, "OND": 11, "NDJ": 12}


async def fetch_oni() -> str:
    async with httpx.AsyncClient() as client:
        r = await client.get(ONI_URL, timeout=60)
        r.raise_for_status()
        return r.text


def parse_oni(text: str) -> pd.DataFrame:
    rows = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) != 4 or parts[0] not in SEASON_CENTRE:
            continue
        rows.append({"month": pd.Timestamp(int(parts[1]), SEASON_CENTRE[parts[0]], 1),
                     "oni": float(parts[3])})
    return pd.DataFrame(rows)
