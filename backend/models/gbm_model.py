"""Direct multi-horizon gradient-boosting model for Singapore PSI (primary forecast).

Target: Δlog PSI = log PSI(t+h) − log PSI(t), for horizons h = 1..72 hours, with h itself a
feature (one pooled model rather than 72). Predicting the *change* from the current level
means the model's default is persistence; it moves away from it when the inputs (recent
trend, fires upwind, wind, incoming rain, season) say so. Blocked-CV backtest
(scripts/backtest_gbm.py --blocked): ~6–16% lower MAE than persistence at 6–72h, where the
hourly SARIMAX does not beat persistence beyond ~6h.

Three quantile models (2.5 / 50 / 97.5 %) give the median and a band whose width depends on
conditions; BAND_SCALE then widens it per horizon so it reaches 95% coverage out of sample
(raw quantile GBMs under-cover, ~85% at 48–72h).

Rows with elevated PSI are up-weighted (HAZE_WEIGHT) so the trees spend more capacity on
haze conditions; without it the model leans hard on mean reversion and under-predicts
haze persistence. Haze spikes (PSI > 100) are still under-predicted by the median — treat
the upper band, not the median, as the haze-risk signal.

Inputs at forecast time:
  * known at the origin t — PSI level and recent trend, current smoke-transport features,
    season, ENSO, hour of day;
  * over the window (t, t+h] — weather (Open-Meteo forecast in production, observed in
    training) and smoke transport driven by the stage-1 fire forecast.
"""
import logging
from pathlib import Path
from typing import Optional

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from backend.data_collection.feature_engineering import load_oni_daily

log = logging.getLogger(__name__)

MODEL_DIR = Path(__file__).parent.parent.parent / "data" / "models"
MODEL_DIR.mkdir(parents=True, exist_ok=True)

MODEL_NAME = "gbm_direct"     # forecasts.model_name
TARGET_COL = "psi_24h"
MAX_H = 72
QUANTILES = {"lo": 0.025, "mid": 0.5, "hi": 0.975}
SMOKE_COLS = ["smoke_sumatra", "smoke_kalimantan", "regional_fire"]
ELEVATED_PSI = 70.0   # rows with PSI above this at origin or target get HAZE_WEIGHT
HAZE_WEIGHT = 5.0
GBM_PARAMS = dict(max_iter=400, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=50,
                  l2_regularization=1.0, random_state=0)
# Log-scale band widening factor by horizon (hours), from blocked-CV conformity scores
# (95th pct of |log actual − log median| / half-band). Interpolated between knots.
# Re-derive with `python scripts/backtest_gbm.py --calibrate` after changing features.
BAND_SCALE = {1: 1.0, 3: 1.12, 6: 1.08, 12: 1.1, 24: 1.25, 36: 1.29, 48: 1.39, 60: 1.39, 72: 1.38}

ORIGIN_FEATURES = [
    "lp0", "d_lp_3h", "d_lp_24h", "d_lp_72h", "lp_mean_7d", "lp_max_7d",
    *SMOKE_COLS, "regional_fire_trend_3d", "hour_sgt", "doy_sin", "doy_cos", "oni",
]
WINDOW_FEATURES = [
    "h", *[f"{c}_at_h" for c in SMOKE_COLS], *[f"d_{c}" for c in SMOKE_COLS],
    "wind_speed_w", "wind_sin_w", "wind_cos_w", "log_rain_w", "humidity_w",
]
FEATURES = ORIGIN_FEATURES + WINDOW_FEATURES


# ── features ────────────────────────────────────────────────────────────────

def origin_table(df: pd.DataFrame) -> pd.DataFrame:
    """Per-hour features known at that hour. `df` = build_feature_matrix() output on a
    contiguous hourly UTC grid."""
    lp = np.log(df[TARGET_COL].clip(lower=1.0))
    out = pd.DataFrame(index=df.index)
    out["lp0"] = lp
    out["d_lp_3h"] = lp - lp.shift(3)
    out["d_lp_24h"] = lp - lp.shift(24)
    out["d_lp_72h"] = lp - lp.shift(72)
    out["lp_mean_7d"] = lp.rolling(168, min_periods=48).mean()
    out["lp_max_7d"] = lp.rolling(168, min_periods=48).max()
    for c in SMOKE_COLS:
        out[c] = df[c]
    out["regional_fire_trend_3d"] = df["regional_fire"] - df["regional_fire"].shift(72)
    out["hour_sgt"] = (df.index.hour + 8) % 24
    t = 2 * np.pi * df.index.dayofyear.values / 365.25
    out["doy_sin"], out["doy_cos"] = np.sin(t), np.cos(t)
    days = df.index.floor("D")
    oni = load_oni_daily(pd.DatetimeIndex(days.unique()))
    out["oni"] = oni.reindex(days).values
    return out


def _window_mean(values: np.ndarray, o: np.ndarray, h: np.ndarray) -> np.ndarray:
    """Mean of values over positions (o, o+h], ignoring NaN (NaN if the window is empty)."""
    filled = np.nan_to_num(values, nan=0.0)
    present = (~np.isnan(values)).astype(float)
    cs = np.concatenate([[0.0], np.cumsum(filled)])
    cn = np.concatenate([[0.0], np.cumsum(present)])
    total = cs[o + h + 1] - cs[o + 1]
    n = cn[o + h + 1] - cn[o + 1]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(n > 0, total / n, np.nan)


def design_matrix(df: pd.DataFrame, origins: np.ndarray, horizons: np.ndarray,
                  orig: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """One row per (origin position, horizon). Positions index df's hourly grid; o + h
    must stay inside it."""
    orig = origin_table(df) if orig is None else orig
    o, h = np.asarray(origins), np.asarray(horizons)
    X = orig.iloc[o].reset_index(drop=True)
    X["h"] = h
    for c in SMOKE_COLS:
        at_h = df[c].to_numpy()[o + h]
        X[f"{c}_at_h"] = at_h
        X[f"d_{c}"] = at_h - df[c].to_numpy()[o]
    for col, name in [("wind_speed", "wind_speed_w"), ("wind_sin", "wind_sin_w"),
                      ("wind_cos", "wind_cos_w"), ("humidity_pct", "humidity_w")]:
        X[name] = _window_mean(df[col].to_numpy(dtype=float), o, h)
    rain_mean = _window_mean(df["rainfall_mm"].to_numpy(dtype=float), o, h)
    X["log_rain_w"] = np.log1p(rain_mean * h)
    return X[FEATURES]


def _allowed(index: pd.DatetimeIndex, end: Optional[pd.Timestamp],
             exclude: Optional[tuple[pd.Timestamp, pd.Timestamp]]) -> np.ndarray:
    """Training mask: before `end`, and outside the `exclude` window (± MAX_H buffer so no
    training row overlaps a held-out origin's horizon)."""
    ok = np.ones(len(index), dtype=bool)
    if end is not None:
        ok &= index < end
    if exclude is not None:
        buf = pd.Timedelta(hours=MAX_H)
        ok &= ~((index >= exclude[0] - buf) & (index < exclude[1] + buf))
    return ok


def training_rows(df: pd.DataFrame, end: Optional[pd.Timestamp] = None,
                  exclude: Optional[tuple] = None, draws_per_origin: int = 3,
                  seed: int = 0) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """Every hour with observed PSI is an origin; each gets `draws_per_origin` random
    horizons in 1..72 whose target PSI is observed. Returns (X, y, elevated-row mask)."""
    rng = np.random.default_rng(seed)
    lp = np.log(df[TARGET_COL].clip(lower=1.0)).to_numpy()
    ok = ~np.isnan(lp)
    o = np.repeat(np.flatnonzero(ok[: len(df) - MAX_H]), draws_per_origin)
    h = rng.integers(1, MAX_H + 1, size=len(o))
    allowed = _allowed(df.index, end, exclude)
    keep = ok[o + h] & allowed[o + h] & allowed[o]
    o, h = o[keep], h[keep]
    y = lp[o + h] - lp[o]
    elevated = np.maximum(lp[o], lp[o + h]) > np.log(ELEVATED_PSI)
    return design_matrix(df, o, h), y, elevated


# ── fit / forecast ──────────────────────────────────────────────────────────

def fit(df: pd.DataFrame, end: Optional[pd.Timestamp] = None,
        exclude: Optional[tuple] = None, haze_weight: float = HAZE_WEIGHT) -> dict:
    """Fit the three quantile models. `end` / `exclude` restrict training for backtests."""
    X, y, elevated = training_rows(df, end=end, exclude=exclude)
    w = np.where(elevated, haze_weight, 1.0)
    models = {}
    for name, q in QUANTILES.items():
        m = HistGradientBoostingRegressor(loss="quantile", quantile=q, **GBM_PARAMS)
        models[name] = m.fit(X, y, sample_weight=w)
    log.info("GBM fit — %d rows (%d elevated), %d features", len(X), int(elevated.sum()), X.shape[1])
    return {"models": models, "features": FEATURES, "band_scale": dict(BAND_SCALE)}


def band_scale(h: np.ndarray, table: dict[int, float]) -> np.ndarray:
    knots = sorted(table)
    return np.interp(h, knots, [table[k] for k in knots])


def predict_dlog(bundle: dict, X: pd.DataFrame, calibrated: bool = True) -> pd.DataFrame:
    """Δlog quantiles (lo/mid/hi), sorted per row so the band never crosses the median,
    then widened by the per-horizon calibration factor."""
    raw = np.column_stack([bundle["models"][k].predict(X[bundle["features"]])
                           for k in ("lo", "mid", "hi")])
    raw.sort(axis=1)
    lo, mid, hi = raw.T
    if calibrated:
        s = band_scale(X["h"].to_numpy(), bundle["band_scale"])
        lo, hi = mid - s * (mid - lo), mid + s * (hi - mid)
    return pd.DataFrame({"lo": lo, "mid": mid, "hi": hi}, index=X.index)


def forecast(bundle: dict, df: pd.DataFrame, steps: int = MAX_H) -> pd.DataFrame:
    """Hourly forecast for the `steps` hours after the last observed PSI.
    Columns match arimax_model.forecast: psi_forecast, ci_lower, ci_upper."""
    cols = ["psi_forecast", "ci_lower", "ci_upper"]
    origin_ts = df[TARGET_COL].last_valid_index()
    if origin_ts is None:
        return pd.DataFrame(columns=cols)
    o = df.index.get_loc(origin_ts)
    steps = min(steps, len(df) - 1 - o)
    if steps <= 0:
        return pd.DataFrame(columns=cols)
    h = np.arange(1, steps + 1)
    q = predict_dlog(bundle, design_matrix(df, np.full(steps, o), h))
    level = float(df[TARGET_COL].iloc[o])
    return pd.DataFrame({
        "psi_forecast": level * np.exp(q["mid"].to_numpy()),
        "ci_lower": level * np.exp(q["lo"].to_numpy()),
        "ci_upper": level * np.exp(q["hi"].to_numpy()),
    }, index=df.index[o + h])


def save(bundle: dict, name: str = "gbm_latest") -> Path:
    path = MODEL_DIR / f"{name}.pkl"
    joblib.dump(bundle, path)
    return path


def load(name: str = "gbm_latest") -> Optional[dict]:
    path = MODEL_DIR / f"{name}.pkl"
    return joblib.load(path) if path.exists() else None
