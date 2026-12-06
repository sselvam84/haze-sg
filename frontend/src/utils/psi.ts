// PSI bands and display helpers (NEA 24-hour PSI descriptors).

export type Band = "Good" | "Moderate" | "Unhealthy" | "Very Unhealthy" | "Hazardous" | "unknown";

export const BANDS: { band: Band; max: number; hex: string; advice: string }[] = [
  { band: "Good", max: 50, hex: "#34d399", advice: "Normal activities." },
  { band: "Moderate", max: 100, hex: "#facc15", advice: "Normal activities." },
  {
    band: "Unhealthy",
    max: 200,
    hex: "#fb923c",
    advice: "Reduce prolonged or strenuous outdoor activity.",
  },
  {
    band: "Very Unhealthy",
    max: 300,
    hex: "#ef4444",
    advice: "Avoid prolonged or strenuous outdoor activity.",
  },
  { band: "Hazardous", max: Infinity, hex: "#d946ef", advice: "Minimise outdoor activity." },
];

export function bandOf(psi: number | null | undefined): Band {
  if (psi == null || Number.isNaN(psi)) return "unknown";
  return BANDS.find((b) => psi <= b.max)!.band;
}

export function bandHex(band: string): string {
  return BANDS.find((b) => b.band === band)?.hex ?? "#a3a3a3";
}

export function bandAdvice(band: string): string {
  return BANDS.find((b) => b.band === band)?.advice ?? "";
}

// API timestamps are naive UTC ("2026-10-25 13:00:00" or ISO). Render in Singapore time
// regardless of where the page is rendered (Vercel servers run in UTC).
export function parseUTC(ts: string): Date {
  const iso = ts.replace(" ", "T");
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + "Z");
}

const SGT = "Asia/Singapore";

export function fmtSGT(ts: string, opts: Intl.DateTimeFormatOptions): string {
  return parseUTC(ts).toLocaleString("en-SG", { timeZone: SGT, ...opts });
}

export function fmtDateTimeSGT(ts: string): string {
  return fmtSGT(ts, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}
