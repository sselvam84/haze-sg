"""Unit tests for fire-region assignment, FIRMS parsing/aggregation, ONI parsing and
fire-model features. Pure functions only — no network or database."""
import numpy as np
import pandas as pd
import pytest

from backend.data_collection import enso_client, firms_client
from backend.data_collection.feature_engineering import _dry_spell, fourier_doy
from backend.data_collection.fire_regions import (
    REGIONS, assign_region, bearing_from_sg, wind_alignment,
)


@pytest.mark.parametrize("name,lat,lon,expected", [
    ("Pekanbaru", 0.51, 101.45, "riau"),
    ("Dumai", 1.67, 101.45, "riau"),
    ("Jambi", -1.6, 103.6, "jambi"),
    ("Palembang", -2.99, 104.76, "south_sumatra"),
    ("Medan", 3.59, 98.67, "north_sumatra"),
    ("Kuala Lumpur", 3.14, 101.7, "peninsula"),
    ("Malacca", 2.19, 102.25, "peninsula"),
    ("Pontianak", -0.03, 109.33, "west_kalimantan"),
    ("Palangkaraya", -2.21, 113.92, "central_kalimantan"),
    ("Kuching", 1.55, 110.35, "malaysia_borneo"),
])
def test_assign_region_known_towns(name, lat, lon, expected):
    assert assign_region([lat], [lon])[0] == expected, name


def test_bearings_point_the_right_way():
    assert 230 < bearing_from_sg(*REGIONS["riau"]) < 270          # WSW
    assert 90 < bearing_from_sg(*REGIONS["west_kalimantan"]) < 125  # ESE


def test_wind_alignment_peaks_when_wind_comes_from_region():
    b = bearing_from_sg(*REGIONS["riau"])
    a = wind_alignment(np.array([b, b + 90, b + 180]), "riau")
    assert a[0] == pytest.approx(1.0)
    assert a[1] == pytest.approx(0.0, abs=1e-9)
    assert a[2] == 0.0


FIRMS_CSV = """latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,bright_ti5,frp,daynight,type
0.5,101.5,330.1,0.4,0.4,2019-09-13,0618,N,VIIRS,n,2,290.0,10.0,D,0
0.6,101.6,331.1,0.4,0.4,2019-09-13,0618,N,VIIRS,h,2,290.0,5.0,D,0
0.6,101.6,331.1,0.4,0.4,2019-09-13,0618,N,VIIRS,l,2,290.0,99.0,D,0
-2.2,113.9,340.0,0.4,0.4,2019-09-13,1830,N,VIIRS,n,2,290.0,20.0,N,0
-2.2,113.9,340.0,0.4,0.4,2019-09-13,1830,N,VIIRS,n,2,290.0,500.0,N,2
"""


def test_parse_and_aggregate_hotspots():
    df = firms_client.parse_hotspots(FIRMS_CSV, "VIIRS_SNPP_SP")
    assert len(df) == 3                       # low-confidence + static source dropped
    assert set(df["region"]) == {"riau", "central_kalimantan"}
    daily = firms_client.aggregate_region_daily(df, pd.Timestamp("2019-09-13").date(), "VIIRS_SNPP_SP")
    by = daily.set_index("region")
    assert by.loc["riau", "hotspot_count"] == 2 and by.loc["riau", "total_frp"] == 15.0
    assert by.loc["central_kalimantan", "total_frp"] == 20.0
    assert by.loc["jambi", "hotspot_count"] == 0  # zero-filled, not missing
    assert len(daily) == len(REGIONS) + 1


def test_parse_oni_centre_months():
    text = " SEAS  YR   TOTAL   ANOM\n  DJF 2026  26.50  -0.20\n  JAS 2026  29.12   2.16\n"
    df = enso_client.parse_oni(text)
    assert list(df["month"]) == [pd.Timestamp("2026-01-01"), pd.Timestamp("2026-08-01")]
    assert df["oni"].iloc[-1] == 2.16


def test_dry_spell_counts_consecutive_dry_days():
    p = pd.Series([5, 0, 0, 0.5, 3, 0])
    assert list(_dry_spell(p)) == [0, 1, 2, 3, 0, 1]


def test_fourier_doy_shape():
    f = fourier_doy(pd.date_range("2020-01-01", periods=10), k=3)
    assert f.shape == (10, 6)
    assert np.allclose(f["doy_sin1"] ** 2 + f["doy_cos1"] ** 2, 1)


def test_source_for_falls_back_to_noaa20_after_snpp_ends():
    from datetime import date

    avail = {
        "VIIRS_SNPP_SP": (date(2012, 1, 20), date(2026, 8, 31)),
        "VIIRS_SNPP_NRT": (date(2026, 9, 1), date(2026, 11, 2)),
        "VIIRS_NOAA20_SP": (date(2018, 4, 1), date(2026, 8, 31)),
        "VIIRS_NOAA20_NRT": (date(2026, 9, 1), date(2026, 12, 5)),
    }
    assert firms_client.source_for(date(2019, 9, 13), avail) == "VIIRS_SNPP_SP"
    assert firms_client.source_for(date(2026, 10, 1), avail) == "VIIRS_SNPP_NRT"
    assert firms_client.source_for(date(2026, 11, 3), avail) == "VIIRS_NOAA20_NRT"
    # Newer than every window (NRT lag): use the product still being updated.
    assert firms_client.source_for(date(2026, 12, 6), avail) == "VIIRS_NOAA20_NRT"
