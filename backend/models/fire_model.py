"""Stage 1 — fire activity model, one per source region (daily).

    y_t = log1p(FRP_t) = β·[Fourier(doy), ONI, ONI⁺×season, rain 7d/30d, dry spell, RH]
                         + ARMA(2,1) errors

The Fourier terms learn each region's burning calendar (land clearing before
planting, peaking in the Jun–Oct dry season); ENSO and local drought scale how bad
a given season gets; the ARMA errors carry persistence (peat fires smoulder for
days to weeks). Forecasts 7 days ahead using the Open-Meteo 16-day rain forecast.
"""
import logging
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from statsmodels.tsa.statespace.sarimax import SARIMAX

from backend.data_collection.feature_engineering import FIRE_EXOG, build_fire_matrix
from backend.data_collection.fire_regions import KEY_REGIONS

log = logging.getLogger(__name__)

MODEL_DIR = Path(__file__).parent.parent.parent / "data" / "models"
MODEL_DIR.mkdir(parents=True, exist_ok=True)
ORDER = (2, 0, 1)
HORIZON_DAYS = 7


def _split(df: pd.DataFrame):
    """(endog up to last observed fire day, exog for the same rows, future exog)."""
    last = df["y"].last_valid_index()
    exog = df[FIRE_EXOG].ffill().bfill()
    return df.loc[:last, "y"], exog.loc[:last], exog.loc[last:].iloc[1:]


def fit_region(df: pd.DataFrame, start: str | None = None):
    endog, exog, _ = _split(df)
    if start:
        endog, exog = endog[start:], exog[start:]
    endog = endog.asfreq("D")
    res = SARIMAX(endog, exog=exog.reindex(endog.index), order=ORDER, trend="c",
                  enforce_stationarity=False, enforce_invertibility=False
                  ).fit(disp=False, maxiter=200)
    log.info("fire model %-18s n=%d AIC=%.0f", df.attrs.get("region", ""), res.nobs, res.aic)
    return res


def forecast_region(res, df: pd.DataFrame, steps: int = HORIZON_DAYS) -> pd.DataFrame:
    _, _, fut = _split(df)
    fut = fut.iloc[:steps]
    pred = res.get_forecast(steps=len(fut), exog=fut)
    sf = pred.summary_frame(alpha=0.2)   # 80% band — fire counts are very noisy
    out = pd.DataFrame({
        "frp_forecast": np.expm1(sf["mean"].values),
        "ci_lower": np.expm1(sf["mean_ci_lower"].values).clip(min=0),
        "ci_upper": np.expm1(sf["mean_ci_upper"].values),
    }, index=fut.index)
    out.index.name = "date"
    return out


def fit_all(regions: list[str] = KEY_REGIONS) -> dict:
    models = {}
    for r in regions:
        df = build_fire_matrix(r)
        df.attrs["region"] = r
        models[r] = fit_region(df)
    return models


def forecast_all(models: dict, steps: int = HORIZON_DAYS) -> pd.DataFrame:
    """Long df: date, region, frp_forecast, ci_lower, ci_upper."""
    frames = []
    for r, res in models.items():
        f = forecast_region(res, build_fire_matrix(r), steps)
        f["region"] = r
        frames.append(f.reset_index())
    return pd.concat(frames, ignore_index=True)


def save(models: dict, name: str = "fire_models_latest") -> Path:
    path = MODEL_DIR / f"{name}.pkl"
    joblib.dump(models, path)
    return path
