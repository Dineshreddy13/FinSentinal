import Link from "next/link";

function buildPageHref(
  basePath: string,
  page: number,
  params: Record<string, string | undefined>
): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) qs.set(key, value);
  }
  qs.set("page", String(page));
  return `${basePath}?${qs.toString()}`;
}

export function PaginationControls({
  basePath,
  page,
  totalPages,
  totalItems,
  pageSize,
  params = {},
}: {
  basePath: string;
  page: number;
  totalPages: number;
  totalItems: number;
  pageSize: number;
  params?: Record<string, string | undefined>;
}) {
  if (totalItems === 0) return null;

  const start = (page - 1) * pageSize + 1;
  const end = Math.min(totalItems, page * pageSize);

  return (
    <div className="flex flex-col items-start justify-between gap-3 border-t border-slate-200 pt-4 text-xs text-slate-600 sm:flex-row sm:items-center">
      <p className="tabular-nums">
        Showing <span className="font-medium text-slate-900">{start}</span>–
        <span className="font-medium text-slate-900">{end}</span> of{" "}
        <span className="font-medium text-slate-900">{totalItems}</span> records
      </p>

      <div className="flex items-center gap-2">
        {page > 1 ? (
          <Link
            href={buildPageHref(basePath, page - 1, params)}
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50"
          >
            Previous
          </Link>
        ) : (
          <span className="cursor-not-allowed rounded-md border border-slate-200 bg-slate-50 px-3 py-1.5 font-medium text-slate-400">
            Previous
          </span>
        )}

        <span className="px-2 font-medium text-slate-700 tabular-nums">
          Page {page} of {Math.max(1, totalPages)}
        </span>

        {page < totalPages ? (
          <Link
            href={buildPageHref(basePath, page + 1, params)}
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50"
          >
            Next
          </Link>
        ) : (
          <span className="cursor-not-allowed rounded-md border border-slate-200 bg-slate-50 px-3 py-1.5 font-medium text-slate-400">
            Next
          </span>
        )}
      </div>
    </div>
  );
}
