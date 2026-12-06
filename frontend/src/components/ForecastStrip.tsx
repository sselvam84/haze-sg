import type { Forecast } from "@/utils/api";
import { bandHex, bandOf, fmtSGT } from "@/utils/psi";

const HORIZONS = [24, 48, 72];

/** 24h / 48h / 72h-ahead outlook with 95% interval. */
export function ForecastStrip({ forecast }: { forecast: Forecast | null }) {
  const pts = forecast?.forecasts ?? [];
  if (!pts.length) {
    return <p className="text-neutral-500 text-sm">Forecast not available yet.</p>;
  }
  const cards = HORIZONS.map((h) => ({ h, p: pts[Math.min(h, pts.length) - 1] })).filter(
    (c, i, arr) => arr.findIndex((d) => d.p.timestamp === c.p.timestamp) === i,
  );

  return (
    <div className="grid grid-cols-3 gap-2">
      {cards.map(({ h, p }) => {
        const band = bandOf(p.psi);
        const color = bandHex(band);
        return (
          <div key={h} className="border border-neutral-800 rounded-lg px-3 py-3 flex flex-col">
            <span className="text-[10px] uppercase tracking-wider text-neutral-500">+{h}h</span>
            <span className="text-[11px] text-neutral-400">
              {fmtSGT(p.timestamp, { weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false })}
            </span>
            <span className="text-3xl font-light mt-1 tabular-nums" style={{ color }}>
              {p.psi.toFixed(0)}
            </span>
            <span className="text-[11px] text-neutral-500 tabular-nums">
              95%: {p.ci_lower.toFixed(0)}–{p.ci_upper.toFixed(0)}
            </span>
            <span className="text-[10px] uppercase tracking-wider mt-1" style={{ color }}>
              {band}
            </span>
          </div>
        );
      })}
    </div>
  );
}
