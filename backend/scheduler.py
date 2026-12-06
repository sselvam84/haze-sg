"""Hourly job: pull fresh data → refit fire + PSI models → forecast → persist."""
import asyncio
import logging
from datetime import datetime

import pandas as pd
from sqlalchemy import text
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from backend.data_collection.backfill import backfill_enso, refresh_recent
from backend.data_collection.feature_engineering import build_feature_matrix, clear_cache
from backend.models import arimax_model, fire_model, gbm_model
from backend.utils.database import FireForecast, Forecast, engine, init_db

log = logging.getLogger(__name__)

PSI_WINDOW_DAYS = 365 * 4   # long enough to contain past haze episodes (2019, 2023)


def run_fire_stage(issued: datetime) -> pd.DataFrame:
    """Fit per-region fire models, persist 7-day FRP forecasts, return them wide."""
    models = fire_model.fit_all()
    fire_model.save(models)
    fc = fire_model.forecast_all(models)
    rows = [{
        "issued_at": issued, "date": r.date.to_pydatetime(), "region": r.region,
        "frp_forecast": float(r.frp_forecast), "ci_lower": float(r.ci_lower),
        "ci_upper": float(r.ci_upper),
    } for r in fc.itertuples()]
    with engine.begin() as conn:
        conn.execute(FireForecast.__table__.insert(), rows)
    return fc.pivot(index="date", columns="region", values="frp_forecast")


def _persist(issued: datetime, model_name: str, fcst: pd.DataFrame) -> int:
    rows = [{
        "issued_at": issued,
        "target_timestamp": ts.to_pydatetime(),
        "model_name": model_name,
        "region": "national",
        "psi_forecast": float(r.psi_forecast),
        "ci_lower": float(r.ci_lower),
        "ci_upper": float(r.ci_upper),
    } for ts, r in fcst.iterrows()]
    if rows:
        with engine.begin() as conn:
            conn.execute(Forecast.__table__.insert(), rows)
    return len(rows)


def run_gbm(issued: datetime, df: pd.DataFrame, steps: int = 72) -> int:
    """Primary model (served by the API): direct multi-horizon GBM on Δlog PSI."""
    bundle = gbm_model.fit(df)
    gbm_model.save(bundle)
    return _persist(issued, gbm_model.MODEL_NAME, gbm_model.forecast(bundle, df, steps))


def run_arimax(issued: datetime, df: pd.DataFrame, steps: int = 72) -> int:
    """Comparison model: hourly SARIMAX with exogenous smoke/weather terms."""
    prev = arimax_model.load()
    result = arimax_model.fit(df, window_days=PSI_WINDOW_DAYS,
                              start_params=arimax_model.warm_start_params(prev))
    arimax_model.save(result, name="arimax_latest")
    fut = arimax_model.future_exog(df, steps)
    if fut.empty:
        log.warning("No ARIMAX forecast horizon available")
        return 0
    return _persist(issued, "arimax_fire", arimax_model.forecast(result, fut, steps=steps))


def run_psi_stage(issued: datetime, frp_forecast: pd.DataFrame, steps: int = 72) -> int:
    """Fit + persist both PSI models; returns the primary (GBM) row count. Each model fails
    independently so a SARIMAX problem never blocks the served forecast."""
    df = build_feature_matrix(region="national", frp_override=frp_forecast)
    n = {}
    for name, fn in (("gbm", run_gbm), ("arimax", run_arimax)):
        try:
            n[name] = fn(issued, df, steps)
        except Exception as e:
            log.exception("%s stage failed: %s", name, e)
            n[name] = 0
    log.info("PSI forecasts persisted: %s", n)
    return n["gbm"] or n["arimax"]


FORECAST_RETENTION_DAYS = 30   # keep a month of issued forecasts for accuracy tracking


def prune_old_forecasts() -> None:
    """Each cycle writes ~72 PSI + ~50 fire rows; cap growth for the Supabase free tier."""
    cutoff = datetime.utcnow() - pd.Timedelta(days=FORECAST_RETENTION_DAYS)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM forecasts WHERE issued_at < :c"), {"c": cutoff})
        conn.execute(text("DELETE FROM fire_forecasts WHERE issued_at < :c"), {"c": cutoff})


async def hourly_cycle() -> bool:
    """One full cycle: fetch → fire model → PSI model → persist. Returns success."""
    start = datetime.utcnow()
    log.info("=== Hourly cycle starting %s ===", start.isoformat())
    try:
        log.info("Fetched %s", await refresh_recent())
        if start.hour == 0:
            await backfill_enso()
    except Exception as e:
        log.exception("Data refresh failed (continuing with stored data): %s", e)

    clear_cache()
    issued = datetime.utcnow()
    try:
        frp_fc = await asyncio.to_thread(run_fire_stage, issued)
        n = await asyncio.to_thread(run_psi_stage, issued, frp_fc)
    except Exception as e:
        log.exception("Model cycle failed: %s", e)
        return False
    try:
        prune_old_forecasts()
    except Exception as e:
        log.warning("Forecast pruning failed: %s", e)
    log.info("Cycle done in %.1fs, persisted %d PSI forecast rows",
             (datetime.utcnow() - start).total_seconds(), n)
    return n > 0


def start_scheduler():
    init_db()
    sched = AsyncIOScheduler(timezone="UTC")
    # Fire every hour on the 5th minute (gives NEA/upstream time to publish)
    sched.add_job(hourly_cycle, CronTrigger(minute=5), id="hourly_cycle",
                  max_instances=1, coalesce=True)
    sched.start()
    log.info("Scheduler started — hourly_cycle runs at :05 of every hour UTC")
    return sched


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    async def _main():
        sched = start_scheduler()
        # Run one cycle immediately on startup, then let the scheduler take over
        await hourly_cycle()
        try:
            await asyncio.Event().wait()
        finally:
            sched.shutdown()

    asyncio.run(_main())
