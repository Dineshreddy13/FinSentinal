import Link from "next/link";

import {
  Badge,
  ProcessStatusBadge,
  SentimentLabelBadge,
} from "@/components/ui/Badge";
import { DistributionBar } from "@/components/ui/DistributionBar";
import { FilterBar } from "@/components/ui/FilterControls";
import { MetricCard } from "@/components/ui/MetricCard";
import { PageHeader } from "@/components/ui/PageHeader";
import { PaginationControls } from "@/components/ui/PaginationControls";
import { EmptyState, ErrorState } from "@/components/ui/StatePanels";
import { BackendApiError, getSentimentList, getSentimentSummary } from "@/lib/api";
import {
  formatConfidence,
  formatIstDateTime,
  formatProbability,
  humanizeToken,
} from "@/lib/format";

export const dynamic = "force-dynamic";

function parsePositiveInt(raw: string | undefined, fallback: number): number {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 ? n : fallback;
}

export default async function SentimentAnalyticsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  const page = parsePositiveInt(typeof sp.page === "string" ? sp.page : undefined, 1);
  const predictedLabel =
    typeof sp.predicted_label === "string" ? sp.predicted_label : "";
  const segmentType = typeof sp.segment_type === "string" ? sp.segment_type : "";
  const status = typeof sp.status === "string" ? sp.status : "";
  const inferenceVersion =
    typeof sp.inference_version === "string" ? sp.inference_version : "";

  let summary;
  let records;
  try {
    [summary, records] = await Promise.all([
      getSentimentSummary(inferenceVersion || undefined),
      getSentimentList({
        page,
        pageSize: 20,
        predictedLabel: predictedLabel || undefined,
        segmentType: segmentType || undefined,
        status: status || undefined,
        inferenceVersion: inferenceVersion || undefined,
      }),
    ]);
  } catch (err) {
    const message =
      err instanceof BackendApiError ? err.message : "Failed to load sentiment analytics.";
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow="Sentiment Analytics"
          title="FinBERT Segment Sentiment & Quality Controls"
          description="Model predictions, headline vs. summary distributions, class probabilities, model revision tracking, and skipped segment diagnostics."
        />
        <ErrorState message={message} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Sentiment Analytics"
        title="FinBERT Segment Sentiment & Quality Controls"
        description="Local ProsusAI/finbert inference outputs separated cleanly from skipped non-informative segments and human-annotated evaluation metrics."
        actions={
          <Badge tone="navy" className="font-mono">
            {summary.model_id}@{summary.model_revision.slice(0, 12)} · v{summary.inference_version}
          </Badge>
        }
      />

      {/* Explicit Boundary Notice */}
      <div className="rounded-lg border border-[#0F2942]/20 bg-[#0F2942]/5 p-4 text-xs leading-relaxed text-[#0F172A]">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <strong className="font-semibold text-[#0F2942]">
            Model Predictions vs. Measured Evaluation Accuracy
          </strong>
          <Badge tone="amber">
            Measured Accuracy:{" "}
            {summary.evaluation_boundary.measured_accuracy === null
              ? `Unmeasured (${summary.evaluation_boundary.annotated_samples} human labels)`
              : `${(summary.evaluation_boundary.measured_accuracy * 100).toFixed(1)}%`}
          </Badge>
        </div>
        <p className="mt-1.5 text-slate-700">{summary.evaluation_boundary.note}</p>
      </div>

      {/* Summary KPI Cards */}
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <MetricCard
          label="Evaluated Segments"
          value={summary.total_segments}
          sublabel={`Pipeline scope: v${summary.inference_version}`}
        />
        <MetricCard
          label="Scored Segments"
          value={summary.scored_segments}
          sublabel={`Pos ${summary.label_distribution.positive} · Neg ${summary.label_distribution.negative} · Neu ${summary.label_distribution.neutral}`}
          badge={<Badge tone="positive">FinBERT Scored</Badge>}
        />
        <MetricCard
          label="Skipped (Unscored)"
          value={summary.skipped_segments}
          sublabel="Preserved as null — never coerced to neutral"
          badge={<Badge tone="amber">Excluded</Badge>}
        />
        <MetricCard
          label="Active Revision"
          value={summary.model_revision.slice(0, 12)}
          sublabel={`${summary.model_id} (CPU/CUDA local)`}
          badge={<Badge tone="navy">CC BY-NC-SA 4.0</Badge>}
        />
      </section>

      {/* Distribution + Headline vs Summary Breakdown + Skipped Reasons */}
      <section className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-5 rounded-lg border border-slate-200 bg-white p-5 shadow-2xs lg:col-span-2">
          <div>
            <h2 className="text-sm font-semibold text-[#0F2942]">
              Distribution &amp; Headline vs. Summary Breakdown
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Comparing title-level predictions against body-summary chunks without company-specific
              attribution.
            </p>
          </div>

          <DistributionBar
            positive={summary.label_distribution.positive}
            negative={summary.label_distribution.negative}
            neutral={summary.label_distribution.neutral}
            skipped={summary.skipped_segments}
            showSkipped
          />

          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
                <tr>
                  <th className="px-3 py-2">Segment Type</th>
                  <th className="px-3 py-2">Scored / Total</th>
                  <th className="px-3 py-2">Skipped</th>
                  <th className="px-3 py-2">Pos / Neg / Neu</th>
                  <th className="px-3 py-2">Avg Confidence</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 tabular-nums">
                {summary.by_segment_type.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-3 py-4 text-center text-slate-400">
                      No segment summaries persisted for this version.
                    </td>
                  </tr>
                ) : (
                  summary.by_segment_type.map((seg) => (
                    <tr key={seg.segment_type}>
                      <td className="px-3 py-2.5 font-medium text-[#0F2942]">
                        {seg.segment_type}
                      </td>
                      <td className="px-3 py-2.5 text-slate-700">
                        {seg.scored_segments} / {seg.total_segments}
                      </td>
                      <td className="px-3 py-2.5 text-amber-800">{seg.skipped_segments}</td>
                      <td className="px-3 py-2.5 text-slate-700">
                        {seg.positive} / {seg.negative} / {seg.neutral}
                      </td>
                      <td className="px-3 py-2.5 font-medium text-slate-900">
                        {formatConfidence(seg.avg_confidence)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Skipped Reasons & Processing Cursors */}
        <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-2xs">
          <h2 className="text-sm font-semibold text-[#0F2942]">
            Skipped Segment Reasons
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Non-informative, empty, or non-English segments excluded before scoring.
          </p>

          {Object.keys(summary.skip_reasons).length === 0 ? (
            <p className="mt-4 text-xs text-slate-500">
              No skipped segments recorded in this inference scope.
            </p>
          ) : (
            <dl className="mt-4 space-y-2.5 text-xs">
              {Object.entries(summary.skip_reasons).map(([reason, count]) => (
                <div
                  key={reason}
                  className="flex items-center justify-between gap-2 rounded-md border border-amber-200/80 bg-amber-50/70 px-3 py-2"
                >
                  <dt className="font-mono text-[11px] text-amber-900">{reason}</dt>
                  <dd className="font-semibold text-amber-950 tabular-nums">{count}</dd>
                </div>
              ))}
            </dl>
          )}

          {Object.keys(summary.processing_state_counts).length > 0 && (
            <div className="mt-5 border-t border-slate-100 pt-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Article Cursor States
              </h3>
              <div className="mt-2 flex flex-wrap gap-2">
                {Object.entries(summary.processing_state_counts).map(([st, cnt]) => (
                  <Badge key={st} tone="outline" className="tabular-nums">
                    {st}: {cnt}
                  </Badge>
                ))}
              </div>
            </div>
          )}
        </div>
      </section>

      {/* Filter Bar & Segment Table */}
      <FilterBar
        basePath="/sentiment"
        selects={[
          {
            name: "predicted_label",
            label: "Predicted Label",
            value: predictedLabel,
            allLabel: "All Labels (Incl. Skipped)",
            options: [
              { value: "positive", label: "Positive" },
              { value: "negative", label: "Negative" },
              { value: "neutral", label: "Neutral" },
            ],
          },
          {
            name: "segment_type",
            label: "Segment Type",
            value: segmentType,
            allLabel: "All Segment Types",
            options: [
              { value: "headline", label: "Headline" },
              { value: "summary_chunk", label: "Summary Chunk" },
            ],
          },
          {
            name: "status",
            label: "Segment Status",
            value: status,
            allLabel: "All Statuses",
            options: records.available_statuses.map((st) => ({
              value: st,
              label: humanizeToken(st),
            })),
          },
          {
            name: "inference_version",
            label: "Inference Version",
            value: inferenceVersion,
            allLabel: `Active Default (${summary.inference_version === "all" ? "Latest" : `v${summary.inference_version}`})`,
            options: [
              ...records.available_inference_versions.map((ver) => ({
                value: ver,
                label: `v${ver}`,
              })),
              { value: "all", label: "All Versions (Compare History)" },
            ],
          },
        ]}
      />

      {records.items.length === 0 ? (
        <EmptyState
          title="No matching sentiment segments found"
          description="No persisted FinBERT segment rows match the active label, segment type, status, or version filters."
          resetHref={
            predictedLabel || segmentType || status || inferenceVersion
              ? "/sentiment"
              : undefined
          }
        />
      ) : (
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-2xs">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-600">
                <tr>
                  <th className="px-4 py-3">Article &amp; Source</th>
                  <th className="px-4 py-3">Segment</th>
                  <th className="px-4 py-3">Status / Skip Reason</th>
                  <th className="px-4 py-3">Prediction</th>
                  <th className="px-4 py-3">Probabilities (Pos / Neg / Neu)</th>
                  <th className="px-4 py-3">Confidence</th>
                  <th className="px-4 py-3">Version &amp; Processed (IST)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {records.items.map((row) => (
                  <tr key={row.id} className="align-top hover:bg-slate-50/70">
                    <td className="max-w-sm px-4 py-3">
                      <Link
                        href={`/news/${row.news_item_id}`}
                        className="font-medium text-[#0F2942] hover:underline"
                      >
                        {row.news_title}
                      </Link>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        {row.source_name} · #{row.news_item_id}
                      </p>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 font-medium text-slate-700 tabular-nums">
                      {row.segment_type} #{row.segment_index}
                    </td>
                    <td className="px-4 py-3">
                      <ProcessStatusBadge status={row.status} />
                      {row.skip_reason && (
                        <p className="mt-1 font-mono text-[11px] text-amber-800">
                          {row.skip_reason}
                        </p>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3">
                      <SentimentLabelBadge
                        status={row.status}
                        predictedLabel={row.predicted_label}
                      />
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-slate-700 tabular-nums">
                      {row.status === "scored" ? (
                        <span>
                          {formatProbability(row.positive_prob)} /{" "}
                          {formatProbability(row.negative_prob)} /{" "}
                          {formatProbability(row.neutral_prob)}
                        </span>
                      ) : (
                        <span className="text-slate-400">— (Unscored)</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 font-medium text-slate-900 tabular-nums">
                      {formatConfidence(row.model_confidence)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-slate-500 tabular-nums">
                      <div className="font-mono text-[11px] text-slate-700">
                        v{row.inference_version} · {row.model_revision.slice(0, 8)}
                      </div>
                      <div className="text-[11px]">{formatIstDateTime(row.processed_at_utc)}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="px-4 pb-4">
            <PaginationControls
              basePath="/sentiment"
              page={records.page}
              totalPages={records.total_pages}
              totalItems={records.total}
              pageSize={records.page_size}
              params={{
                predicted_label: predictedLabel || undefined,
                segment_type: segmentType || undefined,
                status: status || undefined,
                inference_version: inferenceVersion || undefined,
              }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
