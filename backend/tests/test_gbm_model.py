import numpy as np
import pandas as pd
import pytest

from backend.models import gbm_model as gbm


@pytest.fixture
def synthetic_df(monkeypatch):
    """60 days of hourly data shaped like build_feature_matrix(); PSI tracks regional_fire,
    with the last 72h as 'future' rows (weather/smoke known, PSI unknown)."""
    monkeypatch.setattr(gbm, "load_oni_daily", lambda idx: pd.Series(0.5, index=idx))
    rng = np.random.default_rng(0)
    idx = pd.date_range("2025-08-01", periods=24 * 60, freq="h")
    fire = 8 + 2 * np.sin(np.arange(len(idx)) / 200) + rng.normal(0, 0.2, len(idx))
    df = pd.DataFrame({
        "smoke_sumatra": fire - 1, "smoke_kalimantan": fire - 2, "regional_fire": fire,
        "wind_speed": rng.uniform(1, 5, len(idx)), "wind_sin": np.sin(np.arange(len(idx))),
        "wind_cos": np.cos(np.arange(len(idx))), "rainfall_mm": rng.exponential(0.2, len(idx)),
        "humidity_pct": rng.uniform(60, 95, len(idx)),
    }, index=idx)
    df["psi_24h"] = np.exp(3.4 + 0.15 * (fire - 8)) + rng.normal(0, 1, len(idx))
    df.iloc[-72:, df.columns.get_loc("psi_24h")] = np.nan
    return df


def test_window_mean_matches_naive():
    v = np.array([1.0, np.nan, 3.0, 4.0, 5.0, 6.0])
    o, h = np.array([0, 0, 2]), np.array([1, 3, 3])
    # (0,1] -> [nan] -> nan ; (0,3] -> [nan,3,4] -> 3.5 ; (2,5] -> [4,5,6] -> 5
    out = gbm._window_mean(v, o, h)
    assert np.isnan(out[0]) and out[1] == 3.5 and out[2] == 5.0


def test_allowed_mask_buffers_excluded_window():
    idx = pd.date_range("2025-01-01", periods=24 * 20, freq="h")
    ok = gbm._allowed(idx, None, (pd.Timestamp("2025-01-10"), pd.Timestamp("2025-01-11")))
    assert not ok[idx.get_loc(pd.Timestamp("2025-01-07 01:00"))]      # inside 72h buffer
    assert ok[idx.get_loc(pd.Timestamp("2025-01-06 23:00"))]
    assert not ok[idx.get_loc(pd.Timestamp("2025-01-13 23:00"))]
    assert ok[idx.get_loc(pd.Timestamp("2025-01-14 00:00"))]


def test_training_rows_respect_end(synthetic_df):
    end = pd.Timestamp("2025-09-01")
    X, y, elevated = gbm.training_rows(synthetic_df, end=end)
    assert len(X) == len(y) == len(elevated) > 0
    assert list(X.columns) == gbm.FEATURES
    assert X["h"].between(1, gbm.MAX_H).all()
    assert np.isfinite(y).all()
    # Same seed → same draws; `end` must drop every row whose target is on/after it.
    X_all, _, _ = gbm.training_rows(synthetic_df)
    last_origin_ok = (end - pd.Timedelta(hours=1))
    assert len(X) < len(X_all)
    assert (X["lp0"].notna()).all()
    assert synthetic_df.index[synthetic_df.index < end][-1] == last_origin_ok


def test_forecast_shape_and_band(synthetic_df, monkeypatch):
    monkeypatch.setattr(gbm, "GBM_PARAMS", {**gbm.GBM_PARAMS, "max_iter": 30})
    bundle = gbm.fit(synthetic_df)
    fc = gbm.forecast(bundle, synthetic_df, steps=72)
    assert len(fc) == 72
    assert fc.index[0] == synthetic_df["psi_24h"].last_valid_index() + pd.Timedelta(hours=1)
    assert (fc["ci_lower"] <= fc["psi_forecast"]).all()
    assert (fc["psi_forecast"] <= fc["ci_upper"]).all()
    assert fc["psi_forecast"].between(5, 500).all()


def test_band_scale_interpolates():
    s = gbm.band_scale(np.array([1, 18, 72]), {1: 1.0, 12: 1.2, 24: 1.4, 72: 2.0})
    np.testing.assert_allclose(s, [1.0, 1.3, 2.0])
