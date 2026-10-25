"""Join PSI + weather + fire data into an hourly feature matrix for modelling."""
import numpy as np
import pandas as pd
from backend.utils.database import engine


def load_psi(region: str = "national") -> pd.DataFrame:
    """Return hourly PSI series for a given region. If region='national', averages regions."""
    df = pd.read_sql("SELECT timestamp, region, psi_24h, pm25_1h FROM psi_readings", engine)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    if region == "national":
        g = df.groupby("timestamp")[["psi_24h", "pm25_1h"]].mean().reset_index()
        g["region"] = "national"
        return g
    return df[df["region"] == region].sort_values("timestamp")


def load_weather() -> pd.DataFrame:
    df = pd.read_sql("SELECT * FROM weather", engine)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df.sort_values("timestamp")


def load_fire_daily() -> pd.DataFrame:
    try:
        df = pd.read_sql("SELECT * FROM fire_daily", engine)
        df["date"] = pd.to_datetime(df["date"])
        return df.sort_values("date")
    except Exception:
        return pd.DataFrame(columns=["date", "hotspot_count", "total_frp", "mean_frp"])


def build_feature_matrix(region: str = "national") -> pd.DataFrame:
    """Return hourly df indexed by timestamp with PSI target + exogenous features.

    Columns:
      psi_24h, pm25_1h (targets)
      wind_speed, wind_direction, wind_sin, wind_cos
      rainfall_mm, temperature_c, humidity_pct
      fire_hotspot_count, fire_radiative_power
      month, hour, fire_season (seasonal indicators)
    """
    psi = load_psi(region)
    wx = load_weather()
    fire = load_fire_daily()

    # Align PSI timestamps to hour grain
    psi["timestamp"] = psi["timestamp"].dt.floor("h")
    wx["timestamp"] = wx["timestamp"].dt.floor("h")

    df = pd.merge(wx, psi.drop(columns=["region"], errors="ignore"),
                  on="timestamp", how="left")

    # Fire features broadcast daily -> hourly
    if not fire.empty:
        fire["date"] = fire["date"].dt.floor("D")
        df["date"] = df["timestamp"].dt.floor("D")
        df = df.merge(fire[["date", "hotspot_count", "total_frp"]], on="date", how="left")
        df = df.rename(columns={"hotspot_count": "fire_hotspot_count",
                                 "total_frp": "fire_radiative_power"})
        df = df.drop(columns=["date"])
    else:
        df["fire_hotspot_count"] = 0
        df["fire_radiative_power"] = 0.0

    df["fire_hotspot_count"] = df["fire_hotspot_count"].fillna(0)
    df["fire_radiative_power"] = df["fire_radiative_power"].fillna(0.0)

    # Encode wind direction
    wd_rad = np.deg2rad(df["wind_direction"].fillna(0))
    df["wind_sin"] = np.sin(wd_rad)
    df["wind_cos"] = np.cos(wd_rad)

    # Seasonal indicators
    df["month"] = df["timestamp"].dt.month
    df["hour"] = df["timestamp"].dt.hour
    df["fire_season"] = df["month"].isin([6, 7, 8, 9, 10]).astype(int)

    df = df.set_index("timestamp").sort_index()
    return df


if __name__ == "__main__":
    df = build_feature_matrix()
    print(df.tail(10))
    print("Shape:", df.shape)
    print("PSI not-null:", df["psi_24h"].notna().sum())
