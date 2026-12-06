import { AutoRefresh } from "@/components/AutoRefresh";
import { ForecastStrip } from "@/components/ForecastStrip";
import { PSICard } from "@/components/PSICard";
import { TrendChart } from "@/components/TrendChart";
import { api } from "@/utils/api";
import { fmtDateTimeSGT } from "@/utils/psi";

// Re-render at most every 5 minutes (the API is edge-cached too); data changes hourly.
export const revalidate = 300;

export default async function Home() {
  const [current, forecast, history, status] = await Promise.all([
    api.current(),
    api.forecast(72),
    api.history(48),
    api.status(),
  ]);

  return (
    <main className="min-h-screen flex flex-col items-center py-12 sm:py-16 px-4">
      <AutoRefresh minutes={15} />
      <header className="w-full max-w-xl mb-8">
        <h1 className="text-sm uppercase tracking-widest text-neutral-400">Singapore Haze Prediction</h1>
        <p className="text-xs text-neutral-500 mt-1">Live PSI from NEA · 72-hour model forecast, refreshed hourly</p>
      </header>

      {status?.stale && (
        <div className="w-full max-w-xl mb-4 text-xs text-amber-300/90 border border-amber-500/30 rounded-lg px-3 py-2">
          Data may be out of date
          {status.last_psi_reading && <> — last reading {fmtDateTimeSGT(status.last_psi_reading)} SGT</>}.
        </div>
      )}

      <section className="w-full max-w-xl">
        <PSICard current={current} />
      </section>

      <section className="w-full max-w-xl mt-10">
        <h2 className="text-xs uppercase tracking-widest text-neutral-500 mb-3">Outlook</h2>
        <ForecastStrip forecast={forecast} />
      </section>

      <section className="w-full max-w-xl mt-10">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 mb-3">
          <h2 className="text-xs uppercase tracking-widest text-neutral-500">Past 48h · next 72h</h2>
          <span className="text-[10px] text-neutral-600">solid = observed · dashed = forecast · shaded = 95%</span>
        </div>
        <TrendChart history={history} forecast={forecast} />
      </section>

      <footer className="w-full max-w-xl mt-16 text-xs text-neutral-600 space-y-2">
        <p>
          Forecasts are experimental statistical estimates, not official advisories. For official
          readings and health advice see{" "}
          <a className="underline hover:text-neutral-400" href="https://www.haze.gov.sg" target="_blank" rel="noopener noreferrer">
            haze.gov.sg
          </a>
          .
        </p>
        <p>
          Data: NEA / data.gov.sg (PSI), Open-Meteo (weather), NASA FIRMS (fire hotspots), NOAA (ENSO).
          Model: fire-activity forecast → gradient-boosted direct 1–72h model of PSI change (smoke transport, wind, rain, recent trend), refit hourly. Backtested ~12–18% more accurate than “no change” at 1–3 days.
          {forecast?.issued_at && <> Forecast issued {fmtDateTimeSGT(forecast.issued_at)} SGT.</>}
        </p>
      </footer>
    </main>
  );
}
