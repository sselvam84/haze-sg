"""Manual trigger: one full cycle (refresh data → fire model → PSI model → persist)."""
import asyncio
import logging

from backend.scheduler import hourly_cycle
from backend.utils.database import init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


if __name__ == "__main__":
    init_db()
    asyncio.run(hourly_cycle())
