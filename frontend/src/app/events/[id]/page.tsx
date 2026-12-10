import Link from "next/link";
import { notFound } from "next/navigation";

import { Badge, ResolutionStatusBadge } from "@/components/ui/Badge";
import { PageHeader } from "@/components/ui/PageHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { BackendApiError, getEventDetail } from "@/lib/api";
import {
  formatConfidence,
  formatIstDateTime,
  humanizeToken,
} from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function EventDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const eventId = Number(id);
  if (!Number.isInteger(eventId) || eventId < 1) {
    notFound();
  }

  let ev;
  try {
    ev = await getEventDetail(eventId);
  } catch (err) {
    const message =
      err instanceof BackendApiError ? err.message : "Failed to load financial event details.";
    return (
      <div className="space-y-6">
        <Link href="/events" className="text-xs font-medium text-[#1E3A5F] hover:underline">
          &larr; Back to Financial Events
        </Link>
        <ErrorState message={message} />
      </div>
    );
  }

  if (!ev) {
    notFound();
  }

  return (
    <div className="space-y-6">
      <div>
        <Link href="/events" className="text-xs font-medium text-[#1E3A5F] hover:underline">
          &larr; Back to Financial Events
        </Link>
      </div>

      <PageHeader
        eyebrow={`${humanizeToken(ev.event_category)} · Event #${ev.id}`}
        title={ev.headline}
        description={`Taxonomy v${ev.taxonomy_version} · Extraction v${ev.extraction_version}`}
        actions={
          <div className="flex flex-wrap gap-2">
            <ResolutionStatusBadge status={ev.resolution_status} />
            {ev.needs_review ? (
              <Badge tone="amber">Needs Review</Badge>
            ) : (
              <Badge tone="positive">Clear</Badge>
            )}
          </div>
        }
      />

      {/* Event Properties */}
      <section className="grid gap-6 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs lg:col-span-2">
          <h2 className="text-sm font-semibold text-[#0F2942]">
            Affected Entities ({ev.entities.length})
          </h2>
          {ev.entities.length === 0 ? (
            <p className="mt-3 text-xs text-slate-500">
              No affected companies or regulators were attached to this event.
            </p>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th className="px-3 py-2">Mention Text</th>
                    <th className="px-3 py-2">Canonical Entity</th>
                    <th className="px-3 py-2">Role</th>
                    <th className="px-3 py-2">Status &amp; Method</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {ev.entities.map((ent) => (
                    <tr key={ent.id}>
                      <td className="px-3 py-2.5 font-medium text-slate-900">
                        {ent.mention_text}
                      </td>
                      <td className="px-3 py-2.5 text-slate-700">
                        {ent.canonical_name ? (
                          <div>
                            <span className="font-medium text-[#0F2942]">
                              {ent.canonical_name}
                            </span>
                            {ent.ticker && (
                              <span className="ml-1.5 font-mono text-[11px] text-slate-500">
                                ({ent.ticker})
                              </span>
                            )}
                            {ent.sector && (
                              <div className="text-[11px] text-slate-500">{ent.sector}</div>
                            )}
                          </div>
                        ) : (
                          <span className="italic text-slate-400">Unresolved</span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-slate-600">
                        {humanizeToken(ent.relationship_role)}
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <ResolutionStatusBadge status={ent.resolution_status} />
                          <span className="font-mono text-[11px] text-slate-500">
                            {ent.match_method}
                          </span>
                        </div>
                        {ent.candidate_entity_keys.length > 0 && (
                          <p className="mt-1 text-[11px] text-amber-800">
                            Candidates: {ent.candidate_entity_keys.join(", ")}
                          </p>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs">
          <h2 className="text-sm font-semibold text-[#0F2942]">Classification &amp; Audit</h2>
          <dl className="mt-3 space-y-2.5 text-xs">
            <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
              <dt className="text-slate-500">Event Date (IST)</dt>
              <dd className="text-right font-medium text-slate-900 tabular-nums">
                {formatIstDateTime(ev.event_date_utc)}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
              <dt className="text-slate-500">First Extracted (IST)</dt>
              <dd className="text-right font-medium text-slate-900 tabular-nums">
                {formatIstDateTime(ev.first_seen_at_utc)}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
              <dt className="text-slate-500">Extraction Confidence</dt>
              <dd className="font-semibold text-[#0F2942] tabular-nums">
                {formatConfidence(ev.extraction_confidence)}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
              <dt className="text-slate-500">Factual Certainty</dt>
              <dd className="text-right font-medium text-slate-900">
                {humanizeToken(ev.factual_certainty)}
              </dd>
            </div>
            <div className="border-b border-slate-100 pb-2">
              <dt className="text-slate-500">Event Fingerprint</dt>
              <dd className="mt-1 break-all font-mono text-[11px] text-slate-600">
                {ev.event_fingerprint}
              </dd>
            </div>
            {ev.review_reason && (
              <div>
                <dt className="text-amber-800 font-medium">Review Note</dt>
                <dd className="mt-1 text-amber-900">{ev.review_reason}</dd>
              </div>
            )}
          </dl>
        </div>
      </section>

      {/* Evidence Articles */}
      <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs">
        <h2 className="text-sm font-semibold text-[#0F2942]">
          Supporting Evidence Articles ({ev.evidences.length})
        </h2>
        <div className="mt-4 space-y-4">
          {ev.evidences.map((item) => (
            <article
              key={item.id}
              className="rounded-md border border-slate-200 bg-slate-50/60 p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="navy">{item.source_attribution}</Badge>
                  <span className="text-slate-500 tabular-nums">
                    {formatIstDateTime(item.published_at_utc)}
                  </span>
                </div>
                <Link
                  href={`/news/${item.news_item_id}`}
                  className="font-medium text-[#1E3A5F] hover:underline"
                >
                  View Article #{item.news_item_id} &rarr;
                </Link>
              </div>

              <h3 className="mt-2 text-sm font-semibold text-[#0F2942]">
                {item.evidence_title}
              </h3>
              {item.evidence_snippet && (
                <p className="mt-1.5 text-xs leading-relaxed text-slate-700">
                  {item.evidence_snippet}
                </p>
              )}

              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-slate-500">Matched terms:</span>
                  {item.matched_terms.length > 0 ? (
                    item.matched_terms.map((term) => (
                      <Badge key={term} tone="outline">
                        {term}
                      </Badge>
                    ))
                  ) : (
                    <span className="text-slate-400">None</span>
                  )}
                </div>
                {item.canonical_url && (
                  <a
                    href={item.canonical_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-[#1E3A5F] hover:underline"
                  >
                    Original Disclosure &nearr;
                  </a>
                )}
              </div>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
