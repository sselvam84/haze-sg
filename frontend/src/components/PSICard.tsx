type Current = {
  timestamp: string | null;
  regions: Record<string, { psi_24h: number | null; pm25_1h: number | null }>;
  national: { psi_24h: number | null; band: string } | null;
} | null;

const BAND_COLORS: Record<string, string> = {
  Good: "text-emerald-400",
  Moderate: "text-yellow-400",
  Unhealthy: "text-orange-400",
  "Very Unhealthy": "text-red-500",
  Hazardous: "text-fuchsia-500",
  unknown: "text-neutral-400",
};

export function PSICard({ current }: { current: Current }) {
  if (!current || !current.national || current.national.psi_24h == null) {
    return <p className="text-neutral-500">No data yet.</p>;
  }
  const psi = current.national.psi_24h;
  const band = current.national.band;
  const color = BAND_COLORS[band] ?? "text-neutral-200";
  const ts = current.timestamp ? new Date(current.timestamp + "Z").toLocaleString("en-SG") : "";
  return (
    <div className="border border-neutral-800 rounded-xl p-8">
      <div className="flex items-baseline justify-between">
        <span className={`text-7xl font-light ${color}`}>{psi.toFixed(0)}</span>
        <span className={`text-sm uppercase tracking-wider ${color}`}>{band}</span>
      </div>
      <p className="text-xs text-neutral-500 mt-4">PSI (24-hour) • national average • {ts}</p>

      <div className="grid grid-cols-5 gap-2 mt-6 text-center">
        {Object.entries(current.regions).map(([r, v]) => (
          <div key={r} className="flex flex-col">
            <span className="text-[10px] uppercase tracking-wider text-neutral-500">{r}</span>
            <span className="text-lg text-neutral-200">{v.psi_24h ?? "—"}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
