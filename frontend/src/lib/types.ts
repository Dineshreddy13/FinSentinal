export interface HealthResponse {
  status: string;
  app: string;
  environment: string;
  database: string;
  pgvector_enabled: boolean;
  timestamp_utc: string;
  detail?: string | null;
}

export interface SourceOption {
  source_key: string;
  source_name: string;
  source_type: string;
}

export interface NewsEntityTag {
  entity_type: string;
  entity_value: string;
}

export interface SentimentStateSummary {
  status: string;
  inference_version: string;
  model_id: string;
  model_revision: string;
  segments_scored: number;
  segments_skipped: number;
  processed_at_utc: string;
}

export interface NewsArticleListItem {
  id: number;
  source_key: string;
  source_name: string;
  title: string;
  summary: string | null;
  url: string;
  canonical_url: string;
  source_attribution: string;
  domain: string | null;
  language: string | null;
  published_at_utc: string | null;
  first_seen_at_utc: string;
  last_fetched_at_utc: string;
  entities: NewsEntityTag[];
  sentiment_state: SentimentStateSummary | null;
}

export interface RelatedEventBrief {
  id: number;
  event_category: string;
  headline: string;
  event_date_utc: string | null;
  extraction_confidence: number;
  resolution_status: string;
  needs_review: boolean;
}

export interface SentimentPredictionItem {
  id: number;
  news_item_id: number;
  news_title: string;
  source_key: string;
  source_name: string;
  published_at_utc: string | null;
  segment_type: string;
  segment_index: int_like;
  input_hash: string;
  status: string;
  skip_reason: string | null;
  predicted_label: string | null;
  model_confidence: number | null;
  positive_prob: number | null;
  negative_prob: number | null;
  neutral_prob: number | null;
  model_id: string;
  model_revision: string;
  inference_version: string;
  device: string;
  processed_at_utc: string;
}

type int_like = number;

export interface NewsArticleDetailResponse extends NewsArticleListItem {
  ingestion_delay_seconds: number | null;
  related_events: RelatedEventBrief[];
  sentiments: SentimentPredictionItem[];
}

export interface PaginatedNewsResponse {
  items: NewsArticleListItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  available_sources: SourceOption[];
}

export interface EventEntityDetail {
  id: number;
  entity_id: number | null;
  canonical_key: string | null;
  canonical_name: string | null;
  ticker: string | null;
  sector: string | null;
  mention_text: string;
  resolution_status: string;
  relationship_role: string;
  match_method: string;
  candidate_entity_keys: string[];
}

export interface EventEvidenceItem {
  id: number;
  news_item_id: number;
  evidence_title: string;
  evidence_snippet: string | null;
  matched_terms: string[];
  source_attribution: string;
  canonical_url: string | null;
  published_at_utc: string | null;
  extraction_confidence: number;
  factual_certainty: string;
  extracted_at_utc: string;
}

export interface FinancialEventListItem {
  id: number;
  event_category: string;
  headline: string;
  event_date_utc: string | null;
  first_seen_at_utc: string;
  last_updated_at_utc: string;
  extraction_confidence: number;
  factual_certainty: string;
  resolution_status: string;
  needs_review: boolean;
  review_reason: string | null;
  evidence_count: number;
  taxonomy_version: string;
  extraction_version: string;
  entities: EventEntityDetail[];
  evidences: EventEvidenceItem[];
}

export interface FinancialEventDetailResponse extends FinancialEventListItem {
  event_fingerprint: string;
}

export interface PaginatedEventsResponse {
  items: FinancialEventListItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  available_categories: string[];
  available_resolution_statuses: string[];
}

export interface SentimentDistribution {
  positive: number;
  negative: number;
  neutral: number;
}

export interface SegmentTypeSummary {
  segment_type: string;
  total_segments: number;
  scored_segments: number;
  skipped_segments: number;
  positive: number;
  negative: number;
  neutral: number;
  avg_confidence: number | null;
}

export interface EvaluationBoundaryInfo {
  measured_accuracy: number | null;
  annotated_samples: number;
  note: string;
}

export interface SentimentSummaryResponse {
  model_id: string;
  model_revision: string;
  inference_version: string;
  available_inference_versions: string[];
  available_statuses: string[];
  total_segments: number;
  scored_segments: number;
  skipped_segments: number;
  label_distribution: SentimentDistribution;
  by_segment_type: SegmentTypeSummary[];
  skip_reasons: Record<string, number>;
  processing_state_counts: Record<string, number>;
  evaluation_boundary: EvaluationBoundaryInfo;
}

export interface PaginatedSentimentResponse {
  items: SentimentPredictionItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  available_inference_versions: string[];
  available_statuses: string[];
}

export interface IngestionStatusSummary {
  id: number;
  provider_key: string;
  source_key: string | null;
  source_name: string | null;
  status: string;
  started_at_utc: string;
  finished_at_utc: string | null;
  source_timestamp_utc: string | null;
  ingestion_delay_seconds: number | null;
  items_fetched: number;
  items_inserted: number;
  items_updated: number;
  items_skipped: number;
  error_type: string | null;
}

export interface DashboardSummaryResponse {
  generated_at_utc: string;
  news_count: number;
  events_count: number;
  events_needing_review_count: number;
  sentiment_total_segments: number;
  sentiment_scored_count: number;
  sentiment_skipped_count: number;
  active_inference_version: string;
  active_model_id: string;
  active_model_revision: string;
  sentiment_distribution: SentimentDistribution;
  skip_reasons: Record<string, number>;
  evaluation_boundary: EvaluationBoundaryInfo;
  latest_ingestion: IngestionStatusSummary | null;
  recent_news: NewsArticleListItem[];
  recent_events: FinancialEventListItem[];
  sources: SourceOption[];
}
