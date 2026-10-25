# Session Log — 2026-10-25

**Session goal:** Scaffold the Singapore haze-prediction project end-to-end: data pipeline, econometric model, hourly scheduler, FastAPI, Next.js frontend, and push to GitHub.

**Repo:** https://github.com/sselvam84/haze-sg (public)
**Local path:** `/Users/selvamsrinivasan/Desktop/Srini/Haze_prediction`
**Branch:** `main` — tracking `origin/main` — up to date (2 commits pushed)

## Commits

- `4c31531` feat: initial project scaffold (CLAUDE.md, dirs, skeleton clients)
- `c639af2` feat: end-to-end haze prediction pipeline (data → model → API → UI)

## Work Done

### 1. Project foundation
- `CLAUDE.md` — objective, architecture, data sources, model design, deployment plan
- `requirements.txt` — Python 3.13 compatible deps (pmdarima excluded — use statsmodels SARIMAX directly)
- `venv/` — Python virtual environment, all deps installed
- `.env.example`, `.gitignore` — secrets & artifacts excluded
- Git initialized, author = `sselvam84 / sriniselvam@gmail.com`
- `gh` CLI installed via brew, authed as `sselvam84`

### 2. Data collection layer (`backend/data_collection/`)
- **`nea_client.py`** — async client for data.gov.sg environment endpoints
  (PSI, PM2.5, rainfall, wind-speed, wind-direction) + parsers to long-format DataFrames
- **`openmeteo_client.py`** — historical archive + 7-day forecast for SG (lat 1.3521, lon 103.8198),
  hourly wind, precipitation, temperature, humidity; km/h → m/s conversion
- **`firms_client.py`** — NASA FIRMS CSV API over SE Asia bbox (94,-6,119,8),
  VIIRS_SNPP_NRT + MODIS_NRT sources, with daily aggregation (hotspot count, total/mean FRP).
  Requires `NASA_FIRMS_API_KEY` — graceful skip if missing.
- **`backfill.py`** — orchestrates:
  - `backfill_psi_recent()` — one call for the latest reading
  - `backfill_psi_history(hours_back)` — hourly loop (rate-limited 0.3s) for historical PSI
  - `backfill_weather(days_back)` — archive + forecast bridge (archive lags ~2 days)
  - `backfill_fires(day_range)` — FIRMS pull + daily aggregation
- **`feature_engineering.py`** — joins all sources into hourly feature matrix:
  wind sin/cos, seasonal flags, fire-season dummy, forward-filled exogenous features

### 3. Database (`backend/utils/database.py`)
SQLite dev DB at `data/haze_sg.db` (swap `DATABASE_URL` env for Postgres/Supabase in prod).
Tables: `psi_readings`, `weather`, `fire_hotspots`, `fire_daily`, `forecasts`.
Idempotent upserts via SQLite `ON CONFLICT DO NOTHING`.

### 4. Model (`backend/models/arimax_model.py`)
SARIMAX from `statsmodels`. Current config: order=(1,1,1), seasonal=(1,0,1,24) once ≥72 obs.
Exogenous: wind_speed, wind_sin, wind_cos, rainfall_mm, humidity_pct, fire_hotspot_count,
fire_radiative_power, fire_season. Target: `psi_24h`.
Save/load via joblib (`data/models/arimax_latest.pkl`).
In-sample metrics logged: MAE, RMSE, AIC.

**Validated end-to-end:** `scripts/train_initial_model.py` fits on 80 obs (49 real PSI + Kalman-smoothed gaps), AIC=68, MAE=3.7, produces 72h forecast with 95% CIs.

### 5. Scheduler (`backend/scheduler.py`)
APScheduler cron job fires every hour at `:05 UTC`:
fetch new data → refit SARIMAX → forecast 72h → persist to `forecasts` table.
Validated: one cycle completes in ~2.3s, writes 72 forecast rows.

### 6. API (`backend/api/main.py`)
FastAPI with CORS. Endpoints:
- `GET /health`
- `GET /api/v1/psi/current` — latest regional + national-average PSI with band
- `GET /api/v1/forecast?hours=72&region=national` — latest forecast series
- `GET /api/v1/history?hours=72&region=national` — observed PSI history

Live smoke test: served `national=94.4 Moderate` + 72h forecast strip correctly.

### 7. Frontend (`frontend/`)
Next.js 15 (App Router) + Tailwind + React 19 RC.
- `src/app/page.tsx` — server component, fetches `/psi/current` + `/forecast` from API
- `src/components/PSICard.tsx` — large PSI number with band color, 5 region breakdown
- `src/components/ForecastStrip.tsx` — 12-point strip (6h intervals) with band-coloured chips
- `next.config.mjs` — rewrites `/api/*` to API_URL
- Dark minimal UI inspired by haze.sg
- `npm run build` → compiles clean, 136B page / 100 kB first-load

### 8. Verified end-to-end
Both services booted locally, frontend rendered live data from the API, scheduler cycle wrote 72 forecasts. Everything round-trips.

## Current Database State (local SQLite)
- `psi_readings`: ~360 rows (72h × 5 regions)
- `weather`: ~528 rows (14 days archive + 7-day forecast)
- `fire_hotspots`: 0 (no FIRMS key)
- `fire_daily`: 0
- `forecasts`: 72 rows (one 72h forecast from the test cycle)

## Work Left

### Immediate / high priority
1. **Full historical PSI backfill** — run `backfill_psi_history(hours_back=24*365)` for 1 year of PSI (~8760 API calls at 0.3s = ~45 min). Needed for the ARIMAX seasonal order (1,0,1,24) to be well-identified.
2. **NASA FIRMS API key** — register at https://firms.modaps.eosdis.nasa.gov/api/area/
   and set `NASA_FIRMS_API_KEY` in `.env`. Without it, fire exog is all zeros and the model loses its most important signal during haze events.
3. **Pydantic settings import** — `backend/utils/config.py` uses `pydantic_settings.BaseSettings` but isn't wired into most modules yet. Either plumb it through or delete.
4. **Package install path** — scripts/pipeline require `PYTHONPATH=.`. Clean fix: add `pyproject.toml` with `pip install -e .` so `backend` is importable natively.

### Deployment
5. **Vercel deploy for frontend** — `vercel link` the frontend/ directory, set `NEXT_PUBLIC_API_URL` + `API_URL` env vars to the backend URL.
6. **Backend hosting** — FastAPI + hourly scheduler needs a persistent process; Vercel serverless won't work for the cron piece. Options:
   - **Railway** (recommended) — supports long-running processes + cron jobs on free tier
   - **Render** — background workers + web service
   - **Fly.io** — single-tier container
7. **Managed Postgres** — point `DATABASE_URL` at Supabase (free tier). Current SQLite is dev-only.

### Model enhancements
8. **Rolling-window retrain** — current fit uses all data; cap at `training_window_days=365` from settings.
9. **Rain scavenging coefficient** — explicit lagged rain → PSI effect modelled separately. Statsmodels distributed lag or custom feature (rain_lag_6h, rain_lag_12h).
10. **Wind-direction regime** — SW/NE monsoon dummies based on wind_sin/cos. During SW monsoon (Jun–Sep) Sumatra fires blow haze toward SG; otherwise impact is muted.
11. **ENSO index exogenous** — pull NOAA ONI monthly, broadcast to hourly. El Niño years correlate with Indonesia drought and heavy haze.
12. **Prophet or VAR fallback** — second-opinion forecasts; ensemble with ARIMAX.
13. **Backtest harness** — rolling-origin cross-validation script in `scripts/backtest.py` reporting MAPE and PSI-band hit-rate by horizon.

### Frontend polish
14. **PSI history chart** — line chart with observed + forecast CI shading. `/api/v1/history` already serves the data; just need a React chart lib (Recharts/visx).
15. **Wind rose** — current wind direction & speed visualization.
16. **Fire map overlay** — Leaflet map with hotspot pins (collapsible panel).
17. **Auto-refresh** — client-side `revalidate` or `useSWR` with 15 min interval.
18. **Mobile viewport** — currently works but hasn't been QA'd on small screens.

### Infra & ops
19. **Alembic migrations** — currently relying on `Base.metadata.create_all`. Add `alembic init backend/migrations` before any schema change.
20. **Structured logging + error tracking** — Sentry or similar for the hourly job.
21. **Tests** — `backend/tests/` is empty. At minimum: parse functions on fixture JSON, feature-matrix shape invariants, SARIMAX fits on synthetic series.
22. **GitHub Actions** — CI for `pytest` + `npm run build`; scheduled workflow as a fallback for the hourly retrain if we don't want a persistent host.

## Commands to run locally

```bash
# 1. Activate venv
source venv/bin/activate

# 2. Full backfill (one-time, ~45 min for a year of PSI)
PYTHONPATH=. python -m backend.data_collection.backfill

# 3. Train model
PYTHONPATH=. python scripts/train_initial_model.py

# 4. Run API
PYTHONPATH=. uvicorn backend.api.main:app --port 8000

# 5. Run hourly scheduler (separate process)
PYTHONPATH=. python backend/scheduler.py

# 6. Run frontend
cd frontend && npm run dev
```

## Open questions for next agent
- Keep SARIMAX as the primary, or switch to Prophet given multi-year seasonality + holidays?
- Scrape historical haze events from NEA archives for 2015/2019 outbreak training signal?
- Should the frontend be fully static with pre-rendered JSON blobs, or SSR against a running backend? Current setup is SSR.
- Push the ARIMAX hyperparameters (p, d, q, P, D, Q, s) through auto-selection (`statsmodels.tsa.stattools` + grid search) every retrain, or fix after one offline tuning session?
