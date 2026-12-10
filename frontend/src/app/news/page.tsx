import Link from "next/link";

import { Badge, ProcessStatusBadge } from "@/components/ui/Badge";
import { FilterBar } from "@/components/ui/FilterControls";
import { PageHeader } from "@/components/ui/PageHeader";
import { PaginationControls } from "@/components/ui/PaginationControls";
import { EmptyState, ErrorState } from "@/components/ui/StatePanels";
import { BackendApiError, getNewsList } from "@/lib/api";
import { formatIstDateTime, truncateText } from "@/lib/format";

export const dynamic = "force-dynamic";

function parsePositiveInt(raw: string | undefined, fallback: number): number {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 ? n : fallback;
}

export default async function NewsExplorerPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  const page = parsePositiveInt(typeof sp.page === "string" ? sp.page : undefined, 1);
  const source = typeof sp.source === "string" ? sp.source : "";
  const q = typeof sp.q === "string" ? sp.q : "";

  let data;
  try {
    data = await getNewsList({
      page,
      pageSize: 15,
      source: source || undefined,
      q: q || undefined,
    });
  } catch (err) {
    const message =
      err instanceof BackendApiError ? err.message : "Failed to load news listing.";
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow="News Explorer"
          title="Ingested Financial & Regulatory Disclosures"
          description="Browse persisted NSE, RBI, and GDELT articles with source attribution, entities, and FinBERT processing status."
        />
        <ErrorState message={message} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="News Explorer"
        title="Ingested Financial & Regulatory Disclosures"
        description="Persisted news items ordered chronologically with source attribution, normalized entities, and sentiment processing status."
        actions={
          <Badge tone="navy" className="tabular-nums">
            {data.total} Articles
          </Badge>
        }
      />

      <FilterBar
        basePath="/news"
        selects={[
          {
            name: "source",
            label: "Feed Source",
            value: source,
            allLabel: "All Sources",
            options: data.available_sources.map((src) => ({
              value: src.source_key,
              label: src.source_name,
            })),
          },
        ]}
        searchQuery={q}
        searchPlaceholder="Search headlines or summaries…"
      />

      {data.items.length === 0 ? (
        <EmptyState
          title="No matching articles found"
          description="No persisted news records match the selected source or keyword filter."
          resetHref={source || q ? "/news" : undefined}
        />
      ) : (
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-2xs">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
              <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-600">
                <tr>
                  <th className="px-4 py-3">Article &amp; Summary</th>
                  <th className="px-4 py-3">Source</th>
                  <th className="px-4 py-3">Published (IST)</th>
                  <th className="px-4 py-3">Entities</th>
                  <th className="px-4 py-3">Sentiment State</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.items.map((item) => (
                  <tr key={item.id} className="align-top hover:bg-slate-50/70">
                    <td className="max-w-xl px-4 py-3.5">
                      <Link
                        href={`/news/${item.id}`}
                        className="font-medium text-[#0F2942] hover:underline"
                      >
                        {item.title}
                      </Link>
                      {item.summary ? (
                        <p className="mt-1 text-xs leading-relaxed text-slate-600">
                          {truncateText(item.summary, 180)}
                        </p>
                      ) : (
                        <p className="mt-1 text-xs italic text-slate-400">No feed summary provided.</p>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5 text-xs">
                      <Badge tone="navy">{item.source_name}</Badge>
                      <p className="mt-1 text-[11px] text-slate-500">{item.source_attribution}</p>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5 text-xs text-slate-700 tabular-nums">
                      <div>{formatIstDateTime(item.published_at_utc)}</div>
                      <div className="mt-0.5 text-[11px] text-slate-400">
                        Ingested {formatIstDateTime(item.first_seen_at_utc)}
                      </div>
                    </td>
                    <td className="max-w-xs px-4 py-3.5 text-xs">
                      {item.entities.length === 0 ? (
                        <span className="text-slate-400">None attached</span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {item.entities.slice(0, 4).map((ent) => (
                            <Badge key={`${ent.entity_type}-${ent.entity_value}`} tone="outline">
                              {ent.entity_value}
                            </Badge>
                          ))}
                          {item.entities.length > 4 && (
                            <Badge tone="slate">+{item.entities.length - 4}</Badge>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5 text-xs">
                      {item.sentiment_state ? (
                        <div className="space-y-1">
                          <ProcessStatusBadge status={item.sentiment_state.status} />
                          <p className="text-[11px] text-slate-500 tabular-nums">
                            {item.sentiment_state.segments_scored} scored ·{" "}
                            {item.sentiment_state.segments_skipped} skipped
                          </p>
                        </div>
                      ) : (
                        <Badge tone="outline">Unprocessed</Badge>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="px-4 pb-4">
            <PaginationControls
              basePath="/news"
              page={data.page}
              totalPages={data.total_pages}
              totalItems={data.total}
              pageSize={data.page_size}
              params={{
                source: source || undefined,
                q: q || undefined,
              }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
