// Server-side API client. API_URL points at the FastAPI Vercel project.

export type Current = {
  timestamp: string | null;
  regions: Record<string, { psi_24h: number | null; pm25_1h: number | null }>;
  national: { psi_24h: number | null; band: string } | null;
};

export type ForecastPoint = {
  timestamp: string;
  psi: number;
  ci_lower: number;
  ci_upper: number;
  band: string;
};

export type Forecast = {
  issued_at: string | null;
  region?: string;
  forecasts: ForecastPoint[];
};

export type History = {
  region: string;
  series: { timestamp: string; psi: number | null }[];
};

export type Status = {
  last_psi_reading: string | null;
  last_forecast_issued: string | null;
  psi_age_hours: number | null;
  forecast_age_hours: number | null;
  stale: boolean;
};

const REVALIDATE_SECONDS = 300;

async function get<T>(path: string): Promise<T | null> {
  const base = process.env.API_URL || "http://127.0.0.1:8000";
  try {
    const r = await fetch(`${base}${path}`, {
      next: { revalidate: REVALIDATE_SECONDS },
      signal: AbortSignal.timeout(10_000),
    });
    if (!r.ok) return null;
    return (await r.json()) as T;
  } catch {
    return null;
  }
}

export const api = {
  current: () => get<Current>("/api/v1/psi/current"),
  forecast: (hours = 72) => get<Forecast>(`/api/v1/forecast?hours=${hours}`),
  history: (hours = 48) => get<History>(`/api/v1/history?hours=${hours}`),
  status: () => get<Status>("/api/v1/status"),
};
