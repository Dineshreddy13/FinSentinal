import Link from "next/link";

import { Badge, ResolutionStatusBadge } from "@/components/ui/Badge";
import { FilterBar } from "@/components/ui/FilterControls";
import { PageHeader } from "@/components/ui/PageHeader";
import { PaginationControls } from "@/components/ui/PaginationControls";
import { EmptyState, ErrorState } from "@/components/ui/StatePanels";
import { BackendApiError, getEventsList } from "@/lib/api";
import {
  formatConfidence,
  formatIstDate,
  humanizeToken,
  truncateText,
} from "@/lib/format";

export const dynamic = "force-dynamic";

function parsePositiveInt(raw: string | undefined, fallback: number): number {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 ? n : fallback;
}

export default async function EventsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  const page = parsePositiveInt(typeof sp.page === "string" ? sp.page : undefined, 1);
  const category = typeof sp.category === "string" ? sp.category : "";
  const needsReview = typeof sp.needs_review === "string" ? sp.needs_review : "";
  const resolutionStatus =
    typeof sp.resolution_status === "string" ? sp.resolution_status : "";

  let data;
  try {
    data = await getEventsList({
      page,
      pageSize: 15,
      category: category || undefined,
      needsReview: needsReview || undefined,
      resolutionStatus: resolutionStatus || undefined,
    });
  } catch (err) {
    const message =
      err instanceof BackendApiError ? err.message : "Failed to load financial events.";
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow="Financial Events"
          title="Extracted & Deduplicated Financial Events"
          description="Deterministic taxonomy classification, entity role resolution, extraction confidence, and supporting article evidence."
        />
        <ErrorState message={message} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Financial Events"
        title="Extracted & Deduplicated Financial Events"
        description="Structured events derived deterministically from persisted disclosures without speculative impact scores or fuzzy entity guessing."
        actions={
          <Badge tone="navy" className="tabular-nums">
            {data.total} Events
          </Badge>
        }
      />

      <FilterBar
        basePath="/events"
        selects={[
          {
            name: "category",
            label: "Event Category",
            value: category,
            allLabel: "All Categories",
            options: data.available_categories.map((cat) => ({
              value: cat,
              label: humanizeToken(cat),
            })),
          },
          {
            name: "needs_review",
            label: "Review Status",
            value: needsReview,
            allLabel: "All Review States",
            options: [
              { value: "true", label: "Needs Review" },
              { value: "false", label: "No Review Flag" },
            ],
          },
          {
            name: "resolution_status",
            label: "Entity Resolution",
            value: resolutionStatus,
            allLabel: "All Resolution States",
            options: data.available_resolution_statuses.map((st) => ({
              value: st,
              label: humanizeToken(st),
            })),
          },
        ]}
      />

      {data.items.length === 0 ? (
        <EmptyState
          title="No matching financial events found"
          description="No deduplicated financial events match the current category, review, or entity-resolution filters."
          resetHref={
            category || needsReview || resolutionStatus ? "/events" : undefined
          }
        />
      ) : (
        <div className="space-y-4">
          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-2xs">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
                <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th className="px-4 py-3">Category &amp; Event Headline</th>
                    <th className="px-4 py-3">Affected Entities</th>
                    <th className="px-4 py-3">Confidence &amp; Certainty</th>
                    <th className="px-4 py-3">Review &amp; Resolution</th>
                    <th className="px-4 py-3">Evidence</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {data.items.map((ev) => (
                    <tr key={ev.id} className="align-top hover:bg-slate-50/70">
                      <td className="max-w-lg px-4 py-3.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge tone="navy">{humanizeToken(ev.event_category)}</Badge>
                          <span className="text-[11px] text-slate-500 tabular-nums">
                            {formatIstDate(ev.event_date_utc ?? ev.first_seen_at_utc)}
                          </span>
                        </div>
                        <Link
                          href={`/events/${ev.id}`}
                          className="mt-1.5 block font-medium text-[#0F2942] hover:underline"
                        >
                          {ev.headline}
                        </Link>
                        {ev.evidences[0]?.evidence_snippet && (
                          <p className="mt-1 text-xs leading-relaxed text-slate-600">
                            {truncateText(ev.evidences[0].evidence_snippet, 150)}
                          </p>
                        )}
                      </td>

                      <td className="max-w-xs px-4 py-3.5 text-xs">
                        {ev.entities.length === 0 ? (
                          <span className="text-slate-400">No entity linked</span>
                        ) : (
                          <div className="space-y-1.5">
                            {ev.entities.map((ent) => (
                              <div
                                key={ent.id}
                                className="flex flex-wrap items-center gap-1.5"
                              >
                                <span className="font-medium text-slate-800">
                                  {ent.ticker || ent.canonical_name || ent.mention_text}
                                </span>
                                <ResolutionStatusBadge status={ent.resolution_status} />
                              </div>
                            ))}
                          </div>
                        )}
                      </td>

                      <td className="whitespace-nowrap px-4 py-3.5 text-xs">
                        <div className="font-semibold text-[#0F2942] tabular-nums">
                          {formatConfidence(ev.extraction_confidence)}
                        </div>
                        <p className="mt-1 text-[11px] text-slate-500">
                          {humanizeToken(ev.factual_certainty)}
                        </p>
                      </td>

                      <td className="px-4 py-3.5 text-xs">
                        <div className="flex flex-wrap gap-1.5">
                          <ResolutionStatusBadge status={ev.resolution_status} />
                          {ev.needs_review ? (
                            <Badge tone="amber">Needs Review</Badge>
                          ) : (
                            <Badge tone="positive">Clear</Badge>
                          )}
                        </div>
                        {ev.review_reason && (
                          <p className="mt-1.5 max-w-xs text-[11px] leading-snug text-amber-800">
                            {truncateText(ev.review_reason, 90)}
                          </p>
                        )}
                      </td>

                      <td className="whitespace-nowrap px-4 py-3.5 text-xs">
                        <Link
                          href={`/events/${ev.id}`}
                          className="font-medium text-[#1E3A5F] hover:underline tabular-nums"
                        >
                          {ev.evidence_count} article(s) &rarr;
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="px-4 pb-4">
              <PaginationControls
                basePath="/events"
                page={data.page}
                totalPages={data.total_pages}
                totalItems={data.total}
                pageSize={data.page_size}
                params={{
                  category: category || undefined,
                  needs_review: needsReview || undefined,
                  resolution_status: resolutionStatus || undefined,
                }}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
