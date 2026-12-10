import Link from "next/link";

import {
  Badge,
  ProcessStatusBadge,
  ResolutionStatusBadge,
} from "@/components/ui/Badge";
import { DistributionBar } from "@/components/ui/DistributionBar";
import { MetricCard } from "@/components/ui/MetricCard";
import { PageHeader } from "@/components/ui/PageHeader";
import { EmptyState, ErrorState } from "@/components/ui/StatePanels";
import { BackendApiError, getDashboardSummary } from "@/lib/api";
import {
  formatConfidence,
  formatIstDate,
  formatIstDateTime,
  humanizeToken,
  truncateText,
} from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function OverviewPage() {
  let summary;
  try {
    summary = await getDashboardSummary();
  } catch (err) {
    const message =
      err instanceof BackendApiError ? err.message : "Failed to load dashboard summary.";
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow="Platform Overview"
          title="Research Data Overview"
          description="Live summary derived directly from PostgreSQL persisted news, financial events, and FinBERT sentiment records."
        />
        <ErrorState message={message} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Platform Overview"
        title="NIFTY 50 Research & Disclosure Overview"
        description="Live database metrics across ingested regulatory/news feeds, deterministic financial event extraction, and local ProsusAI/finbert sentiment scoring."
        actions={
          <span className="inline-flex items-center rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 tabular-nums">
            Updated {formatIstDateTime(summary.generated_at_utc)}
          </span>
        }
      />

      {/* Primary KPI Row */}
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <MetricCard
          label="Persisted News Items"
          value={summary.news_count}
          sublabel={`${summary.sources.length} registered source(s)`}
          badge={<Badge tone="navy">PostgreSQL</Badge>}
        />
        <MetricCard
          label="Financial Events"
          value={summary.events_count}
          sublabel={`${summary.events_needing_review_count} flagged for entity/category review`}
          badge={
            summary.events_needing_review_count > 0 ? (
              <Badge tone="amber">{summary.events_needing_review_count} Review</Badge>
            ) : (
              <Badge tone="positive">Clear</Badge>
            )
          }
        />
        <MetricCard
          label="Scored Sentiment Segments"
          value={summary.sentiment_scored_count}
          sublabel={`${summary.sentiment_skipped_count} skipped unscored · v${summary.active_inference_version}`}
          badge={<Badge tone="slate">{summary.sentiment_total_segments} Total</Badge>}
        />
        <MetricCard
          label="Latest Ingestion Run"
          value={
            summary.latest_ingestion
              ? humanizeToken(summary.latest_ingestion.status)
              : "No Runs Recorded"
          }
          sublabel={
            summary.latest_ingestion
              ? `${summary.latest_ingestion.provider_key} · ${formatIstDateTime(summary.latest_ingestion.started_at_utc)}`
              : "Run backend ingestion CLI to populate news sources."
          }
          badge={
            summary.latest_ingestion ? (
              <ProcessStatusBadge status={summary.latest_ingestion.status} />
            ) : undefined
          }
        />
      </section>

      {/* Sentiment Distribution & Ingestion Detail */}
      <section className="grid gap-6 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs lg:col-span-2">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-[#0F2942]">
                Sentiment Prediction Distribution
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                {summary.active_model_id} · rev{" "}
                <span className="font-mono">{summary.active_model_revision.slice(0, 12)}</span> ·
                pipeline v{summary.active_inference_version}
              </p>
            </div>
            <Link
              href="/sentiment"
              className="text-xs font-medium text-[#1E3A5F] hover:underline"
            >
              Inspect Sentiment Analytics &rarr;
            </Link>
          </div>

          <div className="mt-4">
            <DistributionBar
              positive={summary.sentiment_distribution.positive}
              negative={summary.sentiment_distribution.negative}
              neutral={summary.sentiment_distribution.neutral}
              skipped={summary.sentiment_skipped_count}
              showSkipped
            />
          </div>

          <div className="mt-4 rounded-md border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs leading-relaxed text-slate-600">
            <strong className="font-semibold text-[#0F2942]">Evaluation Boundary:</strong>{" "}
            {summary.evaluation_boundary.note} Measured accuracy:{" "}
            <span className="font-medium text-slate-900">
              {summary.evaluation_boundary.measured_accuracy === null
                ? "Unmeasured (0 annotated ground-truth samples)"
                : `${(summary.evaluation_boundary.measured_accuracy * 100).toFixed(1)}%`}
            </span>
            .
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs">
          <h2 className="text-sm font-semibold text-[#0F2942]">Ingestion Telemetry</h2>
          {summary.latest_ingestion ? (
            <dl className="mt-4 space-y-2.5 text-xs">
              <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
                <dt className="text-slate-500">Provider / Source</dt>
                <dd className="text-right font-medium text-slate-900">
                  {summary.latest_ingestion.source_name || summary.latest_ingestion.provider_key}
                </dd>
              </div>
              <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
                <dt className="text-slate-500">Started (IST)</dt>
                <dd className="font-medium text-slate-900 tabular-nums">
                  {formatIstDateTime(summary.latest_ingestion.started_at_utc)}
                </dd>
              </div>
              <div className="flex justify-between gap-2 border-b border-slate-100 pb-2">
                <dt className="text-slate-500">Fetched / Inserted</dt>
                <dd className="font-medium text-slate-900 tabular-nums">
                  {summary.latest_ingestion.items_fetched} fetched ·{" "}
                  {summary.latest_ingestion.items_inserted} inserted
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">Skipped / Duplicates</dt>
                <dd className="font-medium text-slate-900 tabular-nums">
                  {summary.latest_ingestion.items_skipped} skipped ·{" "}
                  {summary.latest_ingestion.items_updated} updated
                </dd>
              </div>
            </dl>
          ) : (
            <p className="mt-3 text-xs leading-relaxed text-slate-500">
              No ingestion runs have been logged in PostgreSQL yet.
            </p>
          )}
        </div>
      </section>

      {/* Recent News & Recent Financial Events */}
      <section className="grid gap-6 lg:grid-cols-2">
        {/* Recent News */}
        <div className="rounded-lg border border-slate-200 bg-white shadow-2xs">
          <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
            <h2 className="text-sm font-semibold text-[#0F2942]">Recent Persisted News</h2>
            <Link href="/news" className="text-xs font-medium text-[#1E3A5F] hover:underline">
              View all &rarr;
            </Link>
          </div>
          {summary.recent_news.length === 0 ? (
            <div className="p-5">
              <EmptyState
                title="No news articles ingested"
                description="Run the manual news ingestion CLI to populate NSE, RBI, and GDELT records."
              />
            </div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {summary.recent_news.map((item) => (
                <li key={item.id} className="px-5 py-3.5 hover:bg-slate-50/70">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Badge tone="navy">{item.source_name}</Badge>
                    <span className="text-[11px] text-slate-500 tabular-nums">
                      {formatIstDateTime(item.published_at_utc ?? item.first_seen_at_utc)}
                    </span>
                  </div>
                  <Link
                    href={`/news/${item.id}`}
                    className="mt-1.5 block text-sm font-medium text-[#0F2942] hover:underline"
                  >
                    {item.title}
                  </Link>
                  {item.summary && (
                    <p className="mt-1 text-xs leading-relaxed text-slate-600">
                      {truncateText(item.summary, 140)}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* Recent Financial Events */}
        <div className="rounded-lg border border-slate-200 bg-white shadow-2xs">
          <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
            <h2 className="text-sm font-semibold text-[#0F2942]">Recent Financial Events</h2>
            <Link href="/events" className="text-xs font-medium text-[#1E3A5F] hover:underline">
              View all &rarr;
            </Link>
          </div>
          {summary.recent_events.length === 0 ? (
            <div className="p-5">
              <EmptyState
                title="No financial events extracted"
                description="Run the deterministic event processing CLI to extract categorized events."
              />
            </div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {summary.recent_events.map((ev) => (
                <li key={ev.id} className="px-5 py-3.5 hover:bg-slate-50/70">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge tone="navy">{humanizeToken(ev.event_category)}</Badge>
                      <ResolutionStatusBadge status={ev.resolution_status} />
                      {ev.needs_review && <Badge tone="amber">Needs Review</Badge>}
                    </div>
                    <span className="text-[11px] text-slate-500 tabular-nums">
                      {formatIstDate(ev.event_date_utc ?? ev.first_seen_at_utc)}
                    </span>
                  </div>
                  <Link
                    href={`/events/${ev.id}`}
                    className="mt-1.5 block text-sm font-medium text-[#0F2942] hover:underline"
                  >
                    {ev.headline}
                  </Link>
                  <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500 tabular-nums">
                    <span>Extraction conf: {formatConfidence(ev.extraction_confidence)}</span>
                    <span>Evidence: {ev.evidence_count} article(s)</span>
                    <span>
                      Entities: {ev.entities.length > 0 ? ev.entities.length : "Unmapped"}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  );
}
