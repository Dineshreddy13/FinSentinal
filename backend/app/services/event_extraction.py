import hashlib
import re
from datetime import UTC, datetime

from pydantic import BaseModel, Field

from app.services.entity_resolution import (
    EntityMentionMatch,
    EntityResolutionStatus,
    EntityResolver,
)
from app.services.event_taxonomy import (
    EVENT_TAXONOMY_RULES,
    TAXONOMY_VERSION,
    EventCategory,
    EventTaxonomyRule,
)

EXTRACTION_VERSION = "1.0.0"

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?|])\s+")


class NewsItemForExtraction(BaseModel):
    """Input projection of a persisted news item for pure deterministic extraction."""

    news_item_id: int
    title: str
    summary: str | None = None
    source_attribution: str
    source_type: str
    published_at_utc: datetime | None = None
    first_seen_at_utc: datetime
    organizations: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)


class ExtractedEventEntity(BaseModel):
    """Entity relationship and resolution state linked to an extracted event."""

    entity_id: int | None = None
    canonical_key: str | None = None
    mention_text: str
    normalized_mention: str
    resolution_status: EntityResolutionStatus
    relationship_role: str
    candidate_entity_keys: list[str] = Field(default_factory=list)
    match_method: str


class ExtractedEvent(BaseModel):
    """Structured financial event extracted deterministically from a news item."""

    event_fingerprint: str
    taxonomy_version: str = TAXONOMY_VERSION
    extraction_version: str = EXTRACTION_VERSION
    event_category: EventCategory
    headline: str
    event_date_utc: datetime | None = None
    extraction_confidence: float
    factual_certainty: str
    resolution_status: EntityResolutionStatus
    needs_review: bool
    review_reason: str | None = None
    evidence_title: str
    evidence_snippet: str | None = None
    matched_terms: list[str] = Field(default_factory=list)
    entities: list[ExtractedEventEntity] = Field(default_factory=list)


def _determine_factual_certainty(source_type: str, source_attribution: str) -> str:
    upper_attr = source_attribution.upper()
    if source_type == "rss" and ("NSE" in upper_attr or "RESERVE BANK OF INDIA" in upper_attr):
        return "official_regulatory_disclosure"
    return "unverified_media_report"


def _select_evidence_snippet(
    title: str,
    summary: str | None,
    matched_phrases: list[str],
) -> str | None:
    if not summary or not summary.strip():
        return None
    sentences = _SENTENCE_SPLIT_RE.split(summary.strip())
    lowered_phrases = [p.lower() for p in matched_phrases]
    for sentence in sentences:
        s_lower = sentence.lower()
        if any(p in s_lower for p in lowered_phrases):
            return sentence.strip()[:600]
    return summary.strip()[:600]


def _match_phrase(text_lower: str, phrase: str) -> bool:
    p_lower = phrase.lower()
    if len(p_lower) <= 4 and p_lower.isalnum():
        return bool(re.search(rf"\b{re.escape(p_lower)}\b", text_lower))
    return p_lower in text_lower


def compute_event_fingerprint(
    *,
    extraction_version: str,
    event_category: EventCategory,
    event_date_utc: datetime | None,
    fallback_date_utc: datetime,
    entities: list[EntityMentionMatch],
    matched_terms: list[str],
) -> str:
    """Compute a deterministic fingerprint preventing duplicates without merging distinct events.

    Includes extraction_version, category, UTC date bucket, primary entity key(s), and
    sorted matched topic phrases so different events for the same company on the same day
    retain distinct fingerprints, while duplicate articles reporting the same event match.
    """
    effective_dt = (event_date_utc or fallback_date_utc).astimezone(UTC)
    date_bucket = effective_dt.date().isoformat()

    resolved_keys = sorted({m.canonical_key for m in entities if m.canonical_key is not None})
    if resolved_keys:
        entity_scope = ",".join(resolved_keys)
    else:
        unresolved_mentions = sorted(
            {m.normalized_mention for m in entities if m.normalized_mention}
        )
        entity_scope = ",".join(unresolved_mentions) if unresolved_mentions else "market_wide"

    topic_tokens = ",".join(sorted({t.lower().strip() for t in matched_terms if t.strip()}))
    raw_seed = (
        f"{extraction_version}|{event_category.value}|{date_bucket}|{entity_scope}|{topic_tokens}"
    )
    return hashlib.sha256(raw_seed.encode("utf-8")).hexdigest()[:48]


def _role_for_entity(match: EntityMentionMatch, rule: EventTaxonomyRule, text_lower: str) -> str:
    if match.canonical_key and match.canonical_key.startswith("REG:"):
        return "regulator"
    if rule.category == EventCategory.MERGERS_ACQUISITIONS:
        if "acquires" in text_lower or "acquired" in text_lower:
            return "acquirer"
        return "counterparty"
    if match.resolution_status == EntityResolutionStatus.RESOLVED:
        return "subject"
    return "mentioned"


def extract_events_from_news_item(
    item: NewsItemForExtraction,
    resolver: EntityResolver,
    *,
    rules: tuple[EventTaxonomyRule, ...] = EVENT_TAXONOMY_RULES,
) -> list[ExtractedEvent]:
    """Deterministically extract structured financial events from one persisted news item."""
    title_lower = item.title.lower()
    summary_lower = (item.summary or "").lower()
    combined_lower = f"{title_lower} {summary_lower}".strip()
    themes_upper = {t.upper() for t in item.themes}

    entity_matches = resolver.resolve_from_article(
        title=item.title,
        summary=item.summary,
        gkg_organizations=item.organizations,
        source_attribution=item.source_attribution,
    )

    factual_certainty = _determine_factual_certainty(item.source_type, item.source_attribution)
    extracted: list[ExtractedEvent] = []

    for rule in rules:
        matched_phrases: list[str] = []
        title_hits = 0
        summary_hits = 0

        for phrase in rule.phrases:
            in_title = _match_phrase(title_lower, phrase)
            in_summary = _match_phrase(summary_lower, phrase) if summary_lower else False
            if in_title or in_summary:
                matched_phrases.append(phrase)
                if in_title:
                    title_hits += 1
                if in_summary:
                    summary_hits += 1

        matched_themes = [t for t in rule.gkg_themes if t.upper() in themes_upper]
        if not matched_phrases and not matched_themes:
            continue

        # Deterministic extraction confidence (distinct from factual_certainty)
        confidence = 0.45
        confidence += min(0.25, 0.15 * title_hits)
        confidence += min(0.20, 0.10 * summary_hits)
        if matched_themes:
            confidence += 0.10
        confidence = round(min(0.99, confidence), 2)

        has_resolved = any(
            m.resolution_status == EntityResolutionStatus.RESOLVED for m in entity_matches
        )
        has_ambig = any(
            m.resolution_status == EntityResolutionStatus.AMBIGUOUS for m in entity_matches
        )
        has_unresolved = any(
            m.resolution_status == EntityResolutionStatus.UNRESOLVED for m in entity_matches
        )

        if has_ambig:
            agg_status = EntityResolutionStatus.AMBIGUOUS
        elif has_resolved:
            agg_status = EntityResolutionStatus.RESOLVED
        else:
            agg_status = EntityResolutionStatus.UNRESOLVED

        review_reasons: list[str] = []
        if has_ambig:
            review_reasons.append("ambiguous_entity_mention")
        if has_unresolved and not has_resolved:
            review_reasons.append("unresolved_entity_mention")
        if item.published_at_utc is None:
            review_reasons.append("missing_publication_timestamp")
        if not item.summary:
            review_reasons.append("missing_summary")
        if confidence < 0.60:
            review_reasons.append("low_extraction_confidence")

        needs_review = bool(review_reasons)
        matched_terms = matched_phrases + matched_themes
        snippet = _select_evidence_snippet(item.title, item.summary, matched_phrases)
        fingerprint = compute_event_fingerprint(
            extraction_version=EXTRACTION_VERSION,
            event_category=rule.category,
            event_date_utc=item.published_at_utc,
            fallback_date_utc=item.first_seen_at_utc,
            entities=entity_matches,
            matched_terms=matched_terms,
        )

        event_entities = [
            ExtractedEventEntity(
                entity_id=m.entity_id,
                canonical_key=m.canonical_key,
                mention_text=m.mention_text,
                normalized_mention=m.normalized_mention,
                resolution_status=m.resolution_status,
                relationship_role=_role_for_entity(m, rule, combined_lower),
                candidate_entity_keys=list(m.candidate_entity_keys),
                match_method=m.match_method,
            )
            for m in entity_matches
        ]

        extracted.append(
            ExtractedEvent(
                event_fingerprint=fingerprint,
                event_category=rule.category,
                headline=item.title.strip(),
                event_date_utc=item.published_at_utc,
                extraction_confidence=confidence,
                factual_certainty=factual_certainty,
                resolution_status=agg_status,
                needs_review=needs_review,
                review_reason=",".join(review_reasons) if review_reasons else None,
                evidence_title=item.title.strip(),
                evidence_snippet=snippet,
                matched_terms=matched_terms,
                entities=event_entities,
            )
        )

    return extracted
