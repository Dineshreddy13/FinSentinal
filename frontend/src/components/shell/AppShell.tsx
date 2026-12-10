import type { ReactNode } from "react";
import Link from "next/link";

import { MobileNavToggle, SidebarLinks } from "@/components/shell/SidebarNav";
import { fetchBackendHealth } from "@/lib/api";

export async function AppShell({ children }: { children: ReactNode }) {
  const health = await fetchBackendHealth();

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-[#0F172A]">
      {/* Fixed Left Sidebar (Desktop) */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col border-r border-slate-200 bg-white lg:flex">
        <div className="flex h-14 items-center gap-2.5 border-b border-slate-200 px-5">
          <div className="flex h-7 w-7 items-center justify-center rounded-md bg-[#0F2942] text-xs font-bold tracking-tight text-white">
            FS
          </div>
          <div>
            <Link href="/" className="text-sm font-semibold tracking-tight text-[#0F2942]">
              FinSentinel
            </Link>
            <p className="text-[11px] leading-none text-slate-500">NIFTY 50 Research</p>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto">
          <div className="px-4 pt-4">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Research Workspace
            </p>
          </div>
          <SidebarLinks />
        </div>

        <div className="border-t border-slate-200 bg-slate-50/70 p-4 text-xs text-slate-600">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium text-slate-700">API &amp; PostgreSQL</span>
            {health.ok ? (
              <span className="inline-flex items-center gap-1.5 font-medium text-emerald-700">
                <span className="h-2 w-2 rounded-full bg-emerald-600" />
                Connected
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 font-medium text-rose-700">
                <span className="h-2 w-2 rounded-full bg-rose-600" />
                Unavailable
              </span>
            )}
          </div>
          <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
            Academic deterministic analysis. Local ProsusAI/finbert inference. Timestamps shown in
            IST.
          </p>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex min-h-screen flex-col lg:pl-64">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-slate-200 bg-white/95 px-4 backdrop-blur-xs sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <MobileNavToggle />
            <Link
              href="/"
              className="flex items-center gap-2 text-sm font-semibold text-[#0F2942] lg:hidden"
            >
              <span className="flex h-6 w-6 items-center justify-center rounded bg-[#0F2942] text-[11px] font-bold text-white">
                FS
              </span>
              FinSentinel
            </Link>
            <span className="hidden text-xs font-medium text-slate-500 sm:inline">
              Academic Multi-Agent Financial Research &amp; Risk Analysis Platform
            </span>
          </div>

          <div className="flex items-center gap-3 text-xs">
            <span className="hidden rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-medium text-slate-600 sm:inline">
              Asia/Kolkata (IST)
            </span>
            {health.ok ? (
              <span className="inline-flex items-center gap-1.5 rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1 font-medium text-emerald-800">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />
                Backend Healthy
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 font-medium text-rose-800">
                <span className="h-1.5 w-1.5 rounded-full bg-rose-600" />
                Backend Offline
              </span>
            )}
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8">
          {children}
        </main>
      </div>
    </div>
  );
}
