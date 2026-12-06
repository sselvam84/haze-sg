"""Historical backfill + incremental refresh for every data source.

All functions are idempotent and resumable: re-running only fetches what is missing
(or what is known to be provisional, e.g. near-real-time fires and forecast weather).
"""
import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Optional

import httpx
import numpy as np
import pandas as pd
from sqlalchemy import text

from backend.data_collection import enso_client, firms_client, nea_client, openmeteo_client
from backend.utils.database import (
    EnsoMonthly, FireFetchLog, FireHotspot, FireRegionDaily, PSIReading, RegionWeatherDaily,
    WeatherReading, engine, init_db, upsert_ignore, upsert_replace,
)

log = logging.getLogger(__name__)

PSI_HISTORY_START = date(2016, 2, 7)    # earliest day served by data.gov.sg v1 /psi
FIRE_HISTORY_START = date(2012, 1, 20)  # VIIRS S-NPP first full day
WEATHER_HISTORY_START = date(2012, 1, 1)
HOTSPOT_DETAIL_DAYS = 30                # keep per-detection rows only this far back
SGT = timedelta(hours=8)


def _records(df: pd.DataFrame) -> list[dict]:
    """DataFrame -> list of dicts with NaN -> None and native Python scalars."""
    df = df.astype(object).where(pd.notna(df), None)
    out = df.to_dict(orient="records")
    for r in out:
        for k, v in r.items():
            if isinstance(v, np.generic):
                r[k] = v.item()
            elif isinstance(v, pd.Timestamp):
                r[k] = v.to_pydatetime()
    return out


def _sgt_today() -> date:
    return (datetime.utcnow() + SGT).date()


def _existing_dates(sql: str) -> set[date]:
    with engine.connect() as conn:
        return {pd.Timestamp(r[0]).date() for r in conn.execute(text(sql)) if r[0] is not None}


# ── PSI ──────────────────────────────────────────────────────────────────────

async def _psi_day(day: date, sem: asyncio.Semaphore) -> int:
    async with sem:
        for attempt in range(3):
            try:
                payload = await nea_client.fetch_psi_day(day.isoformat())
                df = nea_client.parse_psi(payload)
                return upsert_replace(PSIReading.__table__, _records(df), ["timestamp", "region"])
            except httpx.HTTPStatusError as e:
                if e.response.status_code in (404, 500):   # no data for that day
                    return 0
                await asyncio.sleep(2 ** attempt)
            except Exception as e:  # network blips
                log.debug("PSI %s attempt %d: %s", day, attempt, e)
                await asyncio.sleep(2 ** attempt)
        log.warning("PSI fetch gave up for %s", day)
        return 0


async def backfill_psi(start: date = PSI_HISTORY_START, end: Optional[date] = None,
                       concurrency: int = 8, refresh_days: int = 2) -> int:
    """Fetch whole SGT days of hourly PSI. Days already stored are skipped, except the
    most recent `refresh_days` (still filling in)."""
    end = end or _sgt_today()
    # A day is complete once it has ≥20 hourly timestamps
    have = _existing_dates("""
        SELECT d FROM (
            SELECT CAST(timestamp + INTERVAL '8 hours' AS DATE) AS d, COUNT(DISTINCT timestamp) AS n
            FROM psi_readings GROUP BY 1) t WHERE n >= 20
    """) if engine.dialect.name == "postgresql" else _existing_dates("""
        SELECT d FROM (
            SELECT DATE(timestamp, '+8 hours') AS d, COUNT(DISTINCT timestamp) AS n
            FROM psi_readings GROUP BY 1) WHERE n >= 20
    """)
    refresh_from = end - timedelta(days=refresh_days - 1)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    todo = [d for d in days if d not in have or d >= refresh_from]
    log.info("PSI: %d days in range, %d to fetch", len(days), len(todo))
    sem = asyncio.Semaphore(concurrency)
    total = 0
    for i in range(0, len(todo), 200):
        batch = todo[i:i + 200]
        total += sum(await asyncio.gather(*[_psi_day(d, sem) for d in batch]))
        log.info("  PSI progress %d/%d days, %d rows", min(i + 200, len(todo)), len(todo), total)
    return total


CATCHUP_DAYS = 45   # hourly refresh re-checks this far back, so outages self-heal


async def backfill_psi_recent() -> int:
    # Complete days already stored are skipped, so the long lookback is cheap.
    return await backfill_psi(start=_sgt_today() - timedelta(days=CATCHUP_DAYS), refresh_days=2)


# ── Singapore hourly weather ────────────────────────────────────────────────

def _max_ts(sql: str) -> Optional[pd.Timestamp]:
    with engine.connect() as conn:
        v = conn.execute(text(sql)).scalar()
    return pd.Timestamp(v) if v is not None else None


async def backfill_weather(start: date = WEATHER_HISTORY_START) -> int:
    """Open-Meteo ERA5 archive for SG (yearly chunks), then bridge the ~5-day archive
    lag with forecast-model data (+7 days ahead). Archive rows overwrite forecast rows."""
    last_archive = _max_ts("SELECT MAX(timestamp) FROM weather WHERE source = 'open-meteo-archive'")
    if last_archive is not None:
        start = max(start, (last_archive - timedelta(days=7)).date())
    end = datetime.utcnow().date() - timedelta(days=2)
    n = 0
    cur = start
    while cur <= end:
        chunk_end = min(end, date(cur.year, 12, 31))
        payload = await openmeteo_client.fetch_archive(cur.isoformat(), chunk_end.isoformat())
        df = openmeteo_client.parse_hourly(payload).dropna(subset=["timestamp", "wind_speed"])
        df["source"] = "open-meteo-archive"
        n += upsert_replace(WeatherReading.__table__, _records(df), ["timestamp"])
        log.info("  weather archive %s..%s: %d rows", cur, chunk_end, len(df))
        cur = chunk_end + timedelta(days=1)

    last_archive = _max_ts("SELECT MAX(timestamp) FROM weather WHERE source = 'open-meteo-archive'")
    fc = openmeteo_client.parse_hourly(await openmeteo_client.fetch_forecast(days=8, past_days=7))
    fc = fc.dropna(subset=["timestamp", "wind_speed"])
    if last_archive is not None:
        fc = fc[fc["timestamp"] > last_archive]
    fc["source"] = "open-meteo-forecast"
    n += upsert_replace(WeatherReading.__table__, _records(fc), ["timestamp"])
    return n


# ── Fire-region daily weather ───────────────────────────────────────────────

async def backfill_region_weather(start: date = WEATHER_HISTORY_START) -> int:
    last_archive = _max_ts("SELECT MAX(date) FROM region_weather_daily WHERE source = 'open-meteo-archive'")
    if last_archive is not None:
        start = max(start, (last_archive - timedelta(days=7)).date())
    end = datetime.utcnow().date() - timedelta(days=2)
    n = 0
    cur = start
    while cur <= end:
        chunk_end = min(end, date(cur.year + 1, 12, 31))   # 2-year chunks x 10 points
        df = openmeteo_client.parse_region_daily(
            await openmeteo_client.fetch_region_daily_archive(cur.isoformat(), chunk_end.isoformat()))
        df = df.dropna(subset=["precip_mm"])
        df["source"] = "open-meteo-archive"
        n += upsert_replace(RegionWeatherDaily.__table__, _records(df), ["date", "region"])
        log.info("  region weather archive %s..%s: %d rows", cur, chunk_end, len(df))
        cur = chunk_end + timedelta(days=1)

    last_archive = _max_ts("SELECT MAX(date) FROM region_weather_daily WHERE source = 'open-meteo-archive'")
    fc = openmeteo_client.parse_region_daily(await openmeteo_client.fetch_region_daily_forecast())
    fc = fc.dropna(subset=["precip_mm"])
    if last_archive is not None:
        fc = fc[fc["date"] > last_archive]
    fc["source"] = "open-meteo-forecast"
    n += upsert_replace(RegionWeatherDaily.__table__, _records(fc), ["date", "region"])
    return n


# ── ENSO ────────────────────────────────────────────────────────────────────

async def backfill_enso() -> int:
    df = enso_client.parse_oni(await enso_client.fetch_oni())
    return upsert_replace(EnsoMonthly.__table__, _records(df), ["month"])


# ── Fires ───────────────────────────────────────────────────────────────────

async def _fire_day(client: httpx.AsyncClient, day: date, source: str,
                    sem: asyncio.Semaphore, keep_detail: bool) -> int:
    async with sem:
        for attempt in range(4):
            try:
                # Hard wall-clock cap: httpx timeouts are per-read, so a server that
                # trickles bytes (or a half-dead socket) can otherwise hang forever.
                csv_text = await asyncio.wait_for(
                    firms_client.fetch_hotspots_csv(source=source, start=day, client=client),
                    timeout=180)
                break
            except Exception as e:
                log.info("FIRMS %s %s attempt %d failed: %s", source, day, attempt, type(e).__name__)
                await asyncio.sleep(5 * (attempt + 1))
        else:
            log.warning("FIRMS gave up for %s %s", source, day)
            return 0
    df = firms_client.parse_hotspots(csv_text, source_label=source)
    if not df.empty:
        df = df[df["acq_datetime"].dt.date == day]   # API may spill into adjacent day
    daily = firms_client.aggregate_region_daily(df, day, source)
    upsert_replace(FireRegionDaily.__table__, _records(daily), ["date", "region"])
    if keep_detail and not df.empty:
        upsert_ignore(FireHotspot.__table__, _records(df),
                      ["acq_datetime", "latitude", "longitude", "source"])
    upsert_replace(FireFetchLog.__table__, [{
        "date": datetime(day.year, day.month, day.day), "source": source,
        "n_detections": int(len(df)), "fetched_at": datetime.utcnow(),
    }], ["date", "source"])
    return int(len(df))


async def backfill_fires(start: date = FIRE_HISTORY_START, end: Optional[date] = None,
                         concurrency: int = 6, refresh_days: int = 2) -> int:
    """One FIRMS request per UTC day. Skips (day, source) pairs already logged, except the
    last `refresh_days` (NRT still arriving). Days previously filled from NRT are re-pulled
    automatically once the reprocessed SP archive covers them."""
    import os
    if not os.getenv("NASA_FIRMS_API_KEY"):
        log.warning("NASA_FIRMS_API_KEY not set — skipping fire backfill")
        return 0
    end = end or datetime.utcnow().date()
    async with httpx.AsyncClient() as client:
        avail = await firms_client.fetch_availability(client)
        with engine.connect() as conn:
            done = {(pd.Timestamp(d).date(), s) for d, s in
                    conn.execute(text("SELECT date, source FROM fire_fetch_log"))}
        refresh_from = end - timedelta(days=refresh_days - 1)
        todo = []
        for i in range((end - start).days + 1):
            d = start + timedelta(days=i)
            src = firms_client.source_for(d, avail)
            if (d, src) not in done or d >= refresh_from:
                todo.append((d, src))
        log.info("Fires: %d days to fetch (%s..%s)", len(todo), start, end)
        detail_from = datetime.utcnow().date() - timedelta(days=HOTSPOT_DETAIL_DAYS)
        sem = asyncio.Semaphore(concurrency)
        total = 0
        for i in range(0, len(todo), 120):
            batch = todo[i:i + 120]
            total += sum(await asyncio.gather(*[
                _fire_day(client, d, s, sem, keep_detail=d >= detail_from) for d, s in batch]))
            log.info("  fire progress %d/%d days, %d detections", min(i + 120, len(todo)), len(todo), total)
    prune_old_hotspots()
    return total


async def backfill_fires_yearly(years: list[int], dest_dir=None) -> int:
    """Fill whole past years from FIRMS yearly country archives (Indonesia, Malaysia,
    Thailand clipped to the SE Asia bbox). Writes the same per-day region rows and fetch-log
    entries as the per-day API path, so backfill_fires() then skips these days."""
    from pathlib import Path
    dest_dir = dest_dir or Path(__file__).parent.parent.parent / "data" / "raw" / "firms"
    total = 0
    for year in years:
        frames = []
        for country in firms_client.BBOX_COUNTRIES:
            path = await firms_client.download_country_year(year, country, dest_dir)
            if path is None:
                log.warning("No yearly FIRMS file for %s %d", country, year)
                continue
            frames.append(firms_client.clip_to_bbox(pd.read_csv(path)))
        if not frames:
            continue
        det = firms_client.parse_hotspots_df(pd.concat(frames, ignore_index=True), "VIIRS_SNPP_SP")
        det_day = det["acq_datetime"].dt.date
        days = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D").date
        if year == FIRE_HISTORY_START.year:
            days = [d for d in days if d >= FIRE_HISTORY_START]
        daily = pd.concat([firms_client.aggregate_region_daily(det[det_day == d], d, "VIIRS_SNPP_SP")
                           for d in days], ignore_index=True)
        upsert_replace(FireRegionDaily.__table__, _records(daily), ["date", "region"])
        counts = det_day.value_counts()
        upsert_replace(FireFetchLog.__table__, [{
            "date": datetime(d.year, d.month, d.day), "source": "VIIRS_SNPP_SP",
            "n_detections": int(counts.get(d, 0)), "fetched_at": datetime.utcnow(),
        } for d in days], ["date", "source"])
        log.info("  fires %d from yearly files: %d detections", year, len(det))
        total += len(det)
    return total


def prune_old_hotspots() -> None:
    cutoff = datetime.utcnow() - timedelta(days=HOTSPOT_DETAIL_DAYS + 1)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM fire_hotspots WHERE acq_datetime < :c"), {"c": cutoff})


async def refresh_recent() -> dict:
    """Incremental pull used by the hourly scheduler."""
    out = {
        "psi": await backfill_psi_recent(),
        "weather": await backfill_weather(),
        "region_weather": await backfill_region_weather(),
        # Logged (day, source) pairs are skipped, so only gaps + the last 2 days are fetched.
        "fires": await backfill_fires(start=datetime.utcnow().date() - timedelta(days=CATCHUP_DAYS)),
    }
    return out


async def run_backfill() -> dict:
    init_db()
    out = {}
    log.info("ENSO…")
    out["enso"] = await backfill_enso()
    log.info("Singapore weather…")
    out["weather"] = await backfill_weather()
    log.info("Region weather…")
    out["region_weather"] = await backfill_region_weather()
    log.info("PSI history…")
    out["psi"] = await backfill_psi()
    log.info("Fire history…")
    out["fires"] = await backfill_fires()
    log.info("Backfill done: %s", out)
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run_backfill())
