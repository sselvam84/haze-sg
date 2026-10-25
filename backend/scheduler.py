"""Hourly job: pull fresh data, refit ARIMAX, persist forecast to DB."""
import asyncio
import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from backend.data_collection.backfill import (
    backfill_psi_recent, backfill_weather, backfill_fires
)
from backend.data_collection.feature_engineering import build_feature_matrix
from backend.models import arimax_model
from backend.utils.database import engine, init_db, Forecast

log = logging.getLogger(__name__)


async def hourly_cycle():
    """One full cycle: fetch → refit → forecast → persist."""
    start = datetime.utcnow()
    log.info("=== Hourly cycle starting %s ===", start.isoformat())

    # 1. Fetch new data
    n_psi = await backfill_psi_recent()
    n_wx = await backfill_weather(days_back=3)   # just bridge recent gap
    n_fire = await backfill_fires(day_range=2)
    log.info("Fetched psi=%d weather=%d fires=%d", n_psi, n_wx, n_fire)

    # 2. Refit model
    df = build_feature_matrix(region="national")
    try:
        result = arimax_model.fit(df)
    except Exception as e:
        log.exception("Model fit failed: %s", e)
        return
    arimax_model.save(result, name="arimax_latest")

    # 3. Forecast next 72h using available exog
    last_psi = df.dropna(subset=["psi_24h"]).index.max()
    exog_future = df[df.index > last_psi]
    steps = min(72, len(exog_future))
    if steps == 0:
        log.warning("No forecast horizon available; skipping forecast persist")
        return
    fcst = arimax_model.forecast(result, exog_future, steps=steps)

    # 4. Persist forecasts
    issued = datetime.utcnow()
    rows = [{
        "issued_at": issued,
        "target_timestamp": ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else ts,
        "model_name": "arimax",
        "region": "national",
        "psi_forecast": float(r.psi_forecast),
        "ci_lower": float(r.ci_lower),
        "ci_upper": float(r.ci_upper),
    } for ts, r in fcst.iterrows()]
    with engine.begin() as conn:
        conn.execute(Forecast.__table__.insert(), rows)
    log.info("Cycle done in %.1fs, persisted %d forecast rows",
             (datetime.utcnow() - start).total_seconds(), len(rows))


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
