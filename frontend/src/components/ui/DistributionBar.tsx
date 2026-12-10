export function DistributionBar({
  positive,
  negative,
  neutral,
  skipped = 0,
  showSkipped = false,
}: {
  positive: number;
  negative: number;
  neutral: number;
  skipped?: number;
  showSkipped?: boolean;
}) {
  const scoredTotal = positive + negative + neutral;
  const total = showSkipped ? scoredTotal + skipped : scoredTotal;

  if (total === 0) {
    return (
      <div className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500">
        No scored sentiment segments available for distribution calculation.
      </div>
    );
  }

  const pct = (count: number) => `${((count / total) * 100).toFixed(1)}%`;

  return (
    <div className="space-y-2.5">
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-slate-100 ring-1 ring-inset ring-slate-200">
        {positive > 0 && (
          <div
            className="bg-emerald-600"
            style={{ width: `${(positive / total) * 100}%` }}
            title={`Positive: ${positive} (${pct(positive)})`}
          />
        )}
        {negative > 0 && (
          <div
            className="bg-rose-600"
            style={{ width: `${(negative / total) * 100}%` }}
            title={`Negative: ${negative} (${pct(negative)})`}
          />
        )}
        {neutral > 0 && (
          <div
            className="bg-slate-400"
            style={{ width: `${(neutral / total) * 100}%` }}
            title={`Neutral: ${neutral} (${pct(neutral)})`}
          />
        )}
        {showSkipped && skipped > 0 && (
          <div
            className="bg-amber-400"
            style={{ width: `${(skipped / total) * 100}%` }}
            title={`Skipped (Unscored): ${skipped} (${pct(skipped)})`}
          />
        )}
      </div>

      <div className="flex flex-wrap gap-x-5 gap-y-1.5 text-xs text-slate-600 tabular-nums">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-xs bg-emerald-600" />
          Positive: <strong className="font-semibold text-slate-900">{positive}</strong> ({pct(positive)})
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-xs bg-rose-600" />
          Negative: <strong className="font-semibold text-slate-900">{negative}</strong> ({pct(negative)})
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-xs bg-slate-400" />
          Neutral: <strong className="font-semibold text-slate-900">{neutral}</strong> ({pct(neutral)})
        </span>
        {showSkipped && (
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-xs bg-amber-400" />
            Skipped (No Score): <strong className="font-semibold text-slate-900">{skipped}</strong> ({pct(skipped)})
          </span>
        )}
      </div>
    </div>
  );
}
