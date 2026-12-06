import numpy as np
import pandas as pd

from backend.models import arimax_model

NAMES = ["wind_speed", "ar.L1", "ma.L1", "sigma2"]


def test_matching_series_is_used():
    sp = pd.Series([0.1, 0.5, -0.2, 3.0], index=NAMES)
    out = arimax_model._align_start_params(sp, NAMES)
    np.testing.assert_allclose(out, sp.to_numpy())


def test_stale_feature_set_is_rejected():
    # An extra exog from an older feature set must not be passed to the optimizer.
    sp = pd.Series([0.1, 0.2, 0.5, -0.2, 3.0], index=["old_feat"] + NAMES)
    assert arimax_model._align_start_params(sp, NAMES) is None


def test_reordered_names_are_rejected():
    sp = pd.Series([0.5, 0.1, -0.2, 3.0], index=["ar.L1", "wind_speed", "ma.L1", "sigma2"])
    assert arimax_model._align_start_params(sp, NAMES) is None


def test_bare_array_checked_by_length():
    assert arimax_model._align_start_params(np.zeros(5), NAMES) is None
    assert len(arimax_model._align_start_params(np.zeros(4), NAMES)) == 4


def test_unreadable_artifact_gives_none():
    assert arimax_model.warm_start_params(None) is None
    assert arimax_model.warm_start_params(object()) is None
