"""Stage 2 — ARIMAX (SARIMAX) model for Singapore PSI.

Target: hourly national PSI_24h (mean of the 5 NEA regions).
Exogenous: smoke transported from Sumatra / Kalimantan (fire FRP x wind alignment),
pooled regional fire load, local wind, rain scavenging, humidity.
In forecast mode, future fire FRP comes from the stage-1 fire model and future
weather from the Open-Meteo forecast.
"""
import logging
from pathlib import Path
from typing import Optional

import joblib
import numpy as np
import pandas as pd
from statsmodels.tsa.statespace.sarimax import SARIMAX

from backend.data_collection.feature_engineering import PSI_EXOG

log = logging.getLogger(__name__)

MODEL_DIR = Path(__file__).parent.parent.parent / "data" / "models"
MODEL_DIR.mkdir(parents=True, exist_ok=True)

EXOG_COLS = PSI_EXOG
TARGET_COL = "psi_24h"
ORDER = (2, 1, 1)


def _prepare(df: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame]:
    """Trim to the observed-PSI span on an hourly grid; gaps in PSI stay NaN (handled
    by the Kalman filter), small gaps in exog are filled."""
    first, last = df[TARGET_COL].first_valid_index(), df[TARGET_COL].last_valid_index()
    df = df.loc[first:last].asfreq("h")
    exog = df[EXOG_COLS].ffill().bfill().fillna(0.0)
    return df[TARGET_COL], exog


def warm_start_params(prev) -> Optional[pd.Series]:
    """Fitted params of a previously saved result, or None if it can't be read
    (e.g. an artifact pickled under an older feature set)."""
    if prev is None:
        return None
    try:
        return pd.Series(np.asarray(prev._results.params, dtype=float),
                         index=list(prev.model.param_names))
    except Exception as e:  # length mismatch, unpickling drift, ...
        log.warning("Ignoring unreadable ARIMAX warm-start artifact: %s", e)
        return None


def _align_start_params(start_params, param_names: list[str]) -> Optional[np.ndarray]:
    """statsmodels does not validate start_params length — a stale vector from a different
    feature set silently corrupts the fit. Use it only if it covers exactly these names."""
    if start_params is None:
        return None
    if isinstance(start_params, pd.Series):
        if list(start_params.index) == list(param_names):
            return start_params.to_numpy()
    elif len(start_params) == len(param_names):
        return np.asarray(start_params, dtype=float)
    log.warning("ARIMAX warm start doesn't match current parameters — fitting cold")
    return None


def fit(df: pd.DataFrame, order: tuple = ORDER, window_days: Optional[int] = None,
        start_params: Optional[pd.Series | np.ndarray] = None):
    """Fit SARIMAX on the last `window_days` of PSI (all history when None)."""
    endog, exog = _prepare(df)
    if window_days:
        cutoff = endog.index.max() - pd.Timedelta(days=window_days)
        endog, exog = endog[cutoff:], exog[cutoff:]
    if endog.notna().sum() < 48:
        raise ValueError(f"Not enough observations to fit ARIMAX: {endog.notna().sum()}")
    model = SARIMAX(endog, exog=exog, order=order,
                    enforce_stationarity=False, enforce_invertibility=False)
    start_params = _align_start_params(start_params, model.param_names)
    result = model.fit(disp=False, maxiter=300, start_params=start_params)
    log.info("ARIMAX fit — AIC=%.1f n=%d order=%s", result.aic, int(endog.notna().sum()), order)
    return result


def extend(result, df: pd.DataFrame):
    """Re-filter fixed parameters over (possibly newer) data without refitting."""
    endog, exog = _prepare(df)
    return result.apply(endog, exog=exog)


def future_exog(df: pd.DataFrame, steps: int = 72) -> pd.DataFrame:
    last = df[TARGET_COL].last_valid_index()
    return df.loc[df.index > last, EXOG_COLS].ffill().fillna(0.0).iloc[:steps]


def forecast(result, exog_future: pd.DataFrame, steps: int = 72) -> pd.DataFrame:
    """Forecast with 95% CI. exog_future must have at least `steps` rows."""
    exog_future = exog_future[EXOG_COLS].ffill().bfill().fillna(0.0).iloc[:steps]
    pred = result.get_forecast(steps=len(exog_future), exog=exog_future)
    out = pred.summary_frame(alpha=0.05).rename(columns={
        "mean": "psi_forecast",
        "mean_ci_lower": "ci_lower",
        "mean_ci_upper": "ci_upper",
    })[["psi_forecast", "ci_lower", "ci_upper"]]
    out = out.clip(lower=0)
    out.index = exog_future.index
    out.index.name = "timestamp"
    return out


def evaluate_in_sample(result) -> dict:
    resid = pd.Series(result.resid).iloc[24:].dropna()
    return {
        "mae": float(resid.abs().mean()),
        "rmse": float(np.sqrt((resid ** 2).mean())),
        "aic": float(result.aic),
        "n_obs": int(result.nobs),
    }


def save(result, name: str = "arimax_latest") -> Path:
    path = MODEL_DIR / f"{name}.pkl"
    joblib.dump(result, path)
    return path


def load(name: str = "arimax_latest") -> Optional[object]:
    path = MODEL_DIR / f"{name}.pkl"
    return joblib.load(path) if path.exists() else None
