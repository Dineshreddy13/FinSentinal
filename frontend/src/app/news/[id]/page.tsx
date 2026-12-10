import Link from "next/link";
import { notFound } from "next/navigation";

import {
  Badge,
  ProcessStatusBadge,
  ResolutionStatusBadge,
  SentimentLabelBadge,
} from "@/components/ui/Badge";
import { PageHeader } from "@/components/ui/PageHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { BackendApiError, getNewsDetail } from "@/lib/api";
import {
  formatConfidence,
  formatIstDateTime,
  formatProbability,
  humanizeToken,
} from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function NewsDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const newsId = Number(id);
  if (!Number.isInteger(newsId) || newsId < 1) {
    notFound();
  }

  let article;
  try {
    article = await getNewsDetail(newsId);
  } catch (err) {
    const message =
      err instanceof BackendApiError ? err.message : "Failed to load article details.";
    return (
      <div className="space-y-6">
        <Link href="/news" className="text-xs font-medium text-[#1E3A5F] hover:underline">
          &larr; Back to News Explorer
        </Link>
        <ErrorState message={message} />
      </div>
    );
  }

  if (!article) {
    notFound();
  }

  return (
    <div className="space-y-6">
      <div>
        <Link href="/news" className="text-xs font-medium text-[#1E3A5F] hover:underline">
          &larr; Back to News Explorer
        </Link>
      </div>

      <PageHeader
        eyebrow={`${article.source_name} · Article #${article.id}`}
        title={article.title}
        description={`Source attribution: ${article.source_attribution}`}
        actions={
          <a
            href={article.canonical_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-[#0F2942] hover:bg-slate-50"
          >
            Open Source Document &nearr;
          </a>
        }
      />

      {/* Metadata & Full Summary */}
      <section className="grid gap-6 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs lg:col-span-2">
          <h2 className="text-sm font-semibold text-[#0F2942]">Feed-Provided Summary</h2>
          {article.summary ? (
            <p className="mt-3 whitespace-pre-line text-sm leading-relaxed text-slate-700">
              {article.summary}
            </p>
          ) : (
            <p className="mt-3 text-sm italic text-slate-400">
              No summary text was provided by the upstream feed.
            </p>
          )}

          {article.entities.length > 0 && (
            <div className="mt-5 border-t border-slate-100 pt-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Feed Entity &amp; Theme Tags
              </h3>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {article.entities.map((ent) => (
                  <Badge key={`${ent.entity_type}-${ent.entity_value}`} tone="outline">
                    {ent.entity_type}: {ent.entity_value}
                  </Badge>
                ))}
              </div>
            </div>
          )}
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs">
          <h2 className="text-sm font-semibold text-[#0F2942]">Provenance &amp; Timestamps</h2>
          <dl className="mt-3 space-y-2.5 text-xs">
            <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
              <dt className="text-slate-500">Published (IST)</dt>
              <dd className="text-right font-medium text-slate-900 tabular-nums">
                {formatIstDateTime(article.published_at_utc)}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
              <dt className="text-slate-500">First Seen (IST)</dt>
              <dd className="text-right font-medium text-slate-900 tabular-nums">
                {formatIstDateTime(article.first_seen_at_utc)}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
              <dt className="text-slate-500">Last Fetched (IST)</dt>
              <dd className="text-right font-medium text-slate-900 tabular-nums">
                {formatIstDateTime(article.last_fetched_at_utc)}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
              <dt className="text-slate-500">Domain / Language</dt>
              <dd className="text-right font-medium text-slate-900">
                {article.domain || "—"} · {article.language || "en"}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-slate-500">Sentiment Cursor</dt>
              <dd>
                {article.sentiment_state ? (
                  <ProcessStatusBadge status={article.sentiment_state.status} />
                ) : (
                  <Badge tone="outline">Unprocessed</Badge>
                )}
              </dd>
            </div>
          </dl>
        </div>
      </section>

      {/* Linked Financial Events */}
      <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs">
        <h2 className="text-sm font-semibold text-[#0F2942]">
          Linked Financial Events ({article.related_events.length})
        </h2>
        {article.related_events.length === 0 ? (
          <p className="mt-2 text-xs text-slate-500">
            No deduplicated financial events currently link to this article.
          </p>
        ) : (
          <ul className="mt-3 divide-y divide-slate-100">
            {article.related_events.map((ev) => (
              <li
                key={ev.id}
                className="flex flex-col justify-between gap-2 py-3 sm:flex-row sm:items-center"
              >
                <div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge tone="navy">{humanizeToken(ev.event_category)}</Badge>
                    <ResolutionStatusBadge status={ev.resolution_status} />
                    {ev.needs_review && <Badge tone="amber">Needs Review</Badge>}
                  </div>
                  <Link
                    href={`/events/${ev.id}`}
                    className="mt-1 block text-sm font-medium text-[#0F2942] hover:underline"
                  >
                    {ev.headline}
                  </Link>
                </div>
                <span className="text-xs text-slate-500 tabular-nums">
                  Confidence: {formatConfidence(ev.extraction_confidence)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Segment Sentiment Outputs */}
      <section className="rounded-lg border border-slate-200 bg-white shadow-2xs">
        <div className="border-b border-slate-200 px-5 py-3.5">
          <h2 className="text-sm font-semibold text-[#0F2942]">
            Segment Sentiment Records ({article.sentiments.length})
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Appended across inference versions. Skipped segments preserve null probabilities and
            are never coerced to neutral.
          </p>
        </div>
        {article.sentiments.length === 0 ? (
          <p className="p-5 text-xs text-slate-500">
            No FinBERT segment records persisted for this article yet.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
                <tr>
                  <th className="px-4 py-2.5">Segment</th>
                  <th className="px-4 py-2.5">Status &amp; Skip Reason</th>
                  <th className="px-4 py-2.5">Prediction</th>
                  <th className="px-4 py-2.5">Probabilities (Pos / Neg / Neu)</th>
                  <th className="px-4 py-2.5">Confidence</th>
                  <th className="px-4 py-2.5">Version &amp; Processed (IST)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 tabular-nums">
                {article.sentiments.map((seg) => (
                  <tr key={seg.id}>
                    <td className="px-4 py-3 font-medium text-slate-900">
                      {seg.segment_type} #{seg.segment_index}
                    </td>
                    <td className="px-4 py-3">
                      <ProcessStatusBadge status={seg.status} />
                      {seg.skip_reason && (
                        <p className="mt-1 font-mono text-[11px] text-amber-800">
                          {seg.skip_reason}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <SentimentLabelBadge
                        status={seg.status}
                        predictedLabel={seg.predicted_label}
                      />
                    </td>
                    <td className="px-4 py-3 text-slate-700">
                      {seg.status === "scored" ? (
                        <span>
                          {formatProbability(seg.positive_prob)} /{" "}
                          {formatProbability(seg.negative_prob)} /{" "}
                          {formatProbability(seg.neutral_prob)}
                        </span>
                      ) : (
                        <span className="text-slate-400">— (Unscored)</span>
                      )}
                    </td>
                    <td className="px-4 py-3 font-medium text-slate-900">
                      {formatConfidence(seg.model_confidence)}
                    </td>
                    <td className="px-4 py-3 text-slate-500">
                      <div>
                        v{seg.inference_version} ({seg.device})
                      </div>
                      <div className="text-[11px]">{formatIstDateTime(seg.processed_at_utc)}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
