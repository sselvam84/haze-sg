"""SQLite database layer — time-series storage for haze/weather/fire data.

Local SQLite is used for development; swap DATABASE_URL to Postgres (Supabase)
for production by changing the DATABASE_URL env var.
"""
from pathlib import Path
from datetime import datetime
from sqlalchemy import (
    create_engine, Column, Integer, Float, String, DateTime, Index, UniqueConstraint
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session
import os

DATA_DIR = Path(__file__).parent.parent.parent / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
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
    """Individual fire detections from NASA FIRMS."""
    __tablename__ = "fire_hotspots"
    id = Column(Integer, primary_key=True)
    acq_datetime = Column(DateTime, nullable=False, index=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    brightness = Column(Float)
    frp = Column(Float)              # fire radiative power (MW)
    confidence = Column(String(16))
    source = Column(String(32))      # VIIRS_SNPP_NRT, MODIS_NRT, etc.


class FireDaily(Base):
    """Daily aggregated fire features (count, total FRP) over SE Asia."""
    __tablename__ = "fire_daily"
    id = Column(Integer, primary_key=True)
    date = Column(DateTime, nullable=False, unique=True, index=True)
    hotspot_count = Column(Integer, default=0)
    total_frp = Column(Float, default=0.0)
    mean_frp = Column(Float, default=0.0)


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


engine = create_engine(DATABASE_URL, echo=False, future=True,
                       connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def init_db():
    Base.metadata.create_all(engine)


def get_session() -> Session:
    return SessionLocal()
