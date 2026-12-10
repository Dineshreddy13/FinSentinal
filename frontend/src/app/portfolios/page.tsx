import Link from "next/link";

import { Badge } from "@/components/ui/Badge";
import { MetricCard } from "@/components/ui/MetricCard";
import { PageHeader } from "@/components/ui/PageHeader";
import { EmptyState, ErrorState } from "@/components/ui/StatePanels";
import { BackendApiError, getPortfoliosList } from "@/lib/api";
import { formatIstDateTime } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function PortfoliosOverviewPage() {
  let data;
  try {
    data = await getPortfoliosList(1, 50);
  } catch (err) {
    const message =
      err instanceof BackendApiError ? err.message : "Failed to load portfolios.";
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow="Portfolio Management"
          title="Research Portfolios & Event Exposure"
          description="Construct academic NIFTY 50 equity allocations summing to 100% and evaluate deterministic financial event exposure."
        />
        <ErrorState message={message} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Portfolio Management"
        title="Research Portfolios & Event Exposure"
        description="Local academic portfolio workspace referencing canonical NIFTY 50 entities (no market-price dependencies, optimization, or authentication)."
        actions={
          <Link
            href="/portfolios/new"
            className="inline-flex items-center rounded-md bg-[#0F2942] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1E3A5F]"
          >
            + Create Portfolio
          </Link>
        }
      />

      <section className="grid gap-4 sm:grid-cols-3">
        <MetricCard
          label="Configured Portfolios"
          value={data.total}
          sublabel="Persisted in PostgreSQL"
          badge={<Badge tone="navy">INR Scope</Badge>}
        />
        <MetricCard
          label="Allocation Constraint"
          value={`100.00% ±${data.allocation_tolerance_pct}%`}
          sublabel="Positive weights, unique canonical companies"
        />
        <MetricCard
          label="Exposure Scope"
          value="Direct · Sector · Ambiguous"
          sublabel="Deterministic event overlap (no predicted losses)"
        />
      </section>

      {data.items.length === 0 ? (
        <EmptyState
          title="No portfolios created yet"
          description="Create your first weighted NIFTY 50 research portfolio to inspect direct company exposure, sector spillover, and ambiguous/unresolved event alerts."
          resetHref="/portfolios/new"
          resetLabel="Create First Portfolio"
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {data.items.map((portfolio) => (
            <article
              key={portfolio.id}
              className="flex flex-col justify-between rounded-lg border border-slate-200 bg-white p-5 shadow-2xs"
            >
              <div>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <Link
                      href={`/portfolios/${portfolio.id}`}
                      className="text-base font-semibold text-[#0F2942] hover:underline"
                    >
                      {portfolio.name}
                    </Link>
                    <p className="mt-1 text-xs text-slate-500">
                      {portfolio.description || "No research description provided."}
                    </p>
                  </div>
                  <Badge tone="positive" className="tabular-nums">
                    {portfolio.total_allocation_pct.toFixed(2)}% Allocated
                  </Badge>
                </div>

                <dl className="mt-4 grid grid-cols-3 gap-3 border-y border-slate-100 py-3 text-xs">
                  <div>
                    <dt className="text-slate-500">Holdings</dt>
                    <dd className="mt-0.5 font-semibold text-slate-900 tabular-nums">
                      {portfolio.holdings_count}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Currency</dt>
                    <dd className="mt-0.5 font-semibold text-slate-900">
                      {portfolio.base_currency}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Updated (IST)</dt>
                    <dd className="mt-0.5 font-medium text-slate-700 tabular-nums">
                      {formatIstDateTime(portfolio.updated_at_utc)}
                    </dd>
                  </div>
                </dl>
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
                <Link
                  href={`/portfolios/${portfolio.id}`}
                  className="inline-flex items-center rounded-md bg-[#0F2942] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#1E3A5F]"
                >
                  View Exposure Dashboard &rarr;
                </Link>
                <Link
                  href={`/portfolios/${portfolio.id}/edit`}
                  className="inline-flex items-center rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Edit Holdings
                </Link>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
