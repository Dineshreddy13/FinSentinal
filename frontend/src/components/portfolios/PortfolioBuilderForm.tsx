"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import {
  createPortfolioAction,
  updatePortfolioAction,
} from "@/app/portfolios/actions";
import type {
  CanonicalEntityOption,
  HoldingInputDTO,
  PortfolioDetailResponse,
} from "@/lib/types";

interface EditableHoldingRow {
  entity_id: number;
  allocation_pct: string;
  notes: string;
}

const TOLERANCE_PCT = 0.01;

export function PortfolioBuilderForm({
  entities,
  existingPortfolio,
}: {
  entities: CanonicalEntityOption[];
  existingPortfolio?: PortfolioDetailResponse;
}) {
  const router = useRouter();
  const [isPending, startTransition] = useTransition();
  const [name, setName] = useState(existingPortfolio?.name ?? "");
  const [description, setDescription] = useState(existingPortfolio?.description ?? "");
  const [rows, setRows] = useState<EditableHoldingRow[]>(() => {
    if (existingPortfolio && existingPortfolio.holdings.length > 0) {
      return existingPortfolio.holdings.map((h) => ({
        entity_id: h.entity_id,
        allocation_pct: String(h.allocation_pct),
        notes: h.notes ?? "",
      }));
    }
    const defaults = entities.slice(0, 2);
    if (defaults.length === 2) {
      return [
        { entity_id: defaults[0].id, allocation_pct: "50", notes: "" },
        { entity_id: defaults[1].id, allocation_pct: "50", notes: "" },
      ];
    }
    if (defaults.length === 1) {
      return [{ entity_id: defaults[0].id, allocation_pct: "100", notes: "" }];
    }
    return [];
  });
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const selectedEntityIds = new Set(rows.map((r) => r.entity_id));
  const totalPct = rows.reduce((sum, r) => {
    const val = Number(r.allocation_pct);
    return Number.isFinite(val) ? sum + val : sum;
  }, 0);
  const isSumValid = Math.abs(totalPct - 100.0) <= TOLERANCE_PCT;

  function handleAddHolding() {
    const nextEntity = entities.find((e) => !selectedEntityIds.has(e.id));
    if (!nextEntity) return;
    setRows((prev) => [
      ...prev,
      { entity_id: nextEntity.id, allocation_pct: "0", notes: "" },
    ]);
  }

  function handleRemoveRow(index: number) {
    if (rows.length <= 1) return;
    setRows((prev) => prev.filter((_, idx) => idx !== index));
  }

  function handleDistributeEqually() {
    if (rows.length === 0) return;
    const base = Math.floor((10000 / rows.length)) / 100;
    const remainder = Number((100 - base * rows.length).toFixed(2));
    setRows((prev) =>
      prev.map((row, idx) => ({
        ...row,
        allocation_pct: (idx === 0 ? base + remainder : base).toFixed(2),
      }))
    );
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);

    if (!name.trim()) {
      setErrorMsg("Portfolio name is required.");
      return;
    }
    if (rows.length === 0) {
      setErrorMsg("Add at least one canonical company holding.");
      return;
    }

    const seen = new Set<number>();
    const holdingsPayload: HoldingInputDTO[] = [];
    for (const row of rows) {
      if (seen.has(row.entity_id)) {
        setErrorMsg("Duplicate company holdings are not permitted within one portfolio.");
        return;
      }
      seen.add(row.entity_id);
      const pct = Number(row.allocation_pct);
      if (!Number.isFinite(pct) || pct <= 0 || pct > 100) {
        setErrorMsg("Every holding allocation must be greater than 0% and at most 100%.");
        return;
      }
      holdingsPayload.push({
        entity_id: row.entity_id,
        allocation_pct: pct,
        notes: row.notes.trim() || null,
      });
    }

    if (!isSumValid) {
      setErrorMsg(
        `Total allocation must equal 100.00% (±${TOLERANCE_PCT}%); currently ${totalPct.toFixed(2)}%.`
      );
      return;
    }

    startTransition(async () => {
      const result = existingPortfolio
        ? await updatePortfolioAction(existingPortfolio.id, {
            name: name.trim(),
            description: description.trim() || null,
            holdings: holdingsPayload,
          })
        : await createPortfolioAction({
            name: name.trim(),
            description: description.trim() || null,
            holdings: holdingsPayload,
          });

      if (!result.ok) {
        setErrorMsg(result.error);
        return;
      }
      router.push(`/portfolios/${result.data.id}`);
      router.refresh();
    });
  }

  if (entities.length === 0) {
    return (
      <div className="rounded-lg border border-amber-200 bg-amber-50 p-5 text-xs text-amber-900">
        No canonical NIFTY 50 company entities are present in PostgreSQL. Run{" "}
        <code className="font-mono">uv run python scripts/process_events.py</code> first to seed
        the entity registry.
      </div>
    );
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      {errorMsg && (
        <div
          role="alert"
          className="rounded-md border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800"
        >
          {errorMsg}
        </div>
      )}

      {/* Portfolio Metadata */}
      <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs space-y-4">
        <h2 className="text-sm font-semibold text-[#0F2942]">Portfolio Details</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="flex flex-col gap-1.5 text-xs">
            <span className="font-medium text-slate-700">Portfolio Name *</span>
            <input
              type="text"
              required
              maxLength={120}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., NIFTY Core Financials & IT"
              className="h-9 rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-900 focus:border-[#0F2942] focus:outline-none"
            />
          </label>
          <label className="flex flex-col gap-1.5 text-xs">
            <span className="font-medium text-slate-700">Research Objective / Notes</span>
            <input
              type="text"
              maxLength={500}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional description of scope or benchmark theme"
              className="h-9 rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-900 focus:border-[#0F2942] focus:outline-none"
            />
          </label>
        </div>
      </div>

      {/* Holdings & Allocation Weights Editor */}
      <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-[#0F2942]">
              Holdings &amp; Allocation Weights
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Select unique canonical entities and assign positive percentages totaling 100.00%
              (±{TOLERANCE_PCT}%).
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded-md border px-2.5 py-1 text-xs font-semibold tabular-nums ${
                isSumValid
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                  : "border-amber-200 bg-amber-50 text-amber-800"
              }`}
            >
              Total: {totalPct.toFixed(2)}%
            </span>
            <button
              type="button"
              onClick={handleDistributeEqually}
              className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Equal Weights
            </button>
            <button
              type="button"
              onClick={handleAddHolding}
              disabled={rows.length >= entities.length}
              className="rounded-md border border-[#0F2942]/30 bg-[#0F2942]/5 px-2.5 py-1 text-xs font-medium text-[#0F2942] hover:bg-[#0F2942]/10 disabled:opacity-50"
            >
              + Add Holding
            </button>
          </div>
        </div>

        <div className="space-y-3">
          {rows.map((row, idx) => (
            <div
              key={`${row.entity_id}-${idx}`}
              className="grid gap-3 rounded-md border border-slate-200 bg-slate-50/50 p-3 sm:grid-cols-12 sm:items-center"
            >
              <div className="sm:col-span-5">
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  Canonical Company
                </label>
                <select
                  value={row.entity_id}
                  onChange={(e) => {
                    const nextId = Number(e.target.value);
                    setRows((prev) =>
                      prev.map((item, i) => (i === idx ? { ...item, entity_id: nextId } : item))
                    );
                  }}
                  className="h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 text-xs text-slate-900 focus:border-[#0F2942] focus:outline-none"
                >
                  {entities.map((ent) => {
                    const usedElsewhere =
                      selectedEntityIds.has(ent.id) && ent.id !== row.entity_id;
                    return (
                      <option key={ent.id} value={ent.id} disabled={usedElsewhere}>
                        {ent.ticker ? `${ent.ticker} — ` : ""}
                        {ent.canonical_name}
                        {ent.sector ? ` (${ent.sector})` : ""}
                      </option>
                    );
                  })}
                </select>
              </div>

              <div className="sm:col-span-2">
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  Weight (%)
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  max="100"
                  required
                  value={row.allocation_pct}
                  onChange={(e) => {
                    const val = e.target.value;
                    setRows((prev) =>
                      prev.map((item, i) => (i === idx ? { ...item, allocation_pct: val } : item))
                    );
                  }}
                  className="h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 text-xs text-slate-900 tabular-nums focus:border-[#0F2942] focus:outline-none"
                />
              </div>

              <div className="sm:col-span-4">
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  Holding Note (Optional)
                </label>
                <input
                  type="text"
                  maxLength={255}
                  value={row.notes}
                  onChange={(e) => {
                    const val = e.target.value;
                    setRows((prev) =>
                      prev.map((item, i) => (i === idx ? { ...item, notes: val } : item))
                    );
                  }}
                  placeholder="Optional thesis note"
                  className="h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 text-xs text-slate-900 focus:border-[#0F2942] focus:outline-none"
                />
              </div>

              <div className="sm:col-span-1 sm:text-right sm:pt-4">
                <button
                  type="button"
                  onClick={() => handleRemoveRow(idx)}
                  disabled={rows.length <= 1}
                  className="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] font-medium text-rose-700 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Remove
                </button>
              </div>
            </div>
          ))}
        </div>

        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-slate-200 pt-4">
          <button
            type="button"
            onClick={() => router.back()}
            className="rounded-md border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={isPending || !isSumValid}
            className="rounded-md bg-[#0F2942] px-4 py-2 text-xs font-medium text-white hover:bg-[#1E3A5F] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isPending
              ? "Saving Portfolio…"
              : existingPortfolio
                ? "Save Portfolio & Holdings"
                : "Create Portfolio"}
          </button>
        </div>
      </div>
    </form>
  );
}
