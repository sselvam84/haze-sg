"""Manual trigger for full data pipeline + model retraining."""
import asyncio
import logging
from datetime import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


async def main():
    log.info("Pipeline started at %s", datetime.utcnow().isoformat())
    # TODO: wire up data_collection → feature_engineering → model training
    log.info("Pipeline complete")


if __name__ == "__main__":
    asyncio.run(main())
