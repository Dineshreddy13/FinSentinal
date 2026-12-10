"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { deletePortfolioAction } from "@/app/portfolios/actions";

export function DeletePortfolioButton({
  portfolioId,
  portfolioName,
}: {
  portfolioId: number;
  portfolioName: string;
}) {
  const router = useRouter();
  const [confirming, setConfirming] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [isPending, startTransition] = useTransition();

  function handleDelete() {
    setErrorMsg(null);
    startTransition(async () => {
      const res = await deletePortfolioAction(portfolioId);
      if (!res.ok) {
        setErrorMsg(res.error);
        setConfirming(false);
        return;
      }
      router.push("/portfolios");
      router.refresh();
    });
  }

  return (
    <div className="space-y-2">
      {!confirming ? (
        <button
          type="button"
          onClick={() => setConfirming(true)}
          className="rounded-md border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50"
        >
          Delete Portfolio
        </button>
      ) : (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs">
          <span className="font-medium text-rose-900">
            Delete &ldquo;{portfolioName}&rdquo;?
          </span>
          <button
            type="button"
            disabled={isPending}
            onClick={handleDelete}
            className="rounded bg-rose-700 px-2.5 py-1 font-medium text-white hover:bg-rose-800 disabled:opacity-60"
          >
            {isPending ? "Deleting…" : "Confirm Delete"}
          </button>
          <button
            type="button"
            disabled={isPending}
            onClick={() => setConfirming(false)}
            className="rounded border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
          >
            Cancel
          </button>
        </div>
      )}
      {errorMsg && <p className="text-xs text-rose-700">{errorMsg}</p>}
    </div>
  );
}
