import type { Forecast, History } from "@/utils/api";
import { bandHex, fmtSGT, parseUTC } from "@/utils/psi";

const W = 420;
const H = 190;
const PAD = { l: 28, r: 6, t: 8, b: 24 };
const THRESHOLDS = [
  { v: 50, band: "Moderate" },
  { v: 100, band: "Unhealthy" },
  { v: 200, band: "Very Unhealthy" },
];

type Pt = { t: number; v: number };

/** Observed PSI (solid) → forecast (dashed) with 95% interval band. Server-rendered SVG. */
export function TrendChart({ history, forecast }: { history: History | null; forecast: Forecast | null }) {
  const obs: Pt[] = (history?.series ?? [])
    .filter((p) => p.psi != null)
    .map((p) => ({ t: parseUTC(p.timestamp).getTime(), v: p.psi as number }));
  const fc = (forecast?.forecasts ?? []).map((p) => ({
    t: parseUTC(p.timestamp).getTime(),
    v: p.psi,
    lo: p.ci_lower,
    hi: p.ci_upper,
  }));
  if (obs.length < 2 && fc.length < 2) return null;

  const ts = [...obs.map((p) => p.t), ...fc.map((p) => p.t)];
  const t0 = Math.min(...ts);
  const t1 = Math.max(...ts);
  // Cap the y-axis so a very wide upper CI doesn't flatten everything else.
  const vmaxRaw = Math.max(60, ...obs.map((p) => p.v), ...fc.map((p) => p.v * 1.6), ...fc.map((p) => Math.min(p.hi, p.v * 2)));
  const vmax = Math.ceil(vmaxRaw / 25) * 25;

  const x = (t: number) => PAD.l + ((t - t0) / Math.max(1, t1 - t0)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - Math.min(v, vmax) / vmax) * (H - PAD.t - PAD.b);
  const line = (pts: Pt[]) => pts.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join("");

  const bandPath = fc.length
    ? line(fc.map((p) => ({ t: p.t, v: p.hi }))) +
      fc
        .slice()
        .reverse()
        .map((p) => `L${x(p.t).toFixed(1)},${y(p.lo).toFixed(1)}`)
        .join("") +
      "Z"
    : "";
  // Connect the last observation to the first forecast point so the line is continuous.
  const fcLine = obs.length && fc.length ? [obs[obs.length - 1], ...fc] : fc;

  // Gridline + label at each midnight SGT (= 16:00 UTC).
  const ticks: number[] = [];
  const step = 24 * 3600_000;
  const offset = 16 * 3600_000;
  for (let t = Math.ceil((t0 - offset) / step) * step + offset; t <= t1; t += step) ticks.push(t);

  const now = Date.now();
  const yTicks = [0, ...THRESHOLDS.map((th) => th.v)].filter((v) => v <= vmax);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img" aria-label="PSI trend and forecast">
      {THRESHOLDS.filter((th) => th.v < vmax).map((th) => (
        <line key={th.v} x1={PAD.l} x2={W - PAD.r} y1={y(th.v)} y2={y(th.v)} stroke={bandHex(th.band)} strokeOpacity={0.35} strokeDasharray="2 4" />
      ))}
      {yTicks.map((v) => (
        <text key={v} x={PAD.l - 5} y={y(v) + 4} textAnchor="end" fontSize={11} fill="#737373">
          {v}
        </text>
      ))}
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={PAD.t} y2={H - PAD.b} stroke="#262626" />
          {x(t) < W - PAD.r - 20 && (
            <text x={x(t) + 3} y={H - 8} textAnchor="start" fontSize={11} fill="#737373">
              {fmtSGT(new Date(t).toISOString(), { weekday: "short", day: "numeric" })}
            </text>
          )}
        </g>
      ))}
      {now > t0 && now < t1 && (
        <line x1={x(now)} x2={x(now)} y1={PAD.t} y2={H - PAD.b} stroke="#a3a3a3" strokeOpacity={0.5} />
      )}
      {bandPath && <path d={bandPath} fill="#a3a3a3" fillOpacity={0.15} />}
      {obs.length > 1 && <path d={line(obs)} fill="none" stroke="#f5f5f5" strokeWidth={2} />}
      {fcLine.length > 1 && <path d={line(fcLine)} fill="none" stroke="#f5f5f5" strokeWidth={2} strokeDasharray="5 4" strokeOpacity={0.8} />}
    </svg>
  );
}
