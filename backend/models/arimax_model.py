"""ARIMAX model for PSI/PM2.5 forecast — primary production model."""
import numpy as np
import pandas as pd
import joblib
from pathlib import Path
from statsmodels.tsa.statespace.sarimax import SARIMAX
from typing import Optional

MODEL_DIR = Path(__file__).parent.parent.parent / "data" / "models"
MODEL_DIR.mkdir(parents=True, exist_ok=True)


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Encode wind direction as sin/cos, add seasonal dummies."""
    df = df.copy()
    wd_rad = np.deg2rad(df["wind_direction"])
    df["wind_sin"] = np.sin(wd_rad)
    df["wind_cos"] = np.cos(wd_rad)
    df["month"] = df.index.month
    df["hour"] = df.index.hour
    # Fire season flag: June–October
    df["fire_season"] = df["month"].isin([6, 7, 8, 9, 10]).astype(int)
    return df


def train(df: pd.DataFrame, target_col: str = "psi_national") -> SARIMAX:
    """
    Fit ARIMAX on df. Expected columns:
    psi_national, wind_speed, wind_direction, rainfall_mm,
    fire_hotspot_count, fire_radiative_power
    """
    df = build_features(df)
    endog = df[target_col]
    exog_cols = [
        "wind_speed", "wind_sin", "wind_cos",
        "rainfall_mm", "fire_hotspot_count", "fire_radiative_power",
        "fire_season",
    ]
    exog = df[exog_cols]

    model = SARIMAX(
        endog,
        exog=exog,
        order=(2, 1, 2),
        seasonal_order=(1, 0, 1, 24),
        enforce_stationarity=False,
        enforce_invertibility=False,
    )
    result = model.fit(disp=False, maxiter=200)
    return result


def save(result, name: str = "arimax_latest"):
    joblib.dump(result, MODEL_DIR / f"{name}.pkl")


def load(name: str = "arimax_latest") -> Optional[object]:
    path = MODEL_DIR / f"{name}.pkl"
    if path.exists():
        return joblib.load(path)
    return None


def forecast(result, exog_future: pd.DataFrame, steps: int = 72) -> pd.DataFrame:
    """Return forecast DataFrame with mean + 95% confidence interval."""
    pred = result.get_forecast(steps=steps, exog=exog_future)
    df_pred = pred.summary_frame(alpha=0.05)
    df_pred.rename(columns={"mean": "psi_forecast", "mean_ci_lower": "ci_lower",
                             "mean_ci_upper": "ci_upper"}, inplace=True)
    return df_pred[["psi_forecast", "ci_lower", "ci_upper"]]
