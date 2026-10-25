"""One-shot: build feature matrix, fit ARIMAX, print diagnostics, save artifact."""
import logging
from datetime import timedelta

import pandas as pd

from backend.data_collection.feature_engineering import build_feature_matrix
from backend.models import arimax_model

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


def main():
    df = build_feature_matrix(region="national")
    log.info("Feature matrix shape=%s PSI non-null=%d",
             df.shape, df["psi_24h"].notna().sum())

    result = arimax_model.fit(df)
    metrics = arimax_model.evaluate_in_sample(result)
    log.info("In-sample metrics: %s", metrics)

    # 72h forecast using the forecast-period exog rows (last rows of df)
    last_psi_ts = df.dropna(subset=["psi_24h"]).index.max()
    exog_future = df[df.index > last_psi_ts]
    if len(exog_future) == 0:
        log.warning("No future exog available; skipping forecast demo")
    else:
        steps = min(72, len(exog_future))
        fcst = arimax_model.forecast(result, exog_future, steps=steps)
        log.info("\n%s", fcst.head(10).to_string())

    path = arimax_model.save(result)
    log.info("Model saved to %s", path)


if __name__ == "__main__":
    main()
