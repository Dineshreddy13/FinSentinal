import Link from "next/link";

export function EmptyState({
  title,
  description,
  resetHref,
  resetLabel = "Reset filters",
}: {
  title: string;
  description: string;
  resetHref?: string;
  resetLabel?: string;
}) {
  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-white px-6 py-12 text-center">
      <h3 className="text-sm font-semibold text-[#0F2942]">{title}</h3>
      <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-slate-500">
        {description}
      </p>
      {resetHref && (
        <div className="mt-4">
          <Link
            href={resetHref}
            className="inline-flex items-center rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-[#0F2942] hover:bg-slate-50"
          >
            {resetLabel}
          </Link>
        </div>
      )}
    </div>
  );
}

export function ErrorState({
  title = "Backend data temporarily unavailable",
  message,
  hint = "Verify PostgreSQL and the FastAPI server (port 8000) are running cleanly. FinSentinel does not substitute mock data on service failure.",
}: {
  title?: string;
  message: string;
  hint?: string;
}) {
  return (
    <div
      role="alert"
      className="rounded-lg border border-rose-200 bg-rose-50/70 p-6 text-rose-950"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="space-y-1.5">
          <p className="text-xs font-semibold uppercase tracking-wider text-rose-700">
            Service Unavailable
          </p>
          <h2 className="text-base font-semibold text-rose-950">{title}</h2>
          <p className="text-sm text-rose-800">{message}</p>
          <p className="pt-1 text-xs text-rose-700">{hint}</p>
        </div>
      </div>
    </div>
  );
}

export function PageLoadingSkeleton({ title }: { title: string }) {
  return (
    <div className="space-y-6 animate-pulse">
      <div className="space-y-2 border-b border-slate-200 pb-5">
        <div className="h-3 w-28 rounded bg-slate-200" />
        <p className="text-xl font-semibold text-slate-400">{title}</p>
        <div className="h-4 w-72 rounded bg-slate-200" />
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[1, 2, 3, 4].map((idx) => (
          <div
            key={idx}
            className="h-24 rounded-lg border border-slate-200 bg-white p-5"
          >
            <div className="h-3 w-24 rounded bg-slate-200" />
            <div className="mt-4 h-6 w-16 rounded bg-slate-200" />
          </div>
        ))}
      </div>
      <div className="h-72 rounded-lg border border-slate-200 bg-white" />
    </div>
  );
}
