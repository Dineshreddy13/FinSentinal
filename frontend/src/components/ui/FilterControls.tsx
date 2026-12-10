"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

export interface FilterSelectConfig {
  name: string;
  label: string;
  value: string;
  allLabel: string;
  options: Array<{ value: string; label: string }>;
}

export function FilterBar({
  basePath,
  selects,
  searchQuery,
  searchPlaceholder = "Search titles or summaries…",
}: {
  basePath: string;
  selects: FilterSelectConfig[];
  searchQuery?: string;
  searchPlaceholder?: string;
}) {
  const router = useRouter();
  const [isPending, startTransition] = useTransition();
  const [queryText, setQueryText] = useState(searchQuery ?? "");

  function navigateWithUpdates(updates: Record<string, string>) {
    const params = new URLSearchParams();
    for (const sel of selects) {
      const nextVal = sel.name in updates ? updates[sel.name] : sel.value;
      if (nextVal) params.set(sel.name, nextVal);
    }
    if (searchQuery !== undefined) {
      const nextQ = "q" in updates ? updates.q : queryText.trim();
      if (nextQ) params.set("q", nextQ);
    }
    params.set("page", "1");
    const qs = params.toString();
    startTransition(() => {
      router.push(qs ? `${basePath}?${qs}` : basePath);
    });
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        navigateWithUpdates({ q: queryText.trim() });
      }}
      className="flex flex-wrap items-end gap-3 rounded-lg border border-slate-200 bg-white p-4 shadow-2xs"
    >
      {selects.map((sel) => (
        <label key={sel.name} className="flex min-w-[170px] flex-1 flex-col gap-1 text-xs">
          <span className="font-medium text-slate-600">{sel.label}</span>
          <select
            name={sel.name}
            value={sel.value}
            onChange={(e) => navigateWithUpdates({ [sel.name]: e.target.value })}
            disabled={isPending}
            className="h-9 rounded-md border border-slate-300 bg-white px-2.5 text-sm text-slate-900 focus:border-[#0F2942] focus:outline-none"
          >
            <option value="">{sel.allLabel}</option>
            {sel.options.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>
      ))}

      {searchQuery !== undefined && (
        <label className="flex min-w-[220px] flex-[1.5] flex-col gap-1 text-xs">
          <span className="font-medium text-slate-600">Keyword Filter</span>
          <div className="flex gap-2">
            <input
              type="search"
              value={queryText}
              onChange={(e) => setQueryText(e.target.value)}
              placeholder={searchPlaceholder}
              className="h-9 w-full rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-[#0F2942] focus:outline-none"
            />
            <button
              type="submit"
              disabled={isPending}
              className="h-9 shrink-0 rounded-md bg-[#0F2942] px-3.5 text-xs font-medium text-white hover:bg-[#1E3A5F] disabled:opacity-60"
            >
              {isPending ? "Loading…" : "Apply"}
            </button>
          </div>
        </label>
      )}
    </form>
  );
}
