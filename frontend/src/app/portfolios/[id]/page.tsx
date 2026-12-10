import Link from "next/link";
import { notFound } from "next/navigation";

import { AllocationBar } from "@/components/portfolios/AllocationBar";
import { Badge, ResolutionStatusBadge } from "@/components/ui/Badge";
import { FilterBar } from "@/components/ui/FilterControls";
import { MetricCard } from "@/components/ui/MetricCard";
import { PageHeader } from "@/components/ui/PageHeader";
import { PaginationControls } from "@/components/ui/PaginationControls";
import { EmptyState, ErrorState } from "@/components/ui/StatePanels";
import {
  BackendApiError,
  getPortfolioExposure,
  getPortfolioExposureEvents,
} from "@/lib/api";
import {
  formatConfidence,
  formatIstDate,
  formatIstDateTime,
  humanizeToken,
  truncateText,
} from "@/lib/format";

export const dynamic = "force-dynamic";

function parsePositiveInt(raw: string | undefined, fallback: number): number {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 ? n : fallback;
}

function exposureBadge(classification: string) {
  if (classification === "direct") return <Badge tone="navy">Direct Company</Badge>;
  if (classification === "direct_and_sector") {
    return <Badge tone="navy">Direct + Sector</Badge>;
  }
  if (classification === "sector") return <Badge tone="slate">Sector Spillover</Badge>;
  return <Badge tone="amber">Ambiguous / Unresolved</Badge>;
}

export default async function PortfolioExposureDashboardPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { id } = await params;
  const portfolioId = Number(id);
  if (!Number.isInteger(portfolioId) || portfolioId < 1) {
    notFound();
  }

  const sp = await searchParams;
  const page = parsePositiveInt(typeof sp.page === "string" ? sp.page : undefined, 1);
  const exposureType = typeof sp.exposure_type === "string" ? sp.exposure_type : "";
  const category = typeof sp.category === "string" ? sp.category : "";

  let exposure;
  let eventFeed;
  try {
    [exposure, eventFeed] = await Promise.all([
      getPortfolioExposure(portfolioId),
      getPortfolioExposureEvents(portfolioId, {
        page,
        pageSize: 10,
        exposureType: exposureType || undefined,
        category: category || undefined,
      }),
    ]);
  } catch (err) {
    const message =
      err instanceof BackendApiError ? err.message : "Failed to compute portfolio exposure.";
    return (
      <div className="space-y-6">
        <Link href="/portfolios" className="text-xs font-medium text-[#1E3A5F] hover:underline">
          &larr; Back to Portfolios
        </Link>
        <ErrorState message={message} />
      </div>
    );
  }

  if (!exposure || !eventFeed) {
    notFound();
  }

  const { portfolio } = exposure;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link href="/portfolios" className="text-xs font-medium text-[#1E3A5F] hover:underline">
          &larr; Back to Portfolios
        </Link>
        <span className="text-xs text-slate-500 tabular-nums">
          Computed {formatIstDateTime(exposure.generated_at_utc)}
        </span>
      </div>

      <PageHeader
        eyebrow={`Portfolio #${portfolio.id} · ${portfolio.base_currency}`}
        title={portfolio.name}
        description={
          portfolio.description ||
          "Deterministic direct company, sector-level, and unresolved/ambiguous event exposure breakdown."
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="positive" className="tabular-nums">
              {portfolio.total_allocation_pct.toFixed(2)}% Allocated
            </Badge>
            <Link
              href={`/portfolios/${portfolio.id}/edit`}
              className="inline-flex items-center rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-[#0F2942] hover:bg-slate-50"
            >
              Edit Holdings &amp; Weights
            </Link>
          </div>
        }
      />

      {/* Deterministic Methodology Boundary */}
      <div className="rounded-lg border border-[#0F2942]/20 bg-[#0F2942]/5 px-4 py-3 text-xs leading-relaxed text-slate-700">
        <strong className="font-semibold text-[#0F2942]">
          Deterministic Exposure Methodology:
        </strong>{" "}
        {exposure.boundary_note}
      </div>

      {/* Primary KPI Cards */}
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <MetricCard
          label="Direct Portfolio Exposure (E)"
          value={`${exposure.direct_exposure_pct.toFixed(2)}%`}
          sublabel={`${exposure.direct_holding_count} unique holding(s) across ${exposure.direct_event_count} event(s)`}
          badge={
            exposure.direct_exposure_pct > 0 ? (
              <Badge tone="navy">Direct</Badge>
            ) : (
              <Badge tone="slate">None</Badge>
            )
          }
        />
        <MetricCard
          label="Sector-Level Exposure"
          value={`${exposure.sector_exposure_pct.toFixed(2)}%`}
          sublabel={`${exposure.sector_holding_count} sector holding(s) across ${exposure.sector_event_count} event(s)`}
          badge={
            exposure.sector_exposure_pct > 0 ? (
              <Badge tone="slate">Sector</Badge>
            ) : (
              <Badge tone="outline">None</Badge>
            )
          }
        />
        <MetricCard
          label="Unique Exposed Weight"
          value={`${exposure.unique_total_exposure_pct.toFixed(2)}%`}
          sublabel="Deduplicated union (Direct ∪ Sector ≤ 100%)"
          badge={<Badge tone="positive">Deduplicated</Badge>}
        />
        <MetricCard
          label="Ambiguous / Unresolved"
          value={`${exposure.ambiguous_event_count + exposure.unresolved_event_count}`}
          sublabel={`${exposure.ambiguous_relevant_event_count} ambiguous overlapping holding candidate(s) (excluded from E)`}
          badge={<Badge tone="amber">Excluded from E</Badge>}
        />
      </section>

      {/* Allocation Bar & Sector Breakdown */}
      <section className="grid gap-6 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs lg:col-span-2">
          <div className="flex items-center justify-between gap-2 mb-4">
            <div>
              <h2 className="text-sm font-semibold text-[#0F2942]">
                Portfolio Allocation Breakdown ({portfolio.holdings_count} Holdings)
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                User-supplied target portfolio weights across canonical NIFTY 50 entities.
              </p>
            </div>
          </div>
          <AllocationBar holdings={portfolio.holdings} />
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs">
          <h2 className="text-sm font-semibold text-[#0F2942]">Sector Weight &amp; Overlap</h2>
          <div className="mt-3 overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
                <tr>
                  <th className="px-2.5 py-2">Sector</th>
                  <th className="px-2.5 py-2">Weight</th>
                  <th className="px-2.5 py-2">Unique Exp.</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 tabular-nums">
                {exposure.sector_breakdown.map((sec) => (
                  <tr key={sec.sector}>
                    <td className="px-2.5 py-2 font-medium text-slate-800">
                      <div>{sec.sector}</div>
                      <div className="text-[11px] text-slate-500">
                        {sec.direct_event_count} direct · {sec.sector_event_count} sector
                      </div>
                    </td>
                    <td className="px-2.5 py-2 text-slate-700">
                      {sec.portfolio_weight_pct.toFixed(2)}%
                    </td>
                    <td className="px-2.5 py-2 font-semibold text-[#0F2942]">
                      {sec.unique_exposed_weight_pct.toFixed(2)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      {/* Company-Level Exposure Table */}
      <section className="rounded-lg border border-slate-200 bg-white shadow-2xs">
        <div className="border-b border-slate-200 px-5 py-3.5">
          <h2 className="text-sm font-semibold text-[#0F2942]">
            Company-Level Exposure Matrix
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Unique direct and sector-level event matches per holding without duplicate counting.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
            <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
              <tr>
                <th className="px-4 py-2.5">Company Holding</th>
                <th className="px-4 py-2.5">Sector</th>
                <th className="px-4 py-2.5">Weight</th>
                <th className="px-4 py-2.5">Direct Exposure</th>
                <th className="px-4 py-2.5">Sector Exposure</th>
                <th className="px-4 py-2.5">Ambiguous</th>
                <th className="px-4 py-2.5">Linked Events</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {exposure.company_exposures.map((comp) => (
                <tr key={comp.entity_id} className="align-top hover:bg-slate-50/70">
                  <td className="px-4 py-3">
                    <div className="font-semibold text-[#0F2942]">
                      {comp.ticker || comp.canonical_key}
                    </div>
                    <div className="text-[11px] text-slate-500">{comp.canonical_name}</div>
                  </td>
                  <td className="px-4 py-3 text-slate-700">{comp.sector || "—"}</td>
                  <td className="px-4 py-3 font-semibold text-slate-900 tabular-nums">
                    {comp.allocation_pct.toFixed(2)}%
                  </td>
                  <td className="px-4 py-3 tabular-nums">
                    {comp.has_direct_exposure ? (
                      <Badge tone="navy">
                        {comp.direct_exposure_pct.toFixed(2)}% ({comp.direct_event_count})
                      </Badge>
                    ) : (
                      <span className="text-slate-400">0.00%</span>
                    )}
                  </td>
                  <td className="px-4 py-3 tabular-nums">
                    {comp.has_sector_exposure ? (
                      <Badge tone="slate">
                        {comp.sector_exposure_pct.toFixed(2)}% ({comp.sector_event_count})
                      </Badge>
                    ) : (
                      <span className="text-slate-400">0.00%</span>
                    )}
                  </td>
                  <td className="px-4 py-3 tabular-nums">
                    {comp.ambiguous_candidate_count > 0 ? (
                      <Badge tone="amber">{comp.ambiguous_candidate_count} candidate(s)</Badge>
                    ) : (
                      <span className="text-slate-400">0</span>
                    )}
                  </td>
                  <td className="max-w-sm px-4 py-3">
                    {comp.events.length === 0 ? (
                      <span className="text-slate-400">No persisted events</span>
                    ) : (
                      <ul className="space-y-1">
                        {comp.events.slice(0, 3).map((evRef) => (
                          <li key={`${evRef.event_id}-${evRef.exposure_type}`}>
                            <Link
                              href={`/events/${evRef.event_id}`}
                              className="font-medium text-[#1E3A5F] hover:underline"
                            >
                              {truncateText(evRef.headline, 65)}
                            </Link>
                            <span className="ml-1.5 text-[11px] text-slate-500">
                              ({evRef.exposure_type})
                            </span>
                          </li>
                        ))}
                        {comp.events.length > 3 && (
                          <li className="text-[11px] text-slate-500">
                            +{comp.events.length - 3} more event(s)
                          </li>
                        )}
                      </ul>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Filterable & Paginated Event-to-Holding Exposure Table */}
      <section className="space-y-4">
        <div>
          <h2 className="text-base font-semibold text-[#0F2942]">
            Event-to-Holding Exposure &amp; Evidence ({eventFeed.total})
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Inspect persisted financial events mapped to portfolio companies, sectors, or
            ambiguous/unresolved diagnostics alongside supporting articles.
          </p>
        </div>

        <FilterBar
          basePath={`/portfolios/${portfolio.id}`}
          selects={[
            {
              name: "exposure_type",
              label: "Exposure Scope",
              value: exposureType,
              allLabel: "All Relevant Scopes",
              options: [
                { value: "direct", label: "Direct Company Only" },
                { value: "sector", label: "Sector-Level Only" },
                { value: "ambiguous", label: "Ambiguous Relationships" },
                { value: "unresolved", label: "Unresolved Mentions" },
              ],
            },
            {
              name: "category",
              label: "Event Category",
              value: category,
              allLabel: "All Categories",
              options: eventFeed.available_categories.map((cat) => ({
                value: cat,
                label: humanizeToken(cat),
              })),
            },
          ]}
        />

        {eventFeed.items.length === 0 ? (
          <EmptyState
            title="No matching exposure events"
            description="No persisted financial events match the selected exposure scope or category filter."
            resetHref={
              exposureType || category ? `/portfolios/${portfolio.id}` : undefined
            }
          />
        ) : (
          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-2xs">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th className="px-4 py-3">Event &amp; Category</th>
                    <th className="px-4 py-3">Exposure Type &amp; Weight</th>
                    <th className="px-4 py-3">Matched Holdings / Diagnostics</th>
                    <th className="px-4 py-3">Confidence &amp; Status</th>
                    <th className="px-4 py-3">Supporting Evidence</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {eventFeed.items.map((ev) => (
                    <tr key={ev.event_id} className="align-top hover:bg-slate-50/70">
                      <td className="max-w-md px-4 py-3.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge tone="navy">{humanizeToken(ev.event_category)}</Badge>
                          <span className="text-[11px] text-slate-500 tabular-nums">
                            {formatIstDate(ev.event_date_utc)}
                          </span>
                        </div>
                        <Link
                          href={`/events/${ev.event_id}`}
                          className="mt-1.5 block text-sm font-medium text-[#0F2942] hover:underline"
                        >
                          {ev.headline}
                        </Link>
                      </td>

                      <td className="whitespace-nowrap px-4 py-3.5 tabular-nums">
                        {exposureBadge(ev.exposure_classification)}
                        <div className="mt-1.5 space-y-0.5 text-[11px] text-slate-600">
                          <div>Direct: {ev.direct_exposure_pct.toFixed(2)}%</div>
                          <div>Sector: {ev.sector_exposure_pct.toFixed(2)}%</div>
                        </div>
                      </td>

                      <td className="max-w-sm px-4 py-3.5 space-y-1.5">
                        {ev.direct_holdings.map((m) => (
                          <div
                            key={`d-${m.entity_id}`}
                            className="rounded border border-[#0F2942]/20 bg-[#0F2942]/5 px-2 py-1"
                          >
                            <span className="font-semibold text-[#0F2942]">
                              {m.ticker || m.canonical_name} ({m.allocation_pct.toFixed(2)}%)
                            </span>
                            <div className="text-[11px] text-slate-600">
                              {m.match_method} · {humanizeToken(m.relationship_role)}
                            </div>
                          </div>
                        ))}
                        {ev.sector_holdings.map((m) => (
                          <div
                            key={`s-${m.entity_id}`}
                            className="rounded border border-slate-200 bg-slate-50 px-2 py-1"
                          >
                            <span className="font-medium text-slate-800">
                              {m.ticker || m.canonical_name} ({m.allocation_pct.toFixed(2)}%)
                            </span>
                            <div className="text-[11px] text-slate-500">
                              {m.match_method}
                            </div>
                          </div>
                        ))}
                        {ev.ambiguous_or_unresolved_mentions.map((am, idx) => (
                          <div
                            key={`a-${idx}`}
                            className="rounded border border-amber-200 bg-amber-50/70 px-2 py-1"
                          >
                            <span className="font-medium text-amber-900">
                              {am.mention_text} ({am.resolution_status})
                            </span>
                            {am.candidate_entity_keys.length > 0 && (
                              <div className="text-[11px] text-amber-800">
                                Candidates: {am.candidate_entity_keys.join(", ")}
                              </div>
                            )}
                          </div>
                        ))}
                      </td>

                      <td className="whitespace-nowrap px-4 py-3.5">
                        <div className="font-semibold text-slate-900 tabular-nums">
                          {formatConfidence(ev.extraction_confidence)}
                        </div>
                        <div className="mt-1 flex flex-wrap gap-1">
                          <ResolutionStatusBadge status={ev.resolution_status} />
                          {ev.needs_review && <Badge tone="amber">Needs Review</Badge>}
                        </div>
                      </td>

                      <td className="max-w-xs px-4 py-3.5">
                        {ev.evidences.length === 0 ? (
                          <span className="text-slate-400">No evidence linked</span>
                        ) : (
                          <ul className="space-y-1.5">
                            {ev.evidences.slice(0, 2).map((evi) => (
                              <li key={evi.id} className="text-[11px]">
                                <Link
                                  href={`/news/${evi.news_item_id}`}
                                  className="font-medium text-[#1E3A5F] hover:underline"
                                >
                                  {truncateText(evi.evidence_title, 70)}
                                </Link>
                                <div className="text-slate-500">{evi.source_attribution}</div>
                              </li>
                            ))}
                          </ul>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="px-4 pb-4">
              <PaginationControls
                basePath={`/portfolios/${portfolio.id}`}
                page={eventFeed.page}
                totalPages={eventFeed.total_pages}
                totalItems={eventFeed.total}
                pageSize={eventFeed.page_size}
                params={{
                  exposure_type: exposureType || undefined,
                  category: category || undefined,
                }}
              />
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
