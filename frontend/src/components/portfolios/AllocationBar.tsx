import type { PortfolioHoldingResponse } from "@/lib/types";

const PALETTE_SWATCHES = [
  "bg-[#0F2942]",
  "bg-[#1E4E79]",
  "bg-emerald-600",
  "bg-slate-600",
  "bg-amber-600",
  "bg-sky-700",
  "bg-teal-700",
  "bg-slate-400",
];

export function AllocationBar({ holdings }: { holdings: PortfolioHoldingResponse[] }) {
  if (holdings.length === 0) {
    return (
      <div className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500">
        No holdings configured for this portfolio.
      </div>
    );
  }

  const total = holdings.reduce((acc, h) => acc + h.allocation_pct, 0) || 100;

  return (
    <div className="space-y-3">
      <div className="flex h-3.5 w-full overflow-hidden rounded-full bg-slate-100 ring-1 ring-inset ring-slate-200">
        {holdings.map((holding, idx) => {
          const swatch = PALETTE_SWATCHES[idx % PALETTE_SWATCHES.length];
          const label = holding.ticker || holding.canonical_name;
          return (
            <div
              key={holding.id}
              className={`${swatch} border-r border-white/60 last:border-r-0`}
              style={{ width: `${(holding.allocation_pct / total) * 100}%` }}
              title={`${label}: ${holding.allocation_pct.toFixed(2)}%`}
            />
          );
        })}
      </div>

      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {holdings.map((holding, idx) => {
          const swatch = PALETTE_SWATCHES[idx % PALETTE_SWATCHES.length];
          return (
            <div
              key={holding.id}
              className="flex items-center justify-between gap-2 rounded-md border border-slate-200/80 bg-slate-50/70 px-2.5 py-1.5 text-xs"
            >
              <div className="flex min-w-0 items-center gap-2">
                <span className={`h-2.5 w-2.5 shrink-0 rounded-xs ${swatch}`} />
                <span className="truncate font-medium text-[#0F2942]">
                  {holding.ticker || holding.canonical_name}
                </span>
                <span className="hidden truncate text-[11px] text-slate-500 xl:inline">
                  {holding.sector || "—"}
                </span>
              </div>
              <span className="shrink-0 font-semibold text-slate-900 tabular-nums">
                {holding.allocation_pct.toFixed(2)}%
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
