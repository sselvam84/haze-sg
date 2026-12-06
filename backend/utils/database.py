"""Database layer — time-series storage for haze/weather/fire data.

Uses Postgres (Supabase) when DATABASE_URL is set in .env, otherwise falls back
to a local SQLite file for development.
"""
from pathlib import Path
from datetime import datetime
from sqlalchemy import (
    create_engine, Column, Integer, Float, String, DateTime, Index, UniqueConstraint
)
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from sqlalchemy.pool import NullPool
import os
import time

import backend  # noqa: F401  (loads .env before DATABASE_URL is read)

DATA_DIR = Path(__file__).parent.parent.parent / "data"
try:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
except OSError:  # read-only filesystem (Vercel serverless) — Postgres only there
    pass
DEFAULT_DB_PATH = DATA_DIR / "haze_sg.db"

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH}")

Base = declarative_base()


class PSIReading(Base):
    """Hourly PSI/PM2.5 readings per region (national + 5 compass regions)."""
    __tablename__ = "psi_readings"
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, nullable=False, index=True)
    region = Column(String(16), nullable=False, index=True)  # national, north, south, east, west, central
    psi_24h = Column(Float)
    pm25_1h = Column(Float)
    pm10_1h = Column(Float)
    __table_args__ = (
        UniqueConstraint("timestamp", "region", name="uq_psi_time_region"),
    )


class WeatherReading(Base):
    """Hourly weather for Singapore (point obs)."""
    __tablename__ = "weather"
    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, nullable=False, unique=True, index=True)
    wind_speed = Column(Float)       # m/s
    wind_direction = Column(Float)   # degrees from (met convention)
    rainfall_mm = Column(Float)
    temperature_c = Column(Float)
    humidity_pct = Column(Float)
    source = Column(String(32), default="open-meteo")


class FireHotspot(Base):
    """Individual fire detections from NASA FIRMS (recent window only — used for the map).

    Full history is kept only as daily per-region aggregates (FireRegionDaily) to stay
    within Supabase free-tier storage.
    """
    __tablename__ = "fire_hotspots"
    id = Column(Integer, primary_key=True)
    acq_datetime = Column(DateTime, nullable=False, index=True)   # UTC
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    brightness = Column(Float)
    frp = Column(Float)              # fire radiative power (MW)
    confidence = Column(String(16))
    source = Column(String(32))      # VIIRS_SNPP_NRT, VIIRS_SNPP_SP
    region = Column(String(32), index=True)
    __table_args__ = (
        UniqueConstraint("acq_datetime", "latitude", "longitude", "source", name="uq_hotspot"),
    )


class FireRegionDaily(Base):
    """Daily fire activity per source region (SGT calendar day), VIIRS S-NPP."""
    __tablename__ = "fire_region_daily"
    id = Column(Integer, primary_key=True)
    date = Column(DateTime, nullable=False, index=True)
    region = Column(String(32), nullable=False, index=True)
    hotspot_count = Column(Integer, default=0)
    total_frp = Column(Float, default=0.0)
    source = Column(String(32))
    __table_args__ = (
        UniqueConstraint("date", "region", name="uq_fire_region_day"),
    )


class FireFetchLog(Base):
    """Which (date, source) FIRMS pulls have completed — lets backfills resume and
    distinguishes 'no fires that day' from 'not fetched yet'."""
    __tablename__ = "fire_fetch_log"
    id = Column(Integer, primary_key=True)
    date = Column(DateTime, nullable=False)
    source = Column(String(32), nullable=False)
    n_detections = Column(Integer, default=0)
    fetched_at = Column(DateTime, default=datetime.utcnow)
    __table_args__ = (
        UniqueConstraint("date", "source", name="uq_fire_fetch"),
    )


class RegionWeatherDaily(Base):
    """Daily weather at each fire source region's centroid (drought → fire risk)."""
    __tablename__ = "region_weather_daily"
    id = Column(Integer, primary_key=True)
    date = Column(DateTime, nullable=False, index=True)
    region = Column(String(32), nullable=False, index=True)
    precip_mm = Column(Float)
    tmax_c = Column(Float)
    rh_mean = Column(Float)
    source = Column(String(32))      # open-meteo-archive / open-meteo-forecast
    __table_args__ = (
        UniqueConstraint("date", "region", name="uq_region_wx_day"),
    )


class EnsoMonthly(Base):
    """NOAA Oceanic Niño Index (3-month running SST anomaly, centred month)."""
    __tablename__ = "enso_monthly"
    id = Column(Integer, primary_key=True)
    month = Column(DateTime, nullable=False, unique=True)
    oni = Column(Float)


class FireForecast(Base):
    """Fire-activity model forecasts per region (daily)."""
    __tablename__ = "fire_forecasts"
    id = Column(Integer, primary_key=True)
    issued_at = Column(DateTime, nullable=False, index=True)
    date = Column(DateTime, nullable=False)
    region = Column(String(32), nullable=False)
    frp_forecast = Column(Float)
    ci_lower = Column(Float)
    ci_upper = Column(Float)


class Forecast(Base):
    """Model forecasts persisted for later evaluation."""
    __tablename__ = "forecasts"
    id = Column(Integer, primary_key=True)
    issued_at = Column(DateTime, nullable=False, index=True)
    target_timestamp = Column(DateTime, nullable=False, index=True)
    model_name = Column(String(64), nullable=False)
    region = Column(String(16), default="national")
    psi_forecast = Column(Float)
    ci_lower = Column(Float)
    ci_upper = Column(Float)


if DATABASE_URL.startswith("sqlite"):
    _connect_args = {"check_same_thread": False}
else:
    # The Supabase pooler can silently drop idle sockets; keepalives + tcp_user_timeout make
    # libpq notice a dead connection instead of blocking forever on recv().
    _connect_args = {"connect_timeout": 15, "keepalives": 1, "keepalives_idle": 30,
                     "keepalives_interval": 10, "keepalives_count": 3, "tcp_user_timeout": 60000}
if os.getenv("VERCEL"):
    # Serverless: each invocation may be a fresh, short-lived process — don't hold a pool.
    _connect_args["connect_timeout"] = 8
    engine = create_engine(DATABASE_URL, echo=False, future=True, poolclass=NullPool,
                           connect_args=_connect_args)
else:
    engine = create_engine(DATABASE_URL, echo=False, future=True, pool_pre_ping=True,
                           pool_recycle=300, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def init_db():
    Base.metadata.create_all(engine)


def _with_retry(fn, attempts: int = 4):
    """Run a write transaction, retrying when the pooler drops the connection mid-commit.
    Upserts are idempotent, so replaying a whole transaction is safe."""
    for attempt in range(attempts):
        try:
            return fn()
        except (OperationalError, InterfaceError):
            if attempt == attempts - 1:
                raise
            engine.dispose()          # discard every pooled (possibly dead) connection
            time.sleep(5 * (attempt + 1))


def upsert_ignore(table, rows: list[dict], conflict_cols: list[str], chunk: int = 2000) -> int:
    """Insert rows, silently skipping ones that collide on conflict_cols (SQLite + Postgres)."""
    if not rows:
        return 0
    if engine.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    else:
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    def _write():
        n = 0
        with engine.begin() as conn:
            for i in range(0, len(rows), chunk):
                stmt = dialect_insert(table).values(rows[i:i + chunk])
                stmt = stmt.on_conflict_do_nothing(index_elements=conflict_cols)
                n += conn.execute(stmt).rowcount or 0
        return n
    return _with_retry(_write)


def upsert_replace(table, rows: list[dict], conflict_cols: list[str], chunk: int = 2000) -> int:
    """Insert rows, overwriting non-key columns on conflict (for revisable data like
    forecast-bridged weather that later gets replaced by archive values)."""
    if not rows:
        return 0
    if engine.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    else:
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    def _write():
        n = 0
        with engine.begin() as conn:
            for i in range(0, len(rows), chunk):
                stmt = dialect_insert(table).values(rows[i:i + chunk])
                update_cols = {c: stmt.excluded[c] for c in rows[0] if c not in conflict_cols}
                stmt = stmt.on_conflict_do_update(index_elements=conflict_cols, set_=update_cols)
                n += conn.execute(stmt).rowcount or 0
        return n
    return _with_retry(_write)


def get_session() -> Session:
    return SessionLocal()
