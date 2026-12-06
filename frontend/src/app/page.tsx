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
        <details className="group">
          <summary className="cursor-pointer select-none text-neutral-500 hover:text-neutral-400">
            How the forecast works
          </summary>
          <ol className="list-decimal pl-4 mt-2 space-y-1.5 leading-relaxed">
            <li>
              <span className="text-neutral-500">Fires.</span> NASA satellite fire detections over
              Sumatra and Kalimantan feed a model that projects fire activity a week ahead from the
              burning season, recent rainfall and El Niño conditions.
            </li>
            <li>
              <span className="text-neutral-500">Smoke transport.</span> Fire intensity in each
              region is weighted by how directly the wind is blowing from it towards Singapore.
            </li>
            <li>
              <span className="text-neutral-500">PSI.</span> A machine-learning model (gradient-boosted
              trees), trained on hourly PSI since 2016, predicts how much the 24-hr PSI will change
              over the next 1–72 hours, using incoming smoke, forecast wind, rain and humidity, and
              the recent PSI trend. It is retrained every hour.
            </li>
            <li>
              <span className="text-neutral-500">Range.</span> The shaded band is a 95% range: the
              actual value should fall inside it about 19 times out of 20.
            </li>
          </ol>
          <p className="mt-2 leading-relaxed">
            In tests on past years, forecast errors were about 12–18% smaller than simply assuming
            today’s PSI persists, at 1–3 days ahead. The model tends to underestimate sudden haze
            spikes, so treat the top of the band as the haze-risk signal.
          </p>
        </details>
        <p>
          Data: NEA / data.gov.sg (PSI), Open-Meteo (weather), NASA FIRMS (fire hotspots), NOAA (ENSO).
          {forecast?.issued_at && <> Forecast issued {fmtDateTimeSGT(forecast.issued_at)} SGT.</>}
        </p>
      </footer>
    </main>
  );
}
