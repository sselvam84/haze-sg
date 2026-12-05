"""Feature matrices for the two-stage haze model.

Stage 1 — fire activity (daily, per source region):
    log1p(FRP) ~ seasonal cycle (planting/clearing calendar) + ENSO + local drought + AR terms

Stage 2 — Singapore PSI (hourly):
    PSI ~ smoke transported from each source region (FRP x wind alignment, lagged)
          + local rain scavenging + ventilation + AR terms

Conventions: hourly data indexed by naive UTC timestamps; daily fire/region-weather
data indexed by UTC day (see firms_client.aggregate_region_daily).
"""
import time

import numpy as np
import pandas as pd
from sqlalchemy.exc import InterfaceError, OperationalError

from backend.data_collection.fire_regions import KEY_REGIONS, SOURCE_GROUPS, wind_alignment
from backend.utils.database import engine

COMPASS_REGIONS = ["north", "south", "east", "west", "central"]

# Raw table reads are cached per process: one model cycle reads the same tables many times
# over a high-latency link. The scheduler calls clear_cache() at the start of every cycle.
_CACHE: dict[str, pd.DataFrame] = {}


def clear_cache() -> None:
    _CACHE.clear()


def _read_sql(sql: str, attempts: int = 4) -> pd.DataFrame:
    if sql not in _CACHE:
        for attempt in range(attempts):
            try:
                _CACHE[sql] = pd.read_sql(sql, engine)
                break
            except (OperationalError, InterfaceError):
                if attempt == attempts - 1:
                    raise
                engine.dispose()
                time.sleep(5 * (attempt + 1))
    return _CACHE[sql].copy()
ONI_LAG_MONTHS = 2   # ONI for centre month m is published ~early month m+2


# ── loaders ─────────────────────────────────────────────────────────────────

def load_psi(region: str = "national") -> pd.DataFrame:
    """Hourly PSI. 'national' = mean of the 5 compass regions (NEA's own 'national'
    field is only present in older payloads, so it is ignored for consistency)."""
    df = _read_sql("SELECT timestamp, region, psi_24h, pm25_1h FROM psi_readings")
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    if region == "national":
        df = df[df["region"].isin(COMPASS_REGIONS)]
        return df.groupby("timestamp")[["psi_24h", "pm25_1h"]].mean().reset_index()
    return df[df["region"] == region].drop(columns=["region"]).sort_values("timestamp")


def load_weather() -> pd.DataFrame:
    df = _read_sql("SELECT timestamp, wind_speed, wind_direction, rainfall_mm, "
                   "temperature_c, humidity_pct FROM weather")
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df.sort_values("timestamp").drop_duplicates("timestamp")


def load_fire_frp() -> pd.DataFrame:
    """Daily total FRP, wide (date x region). Days never fetched are NaN; short gaps
    (satellite outages) are interpolated in log space."""
    df = _read_sql("SELECT date, region, total_frp FROM fire_region_daily")
    if df.empty:
        return pd.DataFrame(columns=KEY_REGIONS)
    df["date"] = pd.to_datetime(df["date"])
    wide = df.pivot_table(index="date", columns="region", values="total_frp", aggfunc="sum")
    fetched = pd.to_datetime(_read_sql("SELECT DISTINCT date FROM fire_fetch_log")["date"])
    full = pd.date_range(wide.index.min(), wide.index.max(), freq="D")
    wide = wide.reindex(full)
    wide.loc[wide.index.isin(fetched)] = wide.loc[wide.index.isin(fetched)].fillna(0.0)
    wide = np.expm1(np.log1p(wide).interpolate(limit=5, limit_area="inside"))
    wide.index.name = "date"
    return wide


def load_region_weather() -> pd.DataFrame:
    df = _read_sql("SELECT date, region, precip_mm, tmax_c, rh_mean FROM region_weather_daily")
    df["date"] = pd.to_datetime(df["date"])
    return df


def load_oni_daily(index: pd.DatetimeIndex) -> pd.Series:
    """ONI as known on each day (lagged by publication delay), forward-filled."""
    oni = _read_sql("SELECT month, oni FROM enso_monthly ORDER BY month")
    oni["month"] = pd.to_datetime(oni["month"]) + pd.DateOffset(months=ONI_LAG_MONTHS)
    s = oni.set_index("month")["oni"]
    return s.reindex(s.index.union(index)).ffill().reindex(index)


# ── stage 1: fire matrix ────────────────────────────────────────────────────

def fourier_doy(index: pd.DatetimeIndex, k: int = 3) -> pd.DataFrame:
    """Annual Fourier terms. K=3 captures the bimodal Sumatran calendar (Feb–Mar clearing
    burn, then the main Jun–Oct dry-season burn before planting)."""
    t = 2 * np.pi * index.dayofyear.values / 365.25
    return pd.DataFrame({**{f"doy_sin{i}": np.sin(i * t) for i in range(1, k + 1)},
                         **{f"doy_cos{i}": np.cos(i * t) for i in range(1, k + 1)}}, index=index)


def _dry_spell(precip: pd.Series, threshold: float = 1.0) -> pd.Series:
    """Consecutive days with < threshold mm rain (capped at 90)."""
    dry = (precip.fillna(0) < threshold).astype(int)
    run = dry.groupby((dry == 0).cumsum()).cumsum()
    return run.clip(upper=90)


FIRE_EXOG = (
    [f"doy_sin{i}" for i in range(1, 4)] + [f"doy_cos{i}" for i in range(1, 4)]
    + ["oni", "oni_pos_x_season", "log_precip_7d", "log_precip_30d", "dry_spell", "rh_mean_7d"]
)


def build_fire_matrix(region: str, end: pd.Timestamp | None = None) -> pd.DataFrame:
    """Daily matrix for one source region: target `y` = log1p(FRP) plus FIRE_EXOG.

    Rows extend past the last fire observation as far as region weather (incl. the
    16-day forecast) is available, giving the future exog for forecasting.
    """
    frp = load_fire_frp()
    wx = load_region_weather()
    wx = wx[wx["region"] == region].set_index("date").sort_index()
    idx = pd.date_range(min(frp.index.min(), wx.index.min()), end or wx.index.max(), freq="D")
    df = pd.DataFrame(index=idx)
    df["frp"] = frp[region] if region in frp else np.nan
    df["y"] = np.log1p(df["frp"])

    p = wx["precip_mm"].reindex(idx)
    df["log_precip_7d"] = np.log1p(p.rolling(7, min_periods=5).sum())
    df["log_precip_30d"] = np.log1p(p.rolling(30, min_periods=20).sum())
    df["dry_spell"] = _dry_spell(p)
    df["rh_mean_7d"] = wx["rh_mean"].reindex(idx).rolling(7, min_periods=5).mean()

    df = df.join(fourier_doy(idx))
    df["oni"] = load_oni_daily(idx).values
    # El Niño amplifies the dry-season peak: interaction with the main annual harmonic,
    # phased to peak around mid-September (doy ~258)
    season = np.cos(2 * np.pi * (idx.dayofyear.values - 258) / 365.25)
    df["oni_pos_x_season"] = df["oni"].clip(lower=0) * np.clip(season, 0, None)
    df.index.name = "date"
    return df


# ── stage 2: PSI matrix ─────────────────────────────────────────────────────

PSI_EXOG = [
    "smoke_sumatra", "smoke_kalimantan", "regional_fire",
    "wind_speed", "wind_sin", "wind_cos",
    "log_rain_6h", "humidity_pct",
]


def smoke_features(hourly_index: pd.DatetimeIndex, wx: pd.DataFrame,
                   frp_daily: pd.DataFrame) -> pd.DataFrame:
    """Transport features on an hourly UTC grid.

    For region r at hour t:  smoke_r(t) = align_r(wind_24h(t)) * FRP_r(2-day mean ending day-1)
    where align_r = cos(angle between where the wind comes from and the SG→r bearing),
    clipped at 0, using the 24h vector-mean wind (smoke takes ~1–2 days to arrive).
    Group features are log1p(sum over the group's regions).
    """
    wx = wx.set_index("timestamp").reindex(hourly_index)
    rad = np.deg2rad(wx["wind_direction"])
    # vector mean of the "from" direction, weighted by speed
    u = (wx["wind_speed"] * np.sin(rad)).rolling(24, min_periods=6).mean()
    v = (wx["wind_speed"] * np.cos(rad)).rolling(24, min_periods=6).mean()
    wind_from_24h = (np.degrees(np.arctan2(u, v)) + 360) % 360

    frp = frp_daily.reindex(columns=KEY_REGIONS).fillna(0.0)
    frp_lag = frp.rolling(2, min_periods=1).mean().shift(1)     # days d-2..d-1
    day = hourly_index.floor("D")
    frp_h = frp_lag.reindex(day)
    frp_h.index = hourly_index

    out = pd.DataFrame(index=hourly_index)
    for group, regions in SOURCE_GROUPS.items():
        total = sum(wind_alignment(wind_from_24h, r) * frp_h[r].values for r in regions)
        out[f"smoke_{group}"] = np.log1p(total)
    out["regional_fire"] = np.log1p(frp_h[KEY_REGIONS].sum(axis=1))  # pooled background haze
    return out


def build_feature_matrix(region: str = "national",
                         frp_override: pd.DataFrame | None = None) -> pd.DataFrame:
    """Hourly df indexed by UTC timestamp: psi_24h/pm25_1h targets + PSI_EXOG.

    Extends to the end of the weather forecast. `frp_override` (date x region) lets the
    caller splice fire-model forecasts over future days.
    """
    psi = load_psi(region)
    wx = load_weather()
    frp = load_fire_frp()
    if frp_override is not None:
        last_obs = frp.dropna(how="all").index.max() if not frp.empty else None
        future = frp_override if last_obs is None else frp_override[frp_override.index > last_obs]
        frp = pd.concat([frp[frp.index <= last_obs] if last_obs is not None else frp, future])

    psi["timestamp"] = psi["timestamp"].dt.floor("h")
    idx = pd.date_range(wx["timestamp"].min(), wx["timestamp"].max(), freq="h")
    df = pd.DataFrame(index=idx)
    df = df.join(psi.groupby("timestamp")[["psi_24h", "pm25_1h"]].mean())
    w = wx.set_index("timestamp").reindex(idx)
    df = df.join(w)

    wd_rad = np.deg2rad(df["wind_direction"])
    df["wind_sin"] = np.sin(wd_rad)
    df["wind_cos"] = np.cos(wd_rad)
    df["log_rain_6h"] = np.log1p(df["rainfall_mm"].rolling(6, min_periods=1).sum())
    df = df.join(smoke_features(idx, wx, frp))
    df.index.name = "timestamp"
    return df


if __name__ == "__main__":
    df = build_feature_matrix()
    print(df.dropna(subset=["psi_24h"]).tail(5).T)
    print("Shape:", df.shape, "PSI not-null:", df["psi_24h"].notna().sum())
