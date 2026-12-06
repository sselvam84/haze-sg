import type { Current } from "@/utils/api";
import { bandAdvice, bandHex, bandOf, fmtDateTimeSGT } from "@/utils/psi";

const REGION_ORDER = ["north", "south", "east", "west", "central"];

export function PSICard({ current }: { current: Current | null }) {
  const psi = current?.national?.psi_24h;
  if (psi == null) {
    return (
      <div className="border border-neutral-800 rounded-xl p-8 text-neutral-500 text-sm">
        Current readings are temporarily unavailable. Check back shortly.
      </div>
    );
  }
  const band = bandOf(psi);
  const color = bandHex(band);
  const regions = REGION_ORDER.filter((r) => current!.regions[r]).map((r) => [r, current!.regions[r]] as const);

  return (
    <div className="border border-neutral-800 rounded-xl p-6 sm:p-8">
      <div className="flex items-baseline justify-between gap-4">
        <span className="text-7xl font-light tabular-nums" style={{ color }}>
          {psi.toFixed(0)}
        </span>
        <span className="text-sm uppercase tracking-wider text-right" style={{ color }}>
          {band}
        </span>
      </div>
      <p className="text-sm text-neutral-300 mt-3">{bandAdvice(band)}</p>
      <p className="text-xs text-neutral-500 mt-2">
        24-hr PSI · national average
        {current!.timestamp && <> · {fmtDateTimeSGT(current!.timestamp)} SGT</>}
      </p>

      <div className="grid grid-cols-5 gap-2 mt-6 text-center">
        {regions.map(([r, v]) => (
          <div key={r} className="flex flex-col">
            <span className="text-[10px] uppercase tracking-wider text-neutral-500">{r}</span>
            <span className="text-lg tabular-nums" style={{ color: bandHex(bandOf(v.psi_24h)) }}>
              {v.psi_24h ?? "—"}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
