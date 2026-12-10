import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import BaseModel, Field

_HORIZONTAL_WS_RE = re.compile(r"[^\S\n]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_LINE_BOUNDARY_WS_RE = re.compile(r" *\n *")


def normalize_rag_text(raw: str | None) -> str:
    """Normalize Unicode text cleanly while preserving paragraph boundaries."""
    if not raw:
        return ""
    text = unicodedata.normalize("NFC", raw)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _HORIZONTAL_WS_RE.sub(" ", text)
    text = _LINE_BOUNDARY_WS_RE.sub("\n", text)
    text = _MULTI_NEWLINE_RE.sub("\n\n", text)
    return text.strip()


def compute_rag_hash(text: str) -> str:
    """Compute a deterministic SHA-256 digest of normalized UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ensure_utc_datetime(value: datetime | None) -> datetime | None:
    """Ensure datetimes are timezone-aware UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class RagChunkSpec:
    """Deterministic text chunk with character offsets and SHA-256 content hash."""

    chunk_index: int
    chunk_text: str
    chunk_hash: str
    token_count_approx: int
    char_start: int
    char_end: int


def chunk_text_with_overlap(
    text: str,
    *,
    max_chars: int = 900,
    overlap_chars: int = 150,
) -> list[RagChunkSpec]:
    """Split normalized text into deterministic boundary-aware overlapping chunks."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive.")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must satisfy 0 <= overlap_chars < max_chars.")

    normalized = normalize_rag_text(text)
    if not normalized:
        return []

    n = len(normalized)
    if n <= max_chars:
        return [
            RagChunkSpec(
                chunk_index=0,
                chunk_text=normalized,
                chunk_hash=compute_rag_hash(normalized),
                token_count_approx=len(normalized.split()),
                char_start=0,
                char_end=n,
            )
        ]

    chunks: list[RagChunkSpec] = []
    start = 0
    min_break = max(1, max_chars // 2)

    while start < n:
        raw_end = min(n, start + max_chars)
        end = raw_end

        if raw_end < n:
            window = normalized[start:raw_end]
            split_pos = -1
            for sep in ("\n\n", ". ", "? ", "! ", "; ", "\n", " "):
                candidate = window.rfind(sep, min_break)
                if candidate != -1:
                    split_pos = start + candidate + len(sep.rstrip())
                    if sep in {". ", "? ", "! ", "; "}:
                        split_pos = start + candidate + 1
                    break
            if split_pos > start:
                end = split_pos

        raw_slice = normalized[start:end]
        left_trim = len(raw_slice) - len(raw_slice.lstrip())
        right_trim = len(raw_slice) - len(raw_slice.rstrip())
        adj_start = start + left_trim
        adj_end = end - right_trim
        chunk_text = normalized[adj_start:adj_end]

        if chunk_text:
            chunks.append(
                RagChunkSpec(
                    chunk_index=len(chunks),
                    chunk_text=chunk_text,
                    chunk_hash=compute_rag_hash(chunk_text),
                    token_count_approx=len(chunk_text.split()),
                    char_start=adj_start,
                    char_end=adj_end,
                )
            )

        if end >= n:
            break

        next_start = max(start + 1, end - overlap_chars)
        if next_start < end and next_start > 0 and not normalized[next_start - 1].isspace():
            space_forward = normalized.find(" ", next_start, end)
            if space_forward != -1 and space_forward + 1 < end:
                next_start = space_forward + 1
        start = next_start

    return chunks


class RagEntityMetadata(BaseModel):
    """Normalized entity attribution attached to an indexed research document."""

    entity_id: int | None = None
    canonical_key: str
    display_name: str
    ticker: str | None = None
    resolution_status: str = "resolved"


class AuthorizedResearchDocumentInput(BaseModel):
    """Caller-supplied authorized research document for local indexing (no scraping)."""

    external_id: str = Field(min_length=1, max_length=160)
    source_key: str = Field(min_length=1, max_length=64)
    source_name: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=1)
    canonical_url: str | None = None
    published_at_utc: datetime | None = None
    event_category: str | None = Field(default=None, max_length=64)
    entities: list[RagEntityMetadata] = Field(default_factory=list)


class PreparedRagDocument(BaseModel):
    """Normalized document candidate ready for chunking, embedding, and upsert."""

    document_key: str
    source_kind: str
    news_item_id: int | None = None
    financial_event_id: int | None = None
    source_key: str
    source_name: str
    title: str
    canonical_url: str | None = None
    published_at_utc: datetime | None = None
    event_category: str | None = None
    normalized_text: str
    content_hash: str
    entities: list[RagEntityMetadata] = Field(default_factory=list)
    skip_reason: str | None = None
