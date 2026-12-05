"""Rolling-origin backtest for the fire model (stage 1) and PSI model (stage 2).

Parameters are fit once on data before TEST_START, then held fixed while the Kalman
filter is re-run up to each forecast origin (statsmodels `apply`) — i.e. a genuine
out-of-sample test of the fitted structure, without paying for a refit per origin.

Caveats (documented in output):
  * Weather inputs over the forecast horizon are the *observed* values (ERA5), not the
    forecast that would have been available at the time — slightly optimistic.
  * PSI backtest runs two fire scenarios over the horizon: observed FRP ("oracle")
    and FRP frozen at the origin day ("persistence"), which brackets the real system.

Usage:  python scripts/backtest.py [--test-start 2023-01-01]
"""
import argparse
import logging

import numpy as np
import pandas as pd

from backend.data_collection.feature_engineering import (
    FIRE_EXOG, build_feature_matrix, build_fire_matrix, load_fire_frp, load_weather, smoke_features,
)
from backend.data_collection.fire_regions import KEY_REGIONS
from backend.models import arimax_model, fire_model

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("backtest")


def backtest_fire(test_start: str, step_days: int = 7, horizon: int = 7) -> pd.DataFrame:
    rows = []
    for region in KEY_REGIONS:
        df = build_fire_matrix(region)
        train = df[df.index < test_start]
        res = fire_model.fit_region(train)
        last_obs = df["y"].last_valid_index()
        exog = df[FIRE_EXOG].ffill().bfill()
        y = df["y"]
        origins = pd.date_range(test_start, last_obs - pd.Timedelta(days=horizon), freq=f"{step_days}D")
        for o in origins:
            ctx = o - pd.Timedelta(days=180)          # enough context for the ARMA state
            r = res.apply(y[ctx:o].asfreq("D"), exog=exog[ctx:o])
            fut = exog[o + pd.Timedelta(days=1): o + pd.Timedelta(days=horizon)]
            pred = r.get_forecast(steps=len(fut), exog=fut).predicted_mean.values
            actual = y.reindex(fut.index).values
            for h in range(len(fut)):
                rows.append({"region": region, "origin": o, "h": h + 1, "pred": pred[h],
                             "persist": y[o], "actual": actual[h]})
    out = pd.DataFrame(rows).dropna()
    out["err_model"] = (out["pred"] - out["actual"]).abs()
    out["err_persist"] = (out["persist"] - out["actual"]).abs()
    return out


def backtest_psi(test_start: str, step_hours: int = 24, horizon: int = 72) -> pd.DataFrame:
    df = build_feature_matrix()
    train = df[df.index < test_start]
    log.info("Fitting PSI model on %d hourly obs before %s…", train["psi_24h"].notna().sum(), test_start)
    res = arimax_model.fit(train)
    log.info("PSI params:\n%s", res.params.round(4).to_string())

    endog, exog_oracle = arimax_model._prepare(df)
    wx = load_weather()
    frp = load_fire_frp()
    origins = pd.date_range(pd.Timestamp(test_start) + pd.Timedelta(hours=72),
                            endog.last_valid_index() - pd.Timedelta(hours=horizon),
                            freq=f"{step_hours}h")
    rows = []
    for o in origins:
        if pd.isna(endog.get(o)):
            continue
        ctx = o - pd.Timedelta(days=30)               # enough context for the ARIMA state
        r = res.apply(endog[ctx:o], exog=exog_oracle[ctx:o])
        hz = pd.date_range(o + pd.Timedelta(hours=1), periods=horizon, freq="h")
        fut_oracle = exog_oracle.reindex(hz)
        # Fire persistence: FRP after the origin day held at the origin day's value
        frp_p = frp.copy()
        od = o.floor("D")
        frp_p.loc[frp_p.index > od] = np.nan
        frp_p = frp_p.ffill()
        sm = smoke_features(pd.date_range(o - pd.Timedelta(hours=48), hz[-1], freq="h"), wx, frp_p)
        fut_persist = fut_oracle.copy()
        for c in sm.columns:
            fut_persist[c] = sm[c].reindex(hz).values
        p_or = r.get_forecast(steps=horizon, exog=fut_oracle).predicted_mean.values
        p_pe = r.get_forecast(steps=horizon, exog=fut_persist).predicted_mean.values
        actual = endog.reindex(hz).values
        for h in (6, 24, 48, 72):
            rows.append({"origin": o, "h": h, "actual": actual[h - 1], "persist": endog[o],
                         "fire_oracle": p_or[h - 1], "fire_persist": p_pe[h - 1]})
    out = pd.DataFrame(rows).dropna()
    for c in ("persist", "fire_oracle", "fire_persist"):
        out[f"err_{c}"] = (out[c] - out["actual"]).abs()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-start", default="2023-01-01")
    ap.add_argument("--skip-fire", action="store_true")
    ap.add_argument("--skip-psi", action="store_true")
    args = ap.parse_args()

    if not args.skip_fire:
        f = backtest_fire(args.test_start)
        print("\n=== Fire model — MAE of log1p(FRP), out-of-sample from", args.test_start, "===")
        print(f.groupby(["region", "h"])[["err_model", "err_persist"]].mean().unstack("h").round(2).to_string())
        print("\nAll regions, by horizon (days):")
        print(f.groupby("h")[["err_model", "err_persist"]].mean().round(3).to_string())

    if not args.skip_psi:
        p = backtest_psi(args.test_start)
        print("\n=== PSI model — MAE (PSI points), out-of-sample from", args.test_start, "===")
        print("persist = last observed PSI; fire_oracle = observed future fires; "
              "fire_persist = fires frozen at origin")
        print(p.groupby("h")[["err_persist", "err_fire_oracle", "err_fire_persist"]].mean().round(2).to_string())
        haze = p[p["actual"] > 100]
        if len(haze):
            print(f"\nHaze hours only (actual PSI > 100, n={len(haze)}):")
            print(haze.groupby("h")[["err_persist", "err_fire_oracle", "err_fire_persist"]].mean().round(2).to_string())


if __name__ == "__main__":
    main()
