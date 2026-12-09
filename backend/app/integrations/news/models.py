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


class NewsArticle(BaseModel):
    """Normalized news article record preserving source and retrieval timestamps."""

    title: str
    url: str
    url_mobile: str | None = None
    domain: str | None = None
    language: str | None = None
    source_country: str | None = None
    social_image: str | None = None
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
