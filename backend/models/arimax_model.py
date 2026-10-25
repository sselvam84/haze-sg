"""ARIMAX (SARIMAX) model for PSI/PM2.5 forecasting.

Primary production model. Target: hourly PSI_24h.
Exogenous features: wind (speed, sin, cos), rainfall, fire count, FRP, fire season.
"""
import logging
from pathlib import Path
from typing import Optional

import joblib
import numpy as np
import pandas as pd
from statsmodels.tsa.statespace.sarimax import SARIMAX

log = logging.getLogger(__name__)

MODEL_DIR = Path(__file__).parent.parent.parent / "data" / "models"
MODEL_DIR.mkdir(parents=True, exist_ok=True)

EXOG_COLS = [
    "wind_speed", "wind_sin", "wind_cos",
    "rainfall_mm", "humidity_pct",
    "fire_hotspot_count", "fire_radiative_power",
    "fire_season",
]
TARGET_COL = "psi_24h"


def _prepare(df: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame]:
    """Drop rows missing target; forward-fill small gaps in exog; return (endog, exog)."""
    df = df.copy()
    df[EXOG_COLS] = df[EXOG_COLS].ffill().bfill()
    df = df.dropna(subset=[TARGET_COL])
    df = df.asfreq("h")
    df[EXOG_COLS] = df[EXOG_COLS].ffill().bfill().fillna(0.0)
    return df[TARGET_COL], df[EXOG_COLS]


def fit(df: pd.DataFrame,
        order: tuple = (1, 1, 1),
        seasonal_order: tuple = (0, 0, 0, 0)) -> SARIMAX:
    """Fit SARIMAX. Small-sample defaults; grow seasonal_order once >14 days of PSI exist."""
    endog, exog = _prepare(df)
    if len(endog) < 10:
        raise ValueError(f"Not enough observations to fit ARIMAX: {len(endog)}")

    # Enable 24h seasonality once we have >=3 cycles
    if len(endog) >= 72 and seasonal_order == (0, 0, 0, 0):
        seasonal_order = (1, 0, 1, 24)

    model = SARIMAX(
        endog, exog=exog,
        order=order, seasonal_order=seasonal_order,
        enforce_stationarity=False, enforce_invertibility=False,
    )
    result = model.fit(disp=False, maxiter=300)
    log.info("ARIMAX fit — AIC=%.1f n=%d order=%s seasonal=%s",
             result.aic, len(endog), order, seasonal_order)
    return result


def forecast(result, exog_future: pd.DataFrame, steps: int = 72) -> pd.DataFrame:
    """Forecast with 95% CI. exog_future must have exactly `steps` rows."""
    exog_future = exog_future[EXOG_COLS].ffill().bfill().fillna(0.0)
    pred = result.get_forecast(steps=steps, exog=exog_future.iloc[:steps])
    out = pred.summary_frame(alpha=0.05).rename(columns={
        "mean": "psi_forecast",
        "mean_ci_lower": "ci_lower",
        "mean_ci_upper": "ci_upper",
    })[["psi_forecast", "ci_lower", "ci_upper"]]
    out.index = exog_future.iloc[:steps].index
    out.index.name = "timestamp"
    return out


def evaluate_in_sample(result) -> dict:
    """Simple in-sample fit diagnostics."""
    fitted = result.fittedvalues
    actual = result.model.endog.flatten() if hasattr(result.model, "endog") else result.data.endog
    err = actual - fitted
    return {
        "mae": float(np.mean(np.abs(err))),
        "rmse": float(np.sqrt(np.mean(err ** 2))),
        "aic": float(result.aic),
        "n_obs": int(len(actual)),
    }


def save(result, name: str = "arimax_latest") -> Path:
    path = MODEL_DIR / f"{name}.pkl"
    joblib.dump(result, path)
    return path


def load(name: str = "arimax_latest") -> Optional[object]:
    path = MODEL_DIR / f"{name}.pkl"
    return joblib.load(path) if path.exists() else None
