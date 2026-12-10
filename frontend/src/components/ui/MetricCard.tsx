import type { ReactNode } from "react";

export function MetricCard({
  label,
  value,
  sublabel,
  badge,
}: {
  label: string;
  value: string | number;
  sublabel?: string;
  badge?: ReactNode;
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
          {label}
        </p>
        {badge}
      </div>
      <p className="mt-2 text-2xl font-semibold tracking-tight text-[#0F2942] tabular-nums">
        {value}
      </p>
      {sublabel && <p className="mt-1.5 text-xs text-slate-500">{sublabel}</p>}
    </div>
  );
}
