import hashlib
import re
import threading
import unicodedata
from collections.abc import Callable, Sequence
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, model_validator

from app.core.config import Settings, get_settings
from app.services.entity_resolution import DEFAULT_ENTITY_SEEDS, normalize_entity_text

EXPECTED_FINBERT_LABELS = frozenset({"positive", "negative", "neutral"})
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|(?:\s*\|\s*|\n+)")
_TITLE_PART_SPLIT_RE = re.compile(r"\s+(?:[-–—]|\|)\s+|\s*:\s+")
_WHITESPACE_RE = re.compile(r"\s+")
_ALPHA_RE = re.compile(r"[A-Za-z]")
_ALPHA_WORD_RE = re.compile(r"\b[A-Za-z]{2,}\b")
_TRAILING_TAG_RE = re.compile(r"(?:\s*[\(\[][A-Za-z0-9:\s.&/-]{1,24}[\)\]])+\s*$")

_COMPANY_SUFFIX_RE = re.compile(
    r"\b(?:limited|ltd|private\s+limited|pvt\.?\s*ltd|public\s+limited|llp|"
    r"incorporated|inc|corporation|corp|plc|llc|gmbh|co)\.?\s*$",
    re.IGNORECASE,
)
_EVENT_OR_PREDICATE_HINT_RE = re.compile(
    r"\b(?:"
    r"reports?|posts?|wins?|secures?|announces?|approves?|launches?|files?|faces?|"
    r"gets?|receives?|raises?|cuts?|hikes?|surges?|falls?|drops?|rises?|slumps?|"
    r"jumps?|widens?|narrows?|agrees?|signs?|acquires?|merges?|divests?|resigns?|"
    r"appoints?|invests?|defaults?|warns?|clarifies?|revises?|declares?|completes?|"
    r"profit|profits|loss|losses|revenue|revenues|earnings|ebitda|margin|margins|"
    r"dividend|bonus|split|buyback|order|orders|contract|contracts|penalty|fine|"
    r"fined|fraud|lawsuit|litigation|investigation|disruption|outage|strike|"
    r"cyberattack|breach|downgrade|upgrade|default|bankruptcy|insolvency|ipo|"
    r"against|amid|following|regarding|directions?|regulations?|redemption"
    r")\b",
    re.IGNORECASE,
)
_NON_INFORMATIVE_SUMMARY_PHRASES = frozenset(
    {
        "see attached",
        "see attached file",
        "see attached pdf",
        "refer attached",
        "refer attachment",
        "please refer attached",
        "please refer to the attached",
        "attached herewith",
        "as attached",
        "no summary available",
        "summary not available",
        "for more details visit website",
        "click here for details",
        "read more",
    }
)
_GENERIC_RSS_LABELS = (
    frozenset(
        {
            "corporate announcement",
            "corporate announcements",
            "company announcement",
            "company announcements",
            "exchange announcement",
            "exchange announcements",
            "exchange filing",
            "exchange filings",
            "regulatory filing",
            "regulatory filings",
            "regulatory disclosure",
            "regulatory disclosures",
            "disclosure",
            "disclosures",
            "general announcement",
            "general announcements",
            "general update",
            "general updates",
            "announcement",
            "announcements",
            "press release",
            "press releases",
            "news release",
            "news releases",
            "news update",
            "news updates",
            "notification",
            "notifications",
            "circular",
            "circulars",
            "notice",
            "notices",
            "intimation",
            "intimations",
            "board meeting",
            "board meeting intimation",
            "intimation of board meeting",
            "outcome of board meeting",
            "board meeting outcome",
            "financial result",
            "financial results",
            "quarterly result",
            "quarterly results",
            "unaudited financial results",
            "audited financial results",
            "annual report",
            "investor presentation",
            "shareholding pattern",
            "compliance certificate",
            "closure of trading window",
            "trading window closure",
            "clarification",
            "submission",
            "regulation 30",
            "reg 30",
            "regulation 30 disclosure",
            "update",
            "updates",
            "untitled",
            "no title",
            "na",
            "n a",
            "none",
            "summary",
            "nse",
            "bse",
            "rbi",
            "sebi",
            "nse india",
            "bse india",
            "investor meet",
            "analyst meet",
            "earnings call",
            "schedule of analyst meet",
        }
    )
    | _NON_INFORMATIVE_SUMMARY_PHRASES
)

_CODE_OR_DATE_STRIP_RE = re.compile(
    r"\b(?:q[1-4]|fy\d{2,4}|no|ref|circular|date|\d{4}|\d+)\b",
    re.IGNORECASE,
)

_KNOWN_COMPANY_ALIASES: frozenset[str] = frozenset(
    norm
    for seed in DEFAULT_ENTITY_SEEDS
    if seed.entity_type == "company"
    for alias_text in (seed.canonical_name, *(a[0] for a in seed.aliases))
    if (norm := normalize_entity_text(alias_text))
)
_KNOWN_COMPANY_EXACT_RAW: frozenset[str] = frozenset(
    re.sub(r"[^a-z0-9]+", " ", alias_text.lower()).strip()
    for seed in DEFAULT_ENTITY_SEEDS
    if seed.entity_type == "company"
    for alias_text in (seed.canonical_name, *(a[0] for a in seed.aliases))
    if alias_text.strip()
)
_KNOWN_REGULATOR_ALIASES: frozenset[str] = frozenset(
    re.sub(r"[^a-z0-9]+", " ", alias_text.lower()).strip()
    for seed in DEFAULT_ENTITY_SEEDS
    if seed.entity_type != "company"
    for alias_text in (seed.canonical_name, *(a[0] for a in seed.aliases))
    if alias_text.strip()
)


class SentimentLabel(StrEnum):
    """Supported FinBERT three-class sentiment labels."""

    POSITIVE = "positive"
    NEGATIVE = "negative"
    NEUTRAL = "neutral"


class SegmentStatus(StrEnum):
    """Outcome status for one sentiment segment."""

    SCORED = "scored"
    SKIPPED_EMPTY = "skipped_empty"
    SKIPPED_UNSUPPORTED_LANGUAGE = "skipped_unsupported_language"
    SKIPPED_NON_INFORMATIVE = "skipped_non_informative"


class TextSegment(BaseModel):
    """Normalized text segment with deterministic hash."""

    segment_type: str  # "headline" | "summary_chunk"
    segment_index: int
    text: str
    input_hash: str


class SentimentProbabilities(BaseModel):
    """Three-class softmax probabilities from FinBERT."""

    positive: float
    negative: float
    neutral: float


class SentimentSegmentResult(BaseModel):
    """Inference result for one news item segment (or explicit skip status)."""

    news_item_id: int
    segment_type: str
    segment_index: int
    input_hash: str
    status: SegmentStatus
    predicted_label: SentimentLabel | None = None
    model_confidence: float | None = None
    probabilities: SentimentProbabilities | None = None
    model_id: str
    model_revision: str
    inference_version: str
    device: str
    skip_reason: str | None = None

    @model_validator(mode="after")
    def _enforce_skipped_has_no_sentiment_label(self) -> "SentimentSegmentResult":
        """Ensure missing or skipped segments are never interpreted as neutral."""
        if self.status != SegmentStatus.SCORED:
            if (
                self.predicted_label is not None
                or self.model_confidence is not None
                or self.probabilities is not None
            ):
                raise ValueError(
                    f"Non-scored segment ({self.status}) must not carry predicted_label or probs."
                )
        elif (
            self.predicted_label is None
            or self.model_confidence is None
            or self.probabilities is None
        ):
            raise ValueError("Scored segment must carry predicted_label, confidence, and probs.")
        return self


class SentimentItemInput(BaseModel):
    """Projection of a persisted news item for sentiment inference."""

    news_item_id: int
    title: str
    summary: str | None = None
    language: str | None = None


class ModelBackendProtocol(Protocol):
    """Replaceable inference backend for lazy FinBERT loading and unit testing."""

    @property
    def device(self) -> str: ...

    @property
    def id2label(self) -> dict[int, str]: ...

    def count_tokens(self, text: str) -> int: ...

    def predict_batch(self, texts: Sequence[str]) -> list[dict[str, float]]: ...


def preprocess_text(raw: str | None) -> str:
    """Apply deterministic Unicode NFC normalization and whitespace collapsing."""
    if not raw:
        return ""
    normalized = unicodedata.normalize("NFC", raw)
    return _WHITESPACE_RE.sub(" ", normalized).strip()


def compute_input_hash(text: str) -> str:
    """Return SHA-256 hex digest of preprocessed segment text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def is_supported_english_text(
    text: str, declared_language: str | None = None
) -> tuple[bool, str | None]:
    """Check whether text is eligible for English-only ProsusAI/finbert inference."""
    if declared_language and declared_language.strip():
        lang_norm = declared_language.strip().lower()
        if lang_norm not in {"en", "eng", "english"}:
            return False, f"unsupported_declared_language:{declared_language.strip()}"

    alpha_chars = [ch for ch in text if ch.isalpha()]
    if not alpha_chars:
        return False, "no_alphabetic_content"

    latin_ascii_count = len(_ALPHA_RE.findall(text))
    if (latin_ascii_count / len(alpha_chars)) < 0.8:
        return False, "non_latin_or_non_english_script"

    return True, None


def _normalize_label_text(raw: str) -> str:
    cleaned = _TRAILING_TAG_RE.sub("", raw.strip())
    alnum = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    without_codes = _CODE_OR_DATE_STRIP_RE.sub(" ", alnum)
    return _WHITESPACE_RE.sub(" ", without_codes).strip()


def _classify_non_informative_part(part: str) -> str | None:
    """Return explicit skip reason if part is non-informative, else None."""
    cleaned = _TRAILING_TAG_RE.sub("", part.strip()).strip()
    if not cleaned:
        return "generic_non_descriptive_title"

    raw_lower = _WHITESPACE_RE.sub(" ", re.sub(r"[^a-z0-9]+", " ", cleaned.lower())).strip()
    if raw_lower in _KNOWN_REGULATOR_ALIASES or raw_lower in _GENERIC_RSS_LABELS:
        return "generic_non_descriptive_title"

    label_norm = _normalize_label_text(cleaned)
    if not label_norm or label_norm in _GENERIC_RSS_LABELS:
        return "generic_non_descriptive_title"

    if raw_lower in _KNOWN_COMPANY_EXACT_RAW:
        return "company_name_only_title"

    words = cleaned.split()
    if _COMPANY_SUFFIX_RE.search(cleaned) and len(words) <= 10:
        if not _EVENT_OR_PREDICATE_HINT_RE.search(cleaned):
            return "company_name_only_title"

    alpha_words = _ALPHA_WORD_RE.findall(cleaned)
    if len(alpha_words) <= 5:
        ent_norm = normalize_entity_text(cleaned)
        if ent_norm and ent_norm in _KNOWN_COMPANY_ALIASES:
            if not _EVENT_OR_PREDICATE_HINT_RE.search(cleaned):
                return "company_name_only_title"

    if len(alpha_words) < 2:
        return "non_informative_short_segment"

    return None


def assess_segment_informativeness(
    text: str,
    *,
    segment_type: str,
) -> tuple[bool, str | None]:
    """Detect generic/company-only RSS titles or non-informative segments."""
    cleaned = preprocess_text(text)
    if not cleaned:
        return False, "empty_text"

    if segment_type == "headline":
        without_trailing_tag = _TRAILING_TAG_RE.sub("", cleaned).strip() or cleaned
        parts = [p.strip() for p in _TITLE_PART_SPLIT_RE.split(without_trailing_tag) if p.strip()]
        if not parts:
            return False, "generic_non_descriptive_title"

        part_reasons = [_classify_non_informative_part(p) for p in parts]
        if any(reason is None for reason in part_reasons):
            return True, None

        non_none = [r for r in part_reasons if r is not None]
        if "generic_non_descriptive_title" in non_none:
            return False, "generic_non_descriptive_title"
        if "company_name_only_title" in non_none:
            return False, "company_name_only_title"
        return False, "non_informative_short_segment"

    # Summary / summary_chunk checks (keep real disclosures intact; skip bare labels/company)
    reason = _classify_non_informative_part(cleaned)
    if reason is not None:
        if reason == "company_name_only_title":
            return False, "company_name_only_summary"
        if reason == "generic_non_descriptive_title":
            return False, "generic_non_descriptive_summary"
        return False, reason
    return True, None


def validate_finbert_id2label(raw_id2label: dict[Any, Any]) -> dict[int, str]:
    """Validate and normalize FinBERT config id2label to {0,1,2} -> pos/neg/neu."""
    normalized: dict[int, str] = {}
    for k, v in raw_id2label.items():
        idx = int(k)
        label = str(v).strip().lower()
        if label not in EXPECTED_FINBERT_LABELS:
            raise ValueError(
                f"Unexpected FinBERT label {label!r}; expected {sorted(EXPECTED_FINBERT_LABELS)}"
            )
        normalized[idx] = label

    if set(normalized.values()) != EXPECTED_FINBERT_LABELS or len(normalized) != 3:
        raise ValueError(
            f"FinBERT id2label must map exactly 3 labels {sorted(EXPECTED_FINBERT_LABELS)}, "
            f"got {normalized}"
        )
    return normalized


def _split_long_sentence(
    sentence: str,
    *,
    count_tokens: Callable[[str], int],
    max_content_tokens: int,
) -> list[str]:
    words = sentence.split(" ")
    chunks: list[str] = []
    current_words: list[str] = []

    for word in words:
        if not word:
            continue
        candidate = " ".join([*current_words, word])
        if current_words and count_tokens(candidate) > max_content_tokens:
            chunks.append(" ".join(current_words))
            current_words = [word]
        else:
            current_words.append(word)

    if current_words:
        chunks.append(" ".join(current_words))
    return chunks


def chunk_text_sentence_aware(
    text: str,
    *,
    segment_type: str,
    count_tokens: Callable[[str], int],
    max_length: int = 512,
) -> list[TextSegment]:
    """Split long text into sentence-aware chunks respecting FinBERT token limits."""
    cleaned = preprocess_text(text)
    if not cleaned:
        return []

    max_content_tokens = max(8, max_length - 2)  # reserve [CLS] and [SEP]
    raw_sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(cleaned) if s.strip()]
    if not raw_sentences:
        raw_sentences = [cleaned]

    expanded_sentences: list[str] = []
    for sentence in raw_sentences:
        if count_tokens(sentence) <= max_content_tokens:
            expanded_sentences.append(sentence)
        else:
            expanded_sentences.extend(
                _split_long_sentence(
                    sentence,
                    count_tokens=count_tokens,
                    max_content_tokens=max_content_tokens,
                )
            )

    packed_texts: list[str] = []
    current_parts: list[str] = []
    for sentence in expanded_sentences:
        candidate = " ".join([*current_parts, sentence])
        if current_parts and count_tokens(candidate) > max_content_tokens:
            packed_texts.append(" ".join(current_parts))
            current_parts = [sentence]
        else:
            current_parts.append(sentence)

    if current_parts:
        packed_texts.append(" ".join(current_parts))

    return [
        TextSegment(
            segment_type=segment_type,
            segment_index=idx,
            text=chunk_text,
            input_hash=compute_input_hash(chunk_text),
        )
        for idx, chunk_text in enumerate(packed_texts)
    ]


class HuggingFaceFinBERTBackend:
    """Local PyTorch + Hugging Face Transformers inference backend for ProsusAI/finbert."""

    def __init__(self, settings: Settings) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        requested_device = settings.finbert_device.strip().lower()
        if requested_device == "cuda":
            if not torch.cuda.is_available():
                raise RuntimeError(
                    "FINBERT_DEVICE=cuda requested, but CUDA is not available on this host."
                )
            resolved_device = "cuda"
        elif requested_device == "cpu":
            resolved_device = "cpu"
        else:
            raise ValueError(
                f"Unsupported FINBERT_DEVICE={settings.finbert_device!r}; use 'cpu' or 'cuda'."
            )

        load_kwargs: dict[str, Any] = {
            "revision": settings.finbert_model_revision,
            "local_files_only": settings.finbert_local_files_only,
        }
        if settings.finbert_cache_dir:
            load_kwargs["cache_dir"] = settings.finbert_cache_dir

        self._torch = torch
        self._device = resolved_device
        self._max_length = settings.finbert_max_length
        self._tokenizer = AutoTokenizer.from_pretrained(settings.finbert_model_id, **load_kwargs)
        self._model = AutoModelForSequenceClassification.from_pretrained(
            settings.finbert_model_id, **load_kwargs
        )
        self._id2label = validate_finbert_id2label(self._model.config.id2label)
        self._model.to(self._device)
        self._model.eval()

    @property
    def device(self) -> str:
        return self._device

    @property
    def id2label(self) -> dict[int, str]:
        return self._id2label

    def count_tokens(self, text: str) -> int:
        return len(self._tokenizer.tokenize(text))

    def predict_batch(self, texts: Sequence[str]) -> list[dict[str, float]]:
        if not texts:
            return []
        encoded = self._tokenizer(
            list(texts),
            padding=True,
            truncation=True,
            max_length=self._max_length,
            return_tensors="pt",
        )
        encoded = {k: v.to(self._device) for k, v in encoded.items()}
        with self._torch.inference_mode():
            outputs = self._model(**encoded)
            probs = self._torch.softmax(outputs.logits, dim=-1).detach().cpu().tolist()

        results: list[dict[str, float]] = []
        for row in probs:
            results.append({self._id2label[idx]: float(prob) for idx, prob in enumerate(row)})
        return results


class FinBERTSentimentService:
    """Lazy-loading deterministic sentiment analysis service for financial news."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        backend_factory: Callable[[Settings], ModelBackendProtocol] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._backend_factory = backend_factory or HuggingFaceFinBERTBackend
        self._backend: ModelBackendProtocol | None = None
        self._lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        """Return True once the model backend has been lazily initialized."""
        return self._backend is not None

    def _get_backend(self) -> ModelBackendProtocol:
        if self._backend is None:
            with self._lock:
                if self._backend is None:
                    self._backend = self._backend_factory(self._settings)
                    validate_finbert_id2label(self._backend.id2label)
        return self._backend

    def _build_skipped_segment(
        self,
        *,
        item: SentimentItemInput,
        segment_type: str,
        segment_index: int,
        text_for_hash: str,
        status: SegmentStatus,
        skip_reason: str | None,
    ) -> SentimentSegmentResult:
        return SentimentSegmentResult(
            news_item_id=item.news_item_id,
            segment_type=segment_type,
            segment_index=segment_index,
            input_hash=compute_input_hash(text_for_hash),
            status=status,
            model_id=self._settings.finbert_model_id,
            model_revision=self._settings.finbert_model_revision,
            inference_version=self._settings.finbert_inference_version,
            device=self._settings.finbert_device.strip().lower(),
            skip_reason=skip_reason,
        )

    def _prepare_raw_input(
        self,
        *,
        item: SentimentItemInput,
        segment_type: str,
        raw_text: str | None,
    ) -> tuple[str | None, SentimentSegmentResult | None]:
        """Validate empty, English-language, and informativeness gates for one input."""
        cleaned = preprocess_text(raw_text)
        if not cleaned:
            return None, self._build_skipped_segment(
                item=item,
                segment_type=segment_type,
                segment_index=0,
                text_for_hash="",
                status=SegmentStatus.SKIPPED_EMPTY,
                skip_reason="empty_text",
            )

        supported, lang_reason = is_supported_english_text(cleaned, item.language)
        if not supported:
            return None, self._build_skipped_segment(
                item=item,
                segment_type=segment_type,
                segment_index=0,
                text_for_hash=cleaned,
                status=SegmentStatus.SKIPPED_UNSUPPORTED_LANGUAGE,
                skip_reason=lang_reason,
            )

        informative, info_reason = assess_segment_informativeness(
            cleaned,
            segment_type=segment_type,
        )
        if not informative:
            return None, self._build_skipped_segment(
                item=item,
                segment_type=segment_type,
                segment_index=0,
                text_for_hash=cleaned,
                status=SegmentStatus.SKIPPED_NON_INFORMATIVE,
                skip_reason=info_reason,
            )

        return cleaned, None

    def _summary_needs_token_chunking(self, item: SentimentItemInput) -> bool:
        cleaned = preprocess_text(item.summary)
        if not cleaned:
            return False
        supported, _ = is_supported_english_text(cleaned, item.language)
        if not supported:
            return False
        informative, _ = assess_segment_informativeness(cleaned, segment_type="summary_chunk")
        return informative

    def prepare_segments(
        self,
        item: SentimentItemInput,
        *,
        count_tokens: Callable[[str], int] | None = None,
    ) -> tuple[list[TextSegment], list[SentimentSegmentResult]]:
        """Build normalized segments and explicit skip records independently per segment."""
        segments: list[TextSegment] = []
        skipped: list[SentimentSegmentResult] = []

        cleaned_title, skipped_title = self._prepare_raw_input(
            item=item,
            segment_type="headline",
            raw_text=item.title,
        )
        if skipped_title is not None:
            skipped.append(skipped_title)
        elif cleaned_title is not None:
            segments.append(
                TextSegment(
                    segment_type="headline",
                    segment_index=0,
                    text=cleaned_title,
                    input_hash=compute_input_hash(cleaned_title),
                )
            )

        cleaned_summary, skipped_summary = self._prepare_raw_input(
            item=item,
            segment_type="summary_chunk",
            raw_text=item.summary,
        )
        if skipped_summary is not None:
            skipped.append(skipped_summary)
        elif cleaned_summary is not None:
            token_counter = count_tokens or self._get_backend().count_tokens
            chunk_candidates = chunk_text_sentence_aware(
                cleaned_summary,
                segment_type="summary_chunk",
                count_tokens=token_counter,
                max_length=self._settings.finbert_max_length,
            )
            for chunk in chunk_candidates:
                chunk_ok, chunk_reason = assess_segment_informativeness(
                    chunk.text,
                    segment_type="summary_chunk",
                )
                if chunk_ok:
                    segments.append(chunk)
                else:
                    skipped.append(
                        self._build_skipped_segment(
                            item=item,
                            segment_type=chunk.segment_type,
                            segment_index=chunk.segment_index,
                            text_for_hash=chunk.text,
                            status=SegmentStatus.SKIPPED_NON_INFORMATIVE,
                            skip_reason=chunk_reason,
                        )
                    )

        return segments, skipped

    def analyze_items(self, items: Sequence[SentimentItemInput]) -> list[SentimentSegmentResult]:
        """Run batched FinBERT sentiment inference across items using a single model load."""
        if not items:
            return []

        backend: ModelBackendProtocol | None = None
        if any(self._summary_needs_token_chunking(it) for it in items):
            backend = self._get_backend()

        pending_pairs: list[tuple[int, TextSegment]] = []
        results: list[SentimentSegmentResult] = []

        for item in items:
            token_counter = backend.count_tokens if backend is not None else None
            segments, skipped = self.prepare_segments(item, count_tokens=token_counter)
            results.extend(skipped)
            for seg in segments:
                pending_pairs.append((item.news_item_id, seg))

        if not pending_pairs:
            return results

        if backend is None:
            backend = self._get_backend()
        batch_size = self._settings.finbert_batch_size
        for offset in range(0, len(pending_pairs), batch_size):
            batch = pending_pairs[offset : offset + batch_size]
            probs_list = backend.predict_batch([seg.text for _, seg in batch])
            for (news_item_id, seg), score_map in zip(batch, probs_list, strict=True):
                pos = round(float(score_map["positive"]), 6)
                neg = round(float(score_map["negative"]), 6)
                neu = round(float(score_map["neutral"]), 6)
                best_label_str = max(
                    (("positive", pos), ("negative", neg), ("neutral", neu)),
                    key=lambda pair: pair[1],
                )[0]
                best_prob = max(pos, neg, neu)
                results.append(
                    SentimentSegmentResult(
                        news_item_id=news_item_id,
                        segment_type=seg.segment_type,
                        segment_index=seg.segment_index,
                        input_hash=seg.input_hash,
                        status=SegmentStatus.SCORED,
                        predicted_label=SentimentLabel(best_label_str),
                        model_confidence=best_prob,
                        probabilities=SentimentProbabilities(
                            positive=pos,
                            negative=neg,
                            neutral=neu,
                        ),
                        model_id=self._settings.finbert_model_id,
                        model_revision=self._settings.finbert_model_revision,
                        inference_version=self._settings.finbert_inference_version,
                        device=backend.device,
                    )
                )

        return results
