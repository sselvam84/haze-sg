# Singapore Haze Prediction System

## Objective

Build a production-grade haze prediction website for Singapore (hosted on Vercel) that:
- Displays real-time and forecast PSI/PM2.5 levels via a minimal, clean frontend (inspired by haze.sg)
- Runs econometric forecast models on the backend combining wind, fire, rain, and historical haze data
- Retrains/fits models hourly with fresh incoming data
- Provides multi-day forecasts with confidence intervals

## Architecture

```
Frontend (Next.js → Vercel)  ←→  Backend API (FastAPI → Vercel Serverless / Railway)
                                        ↕
                              Data Pipeline (APScheduler hourly)
                                        ↕
                              Model Layer (ARIMAX / VAR / Prophet)
                                        ↕
                              Data Sources (NEA, FIRMS, NOAA, etc.)
```

## Project Structure

```
Haze_prediction/
├── backend/
│   ├── data_collection/     # Scrapers & API clients for all data sources
│   ├── models/              # Econometric forecast models (ARIMAX, VAR, Prophet)
│   ├── api/                 # FastAPI routes serving predictions to frontend
│   ├── utils/               # Shared helpers (logging, config, db)
│   └── tests/               # Unit and integration tests
├── frontend/
│   ├── public/              # Static assets
│   └── src/
│       ├── components/      # React components
│       ├── styles/          # CSS / Tailwind
│       └── utils/           # API helpers
├── scripts/                 # One-off data backfill, model eval scripts
├── data/
│   ├── raw/                 # Downloaded raw data (gitignored)
│   ├── processed/           # Cleaned feature matrices
│   └── models/              # Serialized model artifacts
└── docs/                    # Data dictionaries, model docs
```

## Data Sources

| Data Type | Source | Update Freq |
|-----------|--------|-------------|
| PSI / PM2.5 | NEA data.gov.sg API | Hourly |
| Wind speed & direction | NEA Weather API / data.gov.sg | Hourly |
| Rainfall | NEA data.gov.sg API | Hourly |
| Active fire hotspots | NASA FIRMS (MODIS/VIIRS) | Daily |
| Fire radiative power | NASA FIRMS | Daily |
| Wind back-trajectories | NOAA HYSPLIT / Open-Meteo | Daily |
| Sea surface temp (ENSO) | NOAA / Copernicus | Monthly |
| Historical haze events | NEA + compiled archives | Static baseline |

## Models

### Primary: ARIMAX (AutoRegressive Integrated Moving Average with Exogenous Variables)
- Target: PSI / PM2.5 24–72h ahead
- Exogenous features: wind speed, wind direction (sin/cos encoded), fire hotspot count,
  fire radiative power, rainfall, seasonal dummies, ENSO index
- Retrained hourly via rolling window (last 365 days)

### Supporting: VAR (Vector AutoRegression)
- Captures joint dynamics between PSI, wind components, fire activity
- Used for scenario/shock analysis

### Seasonal Decomposition
- STL decomposition to isolate trend, seasonality, residual
- Annual fire season (Jun–Oct) and inter-annual ENSO cycles modeled explicitly

### Rain Effect Model
- Wet scavenging coefficient estimated from lagged rain → PSI drop
- Included as correction term in ARIMAX forecast

## Frontend Design Principles
- Single-page, mobile-first, minimal UI like haze.sg
- Show current PSI + category band (Good / Moderate / Unhealthy / etc.)
- 24h / 48h / 72h forecast strip with confidence bands
- Wind rose / fire map overlay (collapsible)
- Auto-refresh every 15 minutes

## Environment Setup

### Python Virtual Environment
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Environment Variables
Copy `.env.example` to `.env` and fill in:
```
NEA_API_KEY=          # data.gov.sg API key (free registration)
NASA_FIRMS_API_KEY=   # NASA FIRMS MAP_KEY
OPENMETEO_API_URL=https://api.open-meteo.com/v1/forecast
DATABASE_URL=         # PostgreSQL connection string (Supabase recommended)
REDIS_URL=            # Redis for job queue / caching
```

## Development Workflow

```bash
# Activate venv
source venv/bin/activate

# Run data pipeline once (manual)
python scripts/run_pipeline.py

# Start backend API (dev)
uvicorn backend.api.main:app --reload --port 8000

# Start frontend (dev)
cd frontend && npm run dev

# Run tests
pytest backend/tests/
```

## Deployment
- Frontend: Vercel (auto-deploy from main branch)
- Backend API: Vercel Serverless Functions OR Railway (for persistent scheduler)
- Database: Supabase (PostgreSQL) — free tier sufficient for MVP
- Model artifacts: stored in Supabase Storage or S3-compatible bucket
- Scheduler (hourly retraining): Railway cron job or GitHub Actions scheduled workflow

## Git Remote
- GitHub account: sselvam84
- Repo: https://github.com/sselvam84/haze-sg

## Coding Conventions
- Python: black formatter, isort, type hints throughout
- Backend tests: pytest with fixtures, no mocking of actual data fetches in integration tests
- Commits: conventional commits format (feat:, fix:, data:, model:, docs:)
- Secrets: never committed — always via .env / environment variables
