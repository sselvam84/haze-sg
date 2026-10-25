type ForecastPoint = {
  timestamp: string;
  psi: number;
  ci_lower: number;
  ci_upper: number;
  band: string;
};
type Forecast = {
  issued_at: string | null;
  region: string;
  forecasts: ForecastPoint[];
} | null;

const BAND_BG: Record<string, string> = {
  Good: "bg-emerald-500/20 border-emerald-500/40",
  Moderate: "bg-yellow-500/20 border-yellow-500/40",
  Unhealthy: "bg-orange-500/20 border-orange-500/40",
  "Very Unhealthy": "bg-red-500/20 border-red-500/40",
  Hazardous: "bg-fuchsia-500/20 border-fuchsia-500/40",
};

export function ForecastStrip({ forecast }: { forecast: Forecast }) {
  if (!forecast || !forecast.forecasts?.length) {
    return <p className="text-neutral-500 text-sm">No forecast available yet.</p>;
  }

  // Downsample to every 6 hours for the strip
  const points = forecast.forecasts.filter((_, i) => i % 6 === 0).slice(0, 12);

  return (
    <div className="flex gap-2 overflow-x-auto pb-2">
      {points.map((p) => {
        const dt = new Date(p.timestamp + "Z");
        const hour = dt.getHours().toString().padStart(2, "0");
        const day = dt.toLocaleDateString("en-SG", { weekday: "short" });
        const bg = BAND_BG[p.band] ?? "bg-neutral-800";
        return (
          <div
            key={p.timestamp}
            className={`flex flex-col items-center border rounded-lg px-3 py-2 min-w-[70px] ${bg}`}
          >
            <span className="text-[10px] uppercase tracking-wider text-neutral-400">{day}</span>
            <span className="text-[10px] text-neutral-500">{hour}:00</span>
            <span className="text-xl font-light mt-1">{p.psi.toFixed(0)}</span>
            <span className="text-[10px] text-neutral-500">
              {p.ci_lower.toFixed(0)}–{p.ci_upper.toFixed(0)}
            </span>
          </div>
        );
      })}
    </div>
  );
}
