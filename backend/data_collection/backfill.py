"""Historical backfill orchestration — populates SQLite with past data."""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

import pandas as pd
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy import insert

from backend.utils.database import (
    engine, init_db, PSIReading, WeatherReading, FireHotspot, FireDaily
)
from backend.data_collection import nea_client, openmeteo_client, firms_client

log = logging.getLogger(__name__)


def _upsert(table, rows: list[dict], conflict_cols: list[str]):
    """Insert-or-ignore for SQLite (idempotent re-runs)."""
    if not rows:
        return 0
    with engine.begin() as conn:
        if engine.dialect.name == "sqlite":
            stmt = sqlite_insert(table).values(rows)
            stmt = stmt.on_conflict_do_nothing(index_elements=conflict_cols)
        else:
            stmt = insert(table).values(rows)
        result = conn.execute(stmt)
        return result.rowcount or len(rows)


async def backfill_psi_recent() -> int:
    """NEA /psi without params returns the most recent reading only."""
    payload = await nea_client.fetch_psi()
    df = nea_client.parse_psi(payload)
    if df.empty:
        return 0
    rows = df.to_dict(orient="records")
    return _upsert(PSIReading.__table__, rows, ["timestamp", "region"])


async def backfill_psi_history(hours_back: int = 24 * 30, delay_sec: float = 0.3) -> int:
    """Loop NEA /psi hourly over the past N hours. One API call per hour.

    30 days default = ~720 calls. Rate-limited with delay_sec between calls.
    """
    now = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    inserted = 0
    for i in range(hours_back):
        ts = now - timedelta(hours=i)
        try:
            payload = await nea_client.fetch_psi(date_time=ts)
            df = nea_client.parse_psi(payload)
            if not df.empty:
                rows = df.to_dict(orient="records")
                inserted += _upsert(PSIReading.__table__, rows, ["timestamp", "region"])
            if i % 50 == 0:
                log.info("  PSI history progress: %d/%d hours (%d rows so far)",
                         i, hours_back, inserted)
        except Exception as e:
            log.warning("PSI fetch failed at %s: %s", ts, e)
        await asyncio.sleep(delay_sec)
    return inserted


async def backfill_weather(days_back: int = 365) -> int:
    """Fetch historical hourly weather from Open-Meteo archive, then bridge the
    ~2-day archive lag with the forecast endpoint."""
    end = datetime.utcnow().date() - timedelta(days=2)
    start = end - timedelta(days=days_back)
    payload = await openmeteo_client.fetch_archive(
        start_date=start.isoformat(), end_date=end.isoformat()
    )
    df = openmeteo_client.parse_hourly(payload)
    df = df.dropna(subset=["timestamp"])
    df["source"] = "open-meteo-archive"
    rows = df.to_dict(orient="records")
    n = _upsert(WeatherReading.__table__, rows, ["timestamp"])

    # Bridge archive lag with forecast (past_days=3 pulls recent observed data)
    try:
        fc_payload = await openmeteo_client.fetch_forecast(days=7)
        fc_df = openmeteo_client.parse_hourly(fc_payload)
        fc_df = fc_df.dropna(subset=["timestamp"])
        fc_df["source"] = "open-meteo-forecast"
        fc_rows = fc_df.to_dict(orient="records")
        n += _upsert(WeatherReading.__table__, fc_rows, ["timestamp"])
    except Exception as e:
        log.warning("Forecast weather bridge failed: %s", e)
    return n


async def backfill_fires(day_range: int = 7) -> int:
    """Fetch recent fire hotspots from FIRMS (requires API key)."""
    import os
    if not os.getenv("NASA_FIRMS_API_KEY"):
        log.warning("NASA_FIRMS_API_KEY not set — skipping fire backfill")
        return 0
    inserted = 0
    for source in ("VIIRS_SNPP_NRT", "MODIS_NRT"):
        try:
            csv_text = await firms_client.fetch_hotspots_csv(source=source, day_range=day_range)
            df = firms_client.parse_hotspots(csv_text, source_label=source)
            if df.empty:
                continue
            rows = df.to_dict(orient="records")
            # No unique constraint on hotspots — do straight insert
            with engine.begin() as conn:
                conn.execute(FireHotspot.__table__.insert(), rows)
            inserted += len(rows)
            # Rebuild daily aggregates for this source window
            daily = firms_client.aggregate_daily(df)
            daily_rows = daily.to_dict(orient="records")
            _upsert(FireDaily.__table__, daily_rows, ["date"])
        except Exception as e:
            log.exception("FIRMS fetch failed for %s: %s", source, e)
    return inserted


async def run_backfill(weather_days: int = 365, fire_day_range: int = 10, psi_hours: int = 24 * 30):
    init_db()
    log.info("Backfilling PSI (last %d hours)…", psi_hours)
    n_psi = await backfill_psi_history(hours_back=psi_hours)
    log.info("  inserted %d PSI rows", n_psi)

    log.info("Backfilling weather (%d days)…", weather_days)
    n_wx = await backfill_weather(days_back=weather_days)
    log.info("  inserted %d weather rows", n_wx)

    log.info("Backfilling fires (last %d days)…", fire_day_range)
    n_fire = await backfill_fires(day_range=fire_day_range)
    log.info("  inserted %d fire detections", n_fire)

    return {"psi": n_psi, "weather": n_wx, "fires": n_fire}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run_backfill())
