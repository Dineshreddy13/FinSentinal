"use client";

import { useEffect, useState } from "react";

interface HealthPayload {
  status: string;
  database: string;
  pgvector_enabled: boolean;
  timestamp_utc: string;
  detail?: string | null;
}

type CheckState =
  | { kind: "loading" }
  | { kind: "ready"; payload: HealthPayload }
  | { kind: "error"; message: string };

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export function HealthStatus() {
  const [state, setState] = useState<CheckState>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();

    async function fetchHealth() {
      try {
        const res = await fetch(`${API_BASE_URL}/health`, {
          signal: controller.signal,
          cache: "no-store",
        });
        const data = (await res.json()) as HealthPayload;
        setState({ kind: "ready", payload: data });
      } catch (err) {
        if (controller.signal.aborted) return;
        setState({
          kind: "error",
          message: err instanceof Error ? err.message : "Backend unreachable",
        });
      }
    }

    fetchHealth();
    return () => controller.abort();
  }, []);

  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 text-sm">
      <div className="flex items-center justify-between gap-4">
        <span className="font-medium text-slate-200">Backend Health</span>
        <span className="font-mono text-xs text-slate-400">
          GET {API_BASE_URL}/health
        </span>
      </div>

      {state.kind === "loading" && (
        <p className="mt-2 text-slate-400">Checking backend connectivity...</p>
      )}

      {state.kind === "error" && (
        <p className="mt-2 text-amber-400">
          Unavailable ({state.message}). Start the FastAPI server and PostgreSQL
          to verify live connectivity.
        </p>
      )}

      {state.kind === "ready" && (
        <dl className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-3">
          <div>
            <dt className="text-slate-400">API Status</dt>
            <dd
              className={
                state.payload.status === "ok"
                  ? "font-semibold text-emerald-400"
                  : "font-semibold text-amber-400"
              }
            >
              {state.payload.status}
            </dd>
          </div>
          <div>
            <dt className="text-slate-400">Database</dt>
            <dd className="font-medium text-slate-200">
              {state.payload.database}
            </dd>
          </div>
          <div>
            <dt className="text-slate-400">pgvector</dt>
            <dd className="font-medium text-slate-200">
              {state.payload.pgvector_enabled ? "enabled" : "not enabled"}
            </dd>
          </div>
        </dl>
      )}
    </div>
  );
}
