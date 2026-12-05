"""Fire source regions for transboundary haze reaching Singapore.

Every FIRMS detection inside the SE Asia bbox is assigned to one region. The
boundaries are deliberately coarse (straight lines / boxes, not province shapefiles):
the model only needs to separate the peat & plantation belts that historically drive
Singapore haze — Riau, Jambi, South Sumatra (SW-monsoon upwind) and West / Central
Kalimantan (upwind under SE winds) — from everything else.

Region centroids double as the points where daily drought (rain) is measured and as
the origin of the Singapore-bound bearing used by the transport features.
"""
import numpy as np
import pandas as pd

SG_LAT, SG_LON = 1.3521, 103.8198

# name -> (centroid lat, centroid lon); centroids sit on the main peat/plantation areas
REGIONS: dict[str, tuple[float, float]] = {
    "riau": (0.6, 101.9),
    "jambi": (-1.5, 103.4),
    "south_sumatra": (-3.0, 104.8),
    "north_sumatra": (3.0, 98.9),
    "other_sumatra": (-3.5, 102.0),
    "west_kalimantan": (-0.5, 110.0),
    "central_kalimantan": (-2.2, 113.5),
    "other_kalimantan": (-1.5, 116.0),
    "malaysia_borneo": (3.0, 113.5),
    "peninsula": (4.0, 101.8),
}

# Regions with their own fire model and smoke-transport features
KEY_REGIONS = ["riau", "jambi", "south_sumatra", "west_kalimantan", "central_kalimantan"]

# Groups used as PSI-model exogenous inputs (smoke arriving from the same direction)
SOURCE_GROUPS: dict[str, list[str]] = {
    "sumatra": ["riau", "jambi", "south_sumatra"],
    "kalimantan": ["west_kalimantan", "central_kalimantan"],
}

# Malacca Strait centreline (lon, lat) — north-east of it is the Malay Peninsula
_STRAIT_LON = np.array([98.7, 100.6, 102.0, 103.4, 104.6])
_STRAIT_LAT = np.array([5.3, 3.0, 1.9, 1.3, 1.25])
# Indonesia / Malaysia land border across Borneo (lon, lat) — north of it is Sarawak/Sabah
_BORNEO_LON = np.array([109.6, 111.0, 113.0, 114.6, 115.6, 117.6])
_BORNEO_LAT = np.array([1.9, 1.0, 1.4, 2.2, 4.0, 4.2])


def assign_region(lat: np.ndarray | pd.Series, lon: np.ndarray | pd.Series) -> np.ndarray:
    """Vectorised lat/lon -> region name."""
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    out = np.full(lat.shape, "other", dtype=object)

    borneo = lon >= 108.5
    malaysia_borneo = borneo & (lat > np.interp(lon, _BORNEO_LON, _BORNEO_LAT))
    kalimantan = borneo & ~malaysia_borneo

    peninsula = (~borneo) & (
        ((lat > 6.0) & (lon > 98.0))
        | ((lon >= 98.7) & (lon <= 104.6) & (lat > np.interp(lon, _STRAIT_LON, _STRAIT_LAT)))
    )
    sumatra = (~borneo) & (~peninsula) & (lon < 108.5)

    out[malaysia_borneo] = "malaysia_borneo"
    out[kalimantan & (lon < 111.2)] = "west_kalimantan"
    out[kalimantan & (lon >= 111.2) & (lon < 114.8) & (lat < 0.8)] = "central_kalimantan"
    out[kalimantan & (out == "other")] = "other_kalimantan"

    out[peninsula] = "peninsula"

    north_sum = sumatra & (lat >= 1.0) & (lon < 100.4)
    riau = sumatra & ~north_sum & (lat > -1.1) & (lat < 2.9) & (
        ((lat >= 1.2) & (lon >= 100.0)) | (lon >= 100.6)
    )
    jambi = sumatra & ~riau & (lat <= -0.8) & (lat > -2.2) & (lon >= 101.2) & (lon < 104.6)
    south_sum = sumatra & ~riau & ~jambi & (lat <= -1.6) & (lat > -4.2) & (lon >= 102.8)
    out[sumatra] = "other_sumatra"
    out[north_sum] = "north_sumatra"
    out[riau] = "riau"
    out[jambi] = "jambi"
    out[south_sum] = "south_sumatra"
    return out


def bearing_from_sg(lat: float, lon: float) -> float:
    """Compass bearing (deg, 0=N, clockwise) from Singapore to a point."""
    phi1, phi2 = np.radians(SG_LAT), np.radians(lat)
    dlon = np.radians(lon - SG_LON)
    x = np.sin(dlon) * np.cos(phi2)
    y = np.cos(phi1) * np.sin(phi2) - np.sin(phi1) * np.cos(phi2) * np.cos(dlon)
    return float((np.degrees(np.arctan2(x, y)) + 360) % 360)


def wind_alignment(wind_from_deg: np.ndarray | pd.Series, region: str) -> np.ndarray:
    """How directly the wind blows from `region` towards Singapore, in [0, 1].

    Met convention: wind_from_deg is where the wind comes FROM. Smoke from a region
    reaches Singapore when that direction matches the bearing SG -> region.
    """
    b = bearing_from_sg(*REGIONS[region])
    return np.clip(np.cos(np.radians(np.asarray(wind_from_deg, dtype=float) - b)), 0.0, None)


def group_bearing(group: str) -> float:
    """Circular-mean bearing from SG to a source group's regions."""
    bs = np.radians([bearing_from_sg(*REGIONS[r]) for r in SOURCE_GROUPS[group]])
    return float((np.degrees(np.arctan2(np.sin(bs).mean(), np.cos(bs).mean())) + 360) % 360)
