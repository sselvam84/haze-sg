import { PSICard } from "@/components/PSICard";
import { ForecastStrip } from "@/components/ForecastStrip";

export const dynamic = "force-dynamic";
export const revalidate = 900; // 15 min

async function fetchJSON(path: string) {
  const base = process.env.API_URL || "http://127.0.0.1:8000";
  const r = await fetch(`${base}${path}`, { cache: "no-store" });
  if (!r.ok) throw new Error(`Fetch ${path} failed: ${r.status}`);
  return r.json();
}

export default async function Home() {
  const [current, forecast] = await Promise.all([
    fetchJSON("/api/v1/psi/current").catch(() => null),
    fetchJSON("/api/v1/forecast?hours=72").catch(() => null),
  ]);

  return (
    <main className="min-h-screen flex flex-col items-center justify-start py-16 px-6">
      <header className="w-full max-w-xl mb-8">
        <h1 className="text-sm uppercase tracking-widest text-neutral-400">Singapore Haze Prediction</h1>
        <p className="text-xs text-neutral-500 mt-1">
          Singapore PSI — updated hourly • econometric 72h forecast
        </p>
      </header>

      <section className="w-full max-w-xl">
        <PSICard current={current} />
      </section>

      <section className="w-full max-w-xl mt-10">
        <h2 className="text-xs uppercase tracking-widest text-neutral-500 mb-3">
          Next 72 hours
        </h2>
        <ForecastStrip forecast={forecast} />
      </section>

      <footer className="w-full max-w-xl mt-16 text-xs text-neutral-600">
        <p>
          Data: NEA / data.gov.sg (PSI), Open-Meteo (wind/rain), NASA FIRMS (fires).
          Model: SARIMAX refit hourly.
        </p>
      </footer>
    </main>
  );
}
