"""Out-of-sample backtest of the direct multi-horizon GBM vs persistence.

Evaluated at daily origins (00 UTC = 08 SGT). Two training schemes:
  * default   — fit on targets before --test-start (strict forward test);
  * --blocked — fit on all data outside the test window ± 72h. Closest to production,
    which has seen every past haze episode; this is the headline number.
Two fire scenarios bracket the live system (which uses the stage-1 fire *forecast*):
  * oracle — smoke features over the horizon from observed FRP;
  * frozen — FRP held at the origin day's value (no fire foresight at all).
Weather over the horizon is observed (ERA5), not the forecast available at the time, so
results are slightly optimistic on rain/wind — same caveat as scripts/backtest.py.

Usage:
  python scripts/backtest_gbm.py --blocked                  # CV over episode years
  python scripts/backtest_gbm.py --test-start 2023-01-01    # strict forward test
  python scripts/backtest_gbm.py --calibrate                # print BAND_SCALE for gbm_model
"""
import argparse
import logging
import time
import warnings

import numpy as np
import pandas as pd

from backend.data_collection.feature_engineering import (
    build_feature_matrix, load_fire_frp, load_weather, smoke_features,
)
from backend.models import gbm_model as gbm

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("backtest_gbm")
warnings.filterwarnings("ignore", category=DeprecationWarning)

HORIZONS = (6, 24, 48, 72)
CALIB_HORIZONS = (1, 3, 6, 12, 24, 36, 48, 60, 72)
# Blocked-CV folds: each haze year (2019, 2023) held out once, plus quiet years.
CV_FOLDS = [("2017-01-01", "2018-01-01"), ("2019-01-01", "2020-01-01"),
            ("2021-01-01", "2022-01-01"), ("2023-01-01", "2024-01-01"),
            ("2024-01-01", None)]


def frozen_fire_smoke(origin: pd.Timestamp, wx: pd.DataFrame, frp: pd.DataFrame) -> pd.DataFrame:
    frp_p = frp.copy()
    frp_p.loc[frp_p.index > origin.floor("D")] = np.nan
    frp_p = frp_p.ffill()
    idx = pd.date_range(origin - pd.Timedelta(hours=48), origin + pd.Timedelta(hours=gbm.MAX_H), freq="h")
    return smoke_features(idx, wx, frp_p)


def run(df: pd.DataFrame, test_start: str, test_end: str | None, blocked: bool,
        horizons=HORIZONS, calibrated: bool = True) -> pd.DataFrame:
    psi = df[gbm.TARGET_COL]
    start = pd.Timestamp(test_start)
    end = pd.Timestamp(test_end) if test_end else psi.last_valid_index()
    t0 = time.time()
    bundle = gbm.fit(df, exclude=(start, end)) if blocked else gbm.fit(df, end=start)
    log.info("fold %s → %s: fit in %.0fs", start.date(), end.date(), time.time() - t0)

    origins = [ts for ts in pd.date_range(start, end - pd.Timedelta(hours=gbm.MAX_H), freq="24h")
               if pd.notna(psi.get(ts))]
    pos = np.array([df.index.get_loc(ts) for ts in origins])
    o = np.repeat(pos, len(horizons))
    h = np.tile(horizons, len(pos))
    X = gbm.design_matrix(df, o, h, orig=gbm.origin_table(df))

    # Frozen-fire variant: recompute the horizon smoke features per origin
    wx, frp = load_weather(), load_fire_frp()
    Xf = X.copy()
    for i, ts in enumerate(origins):
        sm = frozen_fire_smoke(ts, wx, frp)
        rows = Xf.index[i * len(horizons):(i + 1) * len(horizons)]
        tgt = [ts + pd.Timedelta(hours=int(k)) for k in horizons]
        for c in gbm.SMOKE_COLS:
            at_h = sm[c].reindex(tgt).to_numpy()
            Xf.loc[rows, f"{c}_at_h"] = at_h
            Xf.loc[rows, f"d_{c}"] = at_h - X.loc[rows, c].to_numpy()

    level = psi.to_numpy()[o]
    out = pd.DataFrame({"origin": df.index[o], "h": h, "level": level,
                        "actual": psi.to_numpy()[o + h], "fold": str(start.year)})
    for tag, M in (("oracle", X), ("frozen", Xf)):
        q = gbm.predict_dlog(bundle, M, calibrated=calibrated)
        out[f"gbm_{tag}"] = level * np.exp(q["mid"].to_numpy())
        out[f"lo_{tag}"] = level * np.exp(q["lo"].to_numpy())
        out[f"hi_{tag}"] = level * np.exp(q["hi"].to_numpy())
    return out.dropna(subset=["actual"])


def table(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for h, x in d.groupby("h"):
        p = (x.level - x.actual).abs().mean()
        g_or = (x.gbm_oracle - x.actual).abs().mean()
        g_fr = (x.gbm_frozen - x.actual).abs().mean()
        rows.append({"h": h, "n": len(x), "MAE_persist": p, "MAE_gbm_oracle": g_or,
                     "MAE_gbm_frozen": g_fr, "skill_frozen_%": 100 * (1 - g_fr / p),
                     "bias_frozen": (x.gbm_frozen - x.actual).mean(),
                     "cover95": ((x.actual >= x.lo_frozen) & (x.actual <= x.hi_frozen)).mean()})
    return pd.DataFrame(rows).set_index("h").round(2)


def summarize(out: pd.DataFrame, label: str) -> None:
    print(f"\n=== {label}: all origins ===\n{table(out).to_string()}")
    for thr in (70, 100):
        sub = out[out["actual"] > thr]
        if len(sub):
            print(f"\n=== {label}: targets with actual PSI > {thr} ===\n{table(sub).to_string()}")


def calibrate(df: pd.DataFrame) -> dict[int, float]:
    """95th percentile of the log-scale conformity score per horizon across CV folds."""
    res = pd.concat([run(df, a, b, blocked=True, horizons=CALIB_HORIZONS, calibrated=False)
                     for a, b in CV_FOLDS])
    la, lm = np.log(res["actual"]), np.log(res["gbm_frozen"])
    ll, lh = np.log(res["lo_frozen"]), np.log(res["hi_frozen"])
    with np.errstate(divide="ignore", invalid="ignore"):
        res["score"] = np.where(la >= lm, (la - lm) / (lh - lm), (lm - la) / (lm - ll))
    scale = {}
    for h, x in res.groupby("h"):
        s = float(np.nanquantile(x["score"], 0.95))
        scale[int(h)] = round(max(s, 1.0), 2)          # never narrow the raw band
        print(f"h={h:>2}  raw cover={((x.actual >= x.lo_frozen) & (x.actual <= x.hi_frozen)).mean():.3f}"
              f"  s95={s:.2f}  per-fold={x.groupby('fold').score.quantile(0.95).round(2).to_dict()}")
    return scale


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-start", default="2023-01-01")
    ap.add_argument("--test-end", default=None)
    ap.add_argument("--blocked", action="store_true", help="blocked CV over CV_FOLDS")
    ap.add_argument("--calibrate", action="store_true", help="derive gbm_model.BAND_SCALE")
    args = ap.parse_args()
    df = build_feature_matrix()

    if args.calibrate:
        print("\nBAND_SCALE =", calibrate(df))
    elif args.blocked:
        out = pd.concat([run(df, a, b, blocked=True) for a, b in CV_FOLDS])
        summarize(out, "GBM blocked CV (2017, 2019, 2021, 2023, 2024→)")
    else:
        out = run(df, args.test_start, args.test_end, blocked=False)
        summarize(out, f"GBM forward test {args.test_start} → {args.test_end or 'latest'}")


if __name__ == "__main__":
    main()
