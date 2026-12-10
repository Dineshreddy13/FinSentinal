import type {
  CanonicalEntityOption,
  DashboardSummaryResponse,
  FinancialEventDetailResponse,
  HealthResponse,
  HoldingInputDTO,
  NewsArticleDetailResponse,
  PaginatedEventsResponse,
  PaginatedNewsResponse,
  PaginatedPortfolioEventExposureResponse,
  PaginatedSentimentResponse,
  PortfolioDetailResponse,
  PortfolioExposureSummaryResponse,
  PortfolioListResponse,
  SentimentSummaryResponse,
} from "@/lib/types";

export class BackendApiError extends Error {
  readonly statusCode: number | null;
  readonly isUnavailable: boolean;

  constructor(message: string, statusCode: number | null = null) {
    super(message);
    this.name = "BackendApiError";
    this.statusCode = statusCode;
    this.isUnavailable = statusCode === null || statusCode >= 500;
  }
}

function getBackendBaseUrl(): string {
  if (typeof window !== "undefined") {
    throw new Error("frontend/src/lib/api.ts must only be called on the server.");
  }
  const configured = process.env.BACKEND_API_URL?.trim();
  return (configured || "http://localhost:8000").replace(/\/+$/, "");
}

async function fetchBackendJson<T>(
  path: string,
  params?: Record<string, string | number | boolean | undefined | null>
): Promise<T> {
  const baseUrl = getBackendBaseUrl();
  const url = new URL(`${baseUrl}${path}`);
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null && value !== "") {
        url.searchParams.set(key, String(value));
      }
    }
  }

  let response: Response;
  try {
    response = await fetch(url.toString(), {
      method: "GET",
      cache: "no-store",
      headers: { Accept: "application/json" },
    });
  } catch (err) {
    const detail = err instanceof Error ? err.message : "Network error";
    throw new BackendApiError(`Backend service unreachable (${detail})`, null);
  }

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const errBody = (await response.json()) as { detail?: string };
      if (errBody?.detail) detail = errBody.detail;
    } catch {
      // Ignore non-JSON error body
    }
    throw new BackendApiError(detail, response.status);
  }

  return (await response.json()) as T;
}

export async function fetchBackendHealth(): Promise<
  { ok: boolean; data: HealthResponse } | { ok: false; message: string }
> {
  const baseUrl = getBackendBaseUrl();
  try {
    const response = await fetch(`${baseUrl}/health`, {
      method: "GET",
      cache: "no-store",
      headers: { Accept: "application/json" },
    });
    const payload = (await response.json()) as HealthResponse;
    return {
      ok: response.ok && payload.status === "ok",
      data: payload,
    };
  } catch (err) {
    return {
      ok: false,
      message: err instanceof Error ? err.message : "Backend unreachable",
    };
  }
}

export async function getDashboardSummary(
  inferenceVersion?: string
): Promise<DashboardSummaryResponse> {
  return fetchBackendJson<DashboardSummaryResponse>("/api/v1/dashboard/summary", {
    inference_version: inferenceVersion,
  });
}

export async function getNewsList(filters: {
  page?: number;
  pageSize?: number;
  source?: string;
  q?: string;
}): Promise<PaginatedNewsResponse> {
  return fetchBackendJson<PaginatedNewsResponse>("/api/v1/news", {
    page: filters.page ?? 1,
    page_size: filters.pageSize ?? 20,
    source: filters.source,
    q: filters.q,
  });
}

export async function getNewsDetail(newsId: number): Promise<NewsArticleDetailResponse | null> {
  try {
    return await fetchBackendJson<NewsArticleDetailResponse>(`/api/v1/news/${newsId}`);
  } catch (err) {
    if (err instanceof BackendApiError && err.statusCode === 404) {
      return null;
    }
    throw err;
  }
}

export async function getEventsList(filters: {
  page?: number;
  pageSize?: number;
  category?: string;
  needsReview?: string;
  resolutionStatus?: string;
}): Promise<PaginatedEventsResponse> {
  return fetchBackendJson<PaginatedEventsResponse>("/api/v1/events", {
    page: filters.page ?? 1,
    page_size: filters.pageSize ?? 20,
    category: filters.category,
    needs_review:
      filters.needsReview === "true" || filters.needsReview === "false"
        ? filters.needsReview
        : undefined,
    resolution_status: filters.resolutionStatus,
  });
}

export async function getEventDetail(
  eventId: number
): Promise<FinancialEventDetailResponse | null> {
  try {
    return await fetchBackendJson<FinancialEventDetailResponse>(`/api/v1/events/${eventId}`);
  } catch (err) {
    if (err instanceof BackendApiError && err.statusCode === 404) {
      return null;
    }
    throw err;
  }
}

export async function getSentimentSummary(
  inferenceVersion?: string
): Promise<SentimentSummaryResponse> {
  return fetchBackendJson<SentimentSummaryResponse>("/api/v1/sentiment/summary", {
    inference_version: inferenceVersion,
  });
}

export async function getSentimentList(filters: {
  page?: number;
  pageSize?: number;
  predictedLabel?: string;
  segmentType?: string;
  status?: string;
  inferenceVersion?: string;
}): Promise<PaginatedSentimentResponse> {
  return fetchBackendJson<PaginatedSentimentResponse>("/api/v1/sentiment", {
    page: filters.page ?? 1,
    page_size: filters.pageSize ?? 20,
    predicted_label: filters.predictedLabel,
    segment_type: filters.segmentType,
    status: filters.status,
    inference_version: filters.inferenceVersion,
  });
}

async function mutateBackendJson<T>(
  path: string,
  method: "POST" | "PUT" | "PATCH" | "DELETE",
  body?: unknown
): Promise<T> {
  const baseUrl = getBackendBaseUrl();
  let response: Response;
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method,
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (err) {
    const detail = err instanceof Error ? err.message : "Network error";
    throw new BackendApiError(`Backend service unreachable (${detail})`, null);
  }

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const errBody = (await response.json()) as { detail?: string | Array<{ msg?: string }> };
      if (typeof errBody?.detail === "string") {
        detail = errBody.detail;
      } else if (Array.isArray(errBody?.detail) && errBody.detail.length > 0) {
        detail = errBody.detail.map((d) => d.msg || "Validation error").join("; ");
      }
    } catch {
      // Ignore non-JSON error payload
    }
    throw new BackendApiError(detail, response.status);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export async function getHoldableEntities(): Promise<CanonicalEntityOption[]> {
  return fetchBackendJson<CanonicalEntityOption[]>("/api/v1/portfolios/entities");
}

export async function getPortfoliosList(
  page = 1,
  pageSize = 20
): Promise<PortfolioListResponse> {
  return fetchBackendJson<PortfolioListResponse>("/api/v1/portfolios", {
    page,
    page_size: pageSize,
  });
}

export async function getPortfolioDetail(
  portfolioId: number
): Promise<PortfolioDetailResponse | null> {
  try {
    return await fetchBackendJson<PortfolioDetailResponse>(`/api/v1/portfolios/${portfolioId}`);
  } catch (err) {
    if (err instanceof BackendApiError && err.statusCode === 404) return null;
    throw err;
  }
}

export async function getPortfolioExposure(
  portfolioId: number
): Promise<PortfolioExposureSummaryResponse | null> {
  try {
    return await fetchBackendJson<PortfolioExposureSummaryResponse>(
      `/api/v1/portfolios/${portfolioId}/exposure`
    );
  } catch (err) {
    if (err instanceof BackendApiError && err.statusCode === 404) return null;
    throw err;
  }
}

export async function getPortfolioExposureEvents(
  portfolioId: number,
  filters: {
    page?: number;
    pageSize?: number;
    exposureType?: string;
    category?: string;
  }
): Promise<PaginatedPortfolioEventExposureResponse | null> {
  try {
    return await fetchBackendJson<PaginatedPortfolioEventExposureResponse>(
      `/api/v1/portfolios/${portfolioId}/exposure/events`,
      {
        page: filters.page ?? 1,
        page_size: filters.pageSize ?? 15,
        exposure_type: filters.exposureType,
        category: filters.category,
      }
    );
  } catch (err) {
    if (err instanceof BackendApiError && err.statusCode === 404) return null;
    throw err;
  }
}

export async function createPortfolioApi(payload: {
  name: string;
  description?: string | null;
  holdings: HoldingInputDTO[];
}): Promise<PortfolioDetailResponse> {
  return mutateBackendJson<PortfolioDetailResponse>("/api/v1/portfolios", "POST", payload);
}

export async function updatePortfolioApi(
  portfolioId: number,
  payload: {
    name?: string;
    description?: string | null;
    holdings?: HoldingInputDTO[];
  }
): Promise<PortfolioDetailResponse> {
  return mutateBackendJson<PortfolioDetailResponse>(
    `/api/v1/portfolios/${portfolioId}`,
    "PATCH",
    payload
  );
}

export async function deletePortfolioApi(portfolioId: number): Promise<void> {
  return mutateBackendJson<void>(`/api/v1/portfolios/${portfolioId}`, "DELETE");
}
