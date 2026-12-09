from datetime import UTC, datetime

from pydantic import BaseModel, Field, model_validator


class NewsSearchQuery(BaseModel):
    """Parameters for recent financial news discovery."""

    query: str = Field(min_length=2)
    max_records: int = Field(default=10, ge=1, le=250)
    timespan: str | None = "7d"
    start_datetime_utc: datetime | None = None
    end_datetime_utc: datetime | None = None
    source_language: str | None = None

    @model_validator(mode="after")
    def _validate_time_window(self) -> "NewsSearchQuery":
        has_explicit_range = (
            self.start_datetime_utc is not None or self.end_datetime_utc is not None
        )
        if has_explicit_range and self.timespan is not None:
            raise ValueError("Provide either 'timespan' or explicit start/end datetimes, not both.")
        if self.start_datetime_utc is not None:
            if self.start_datetime_utc.tzinfo is None:
                self.start_datetime_utc = self.start_datetime_utc.replace(tzinfo=UTC)
            else:
                self.start_datetime_utc = self.start_datetime_utc.astimezone(UTC)
        if self.end_datetime_utc is not None:
            if self.end_datetime_utc.tzinfo is None:
                self.end_datetime_utc = self.end_datetime_utc.replace(tzinfo=UTC)
            else:
                self.end_datetime_utc = self.end_datetime_utc.astimezone(UTC)
        if (
            self.start_datetime_utc is not None
            and self.end_datetime_utc is not None
            and self.start_datetime_utc > self.end_datetime_utc
        ):
            raise ValueError(
                "start_datetime_utc must be earlier than or equal to end_datetime_utc."
            )
        return self


class GKGTone(BaseModel):
    """GDELT 2.0 GKG V1.5Tone emotional and polarity dimensions."""

    tone: float
    positive_score: float
    negative_score: float
    polarity: float
    activity_ref_density: float | None = None
    self_group_ref_density: float | None = None
    word_count: int | None = None


class NewsArticle(BaseModel):
    """Normalized news article record preserving source and retrieval timestamps."""

    title: str
    url: str
    url_mobile: str | None = None
    external_id: str | None = None
    canonical_url: str | None = None
    stable_id: str | None = None
    summary: str | None = None
    source_name: str | None = None
    feed_id: str | None = None
    domain: str | None = None
    language: str | None = None
    source_country: str | None = None
    social_image: str | None = None
    organizations: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    tone: GKGTone | None = None
    published_at_utc: datetime | None = None
    source_timestamp_raw: str | None = None


class NewsSearchResponse(BaseModel):
    """Normalized news search response."""

    provider: str = "gdelt_doc_v2"
    query: str
    articles: list[NewsArticle]
    total_returned: int
    is_empty: bool
    retrieved_at_utc: datetime


class GKGUpdateEntry(BaseModel):
    """Metadata for the latest GKG file entry from lastupdate.txt."""

    size_bytes: int
    md5_checksum: str
    url: str
    timestamp_utc: datetime | None = None


class GKGFeedResult(BaseModel):
    """Normalized response from GDELT 2.0 incremental GKG feed."""

    provider: str = "gdelt_gkg_v2"
    feed_url: str
    md5_expected: str
    md5_actual: str
    downloaded_bytes: int
    total_rows_parsed: int
    articles: list[NewsArticle]
    manifest_timestamp_utc: datetime | None = None
    manifest_refreshed: bool = False
    ingestion_delay_seconds: float | None = None
    retrieved_at_utc: datetime


class RSSFeedConfig(BaseModel):
    """Configuration for an official RSS news or disclosure feed."""

    feed_id: str
    source_name: str
    directory_url: str
    feed_url: str
    default_timezone: str = "Asia/Kolkata"


class RSSFeedResult(BaseModel):
    """Normalized response from one official RSS feed fetch."""

    provider: str = "official_rss"
    feed_id: str
    source_name: str
    feed_url: str
    articles: list[NewsArticle]
    total_returned: int
    is_empty: bool
    retrieved_at_utc: datetime
