"use client";

import { useEffect } from "react";

import { ErrorState } from "@/components/ui/StatePanels";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <div className="space-y-4">
      <ErrorState
        title="Unable to render view"
        message={error.message || "An unexpected error occurred while loading data."}
      />
      <button
        type="button"
        onClick={reset}
        className="rounded-md border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-medium text-[#0F2942] hover:bg-slate-50"
      >
        Retry Request
      </button>
    </div>
  );
}
