from collections.abc import Sequence
from contextlib import contextmanager

import pytest
from sqlalchemy.dialects import postgresql

from app.core.config import Settings
from app.db.repositories.sentiment import SentimentRepository
from app.services.sentiment import (
    FinBERTSentimentService,
    SegmentStatus,
    SentimentItemInput,
    SentimentLabel,
    SentimentSegmentResult,
    assess_segment_informativeness,
    chunk_text_sentence_aware,
    validate_finbert_id2label,
)
from app.services.sentiment_evaluation import (
    SentimentEvalRecord,
    compute_sentiment_evaluation,
)
from app.services.sentiment_processing import SentimentProcessingService


def _test_settings(**overrides: object) -> Settings:
    params: dict[str, object] = {
        "finbert_model_id": "ProsusAI/finbert",
        "finbert_model_revision": "0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031",
        "finbert_inference_version": "1.0.0",
        "finbert_device": "cpu",
        "finbert_max_length": 32,
        "finbert_batch_size": 2,
    }
    params.update(overrides)
    return Settings(**params)  # type: ignore[arg-type]


class _FakeFinBERTBackend:
    def __init__(self, *, fail_on_substring: str | None = None) -> None:
        self.fail_on_substring = fail_on_substring
        self.batch_calls: list[list[str]] = []

    @property
    def device(self) -> str:
        return "cpu"

    @property
    def id2label(self) -> dict[int, str]:
        return {0: "positive", 1: "negative", 2: "neutral"}

    def count_tokens(self, text: str) -> int:
        return len(text.split())

    def predict_batch(self, texts: Sequence[str]) -> list[dict[str, float]]:
        self.batch_calls.append(list(texts))
        outputs: list[dict[str, float]] = []
        for t in texts:
            if self.fail_on_substring and self.fail_on_substring in t:
                raise RuntimeError("Simulated inference tensor failure")
            lower = t.lower()
            if "rally" in lower or "profit" in lower:
                outputs.append({"positive": 0.85, "negative": 0.05, "neutral": 0.10})
            elif "penalty" in lower or "loss" in lower:
                outputs.append({"positive": 0.05, "negative": 0.82, "neutral": 0.13})
            else:
                outputs.append({"positive": 0.10, "negative": 0.15, "neutral": 0.75})
        return outputs


def test_lazy_model_loading_and_single_cache_across_batches() -> None:
    factory_calls = 0
    backend = _FakeFinBERTBackend()

    def factory(settings: Settings) -> _FakeFinBERTBackend:
        nonlocal factory_calls
        factory_calls += 1
        return backend

    svc = FinBERTSentimentService(_test_settings(), backend_factory=factory)
    assert svc.is_loaded is False
    assert factory_calls == 0

    items = [
        SentimentItemInput(news_item_id=1, title="Stocks rally on strong profit", summary=None),
        SentimentItemInput(news_item_id=2, title="Company faces penalty", summary="Loss reported."),
    ]
    results = svc.analyze_items(items)
    assert svc.is_loaded is True
    assert factory_calls == 1

    # Calling again reuses the cached backend
    svc.analyze_items(items[:1])
    assert factory_calls == 1

    scored = [r for r in results if r.status == SegmentStatus.SCORED]
    assert len(scored) == 3
    assert scored[0].predicted_label == SentimentLabel.POSITIVE
    assert scored[0].model_confidence == pytest.approx(0.85)
    assert scored[0].probabilities is not None
    assert (
        scored[0].probabilities.positive
        + scored[0].probabilities.negative
        + scored[0].probabilities.neutral
    ) == pytest.approx(1.0)


def test_validate_finbert_id2label_accepts_valid_and_rejects_invalid() -> None:
    assert validate_finbert_id2label({"0": "Positive", "1": "NEGATIVE", "2": "neutral"}) == {
        0: "positive",
        1: "negative",
        2: "neutral",
    }
    with pytest.raises(ValueError, match="Unexpected FinBERT label"):
        validate_finbert_id2label({0: "bullish", 1: "negative", 2: "neutral"})
    with pytest.raises(ValueError, match="exactly 3 labels"):
        validate_finbert_id2label({0: "positive", 1: "negative"})


def test_sentence_aware_chunking_preserves_long_summary_without_truncation() -> None:
    text = (
        "First sentence reports steady revenue growth. "
        "Second sentence describes expansion into new plants. "
        "Third sentence notes regulatory approval obtained cleanly."
    )
    chunks = chunk_text_sentence_aware(
        text,
        segment_type="summary_chunk",
        count_tokens=lambda s: len(s.split()),
        max_length=14,  # max_content_tokens = 12
    )
    assert len(chunks) >= 2
    assert [c.segment_index for c in chunks] == list(range(len(chunks)))
    reconstructed = " ".join(c.text for c in chunks)
    assert "First sentence" in reconstructed
    assert "Third sentence" in reconstructed
    assert len({c.input_hash for c in chunks}) == len(chunks)


def test_empty_text_and_unsupported_languages_are_skipped_explicitly() -> None:
    svc = FinBERTSentimentService(_test_settings(), backend_factory=lambda s: _FakeFinBERTBackend())
    items = [
        SentimentItemInput(news_item_id=10, title="   ", summary=None),
        SentimentItemInput(
            news_item_id=11,
            title="ఉద్యోగులను తొలగించొద్దు",
            summary="Declared non-English",
            language="Telugu",
        ),
        SentimentItemInput(
            news_item_id=12,
            title="ब्याज दरों में बदलाव नहीं",
            summary=None,
            language=None,
        ),
    ]
    results = svc.analyze_items(items)
    by_item = {(r.news_item_id, r.segment_type): r for r in results}

    assert by_item[(10, "headline")].status == SegmentStatus.SKIPPED_EMPTY
    assert by_item[(10, "headline")].predicted_label is None
    assert by_item[(10, "summary_chunk")].status == SegmentStatus.SKIPPED_EMPTY

    assert by_item[(11, "headline")].status == SegmentStatus.SKIPPED_UNSUPPORTED_LANGUAGE
    assert by_item[(12, "headline")].status == SegmentStatus.SKIPPED_UNSUPPORTED_LANGUAGE


def test_repository_compiles_append_only_on_conflict_do_nothing() -> None:
    repo = SentimentRepository()
    executed: list[object] = []

    class _FakeSession:
        def execute(self, stmt):
            executed.append(stmt)

            class _Res:
                def scalars(self):
                    return iter([1])

            return _Res()

    svc = FinBERTSentimentService(_test_settings(), backend_factory=lambda s: _FakeFinBERTBackend())
    res = svc.analyze_items([SentimentItemInput(news_item_id=1, title="Stocks rally")])
    inserted, skipped = repo.insert_sentiment_segments(_FakeSession(), res)  # type: ignore[arg-type]
    assert inserted == 1
    assert skipped == 1

    sql = str(executed[0].compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT ON CONSTRAINT uq_news_item_sentiments_versioned_segment DO NOTHING" in sql


class _InMemorySentimentRepo:
    def __init__(self, items: list[SentimentItemInput], *, fail_item_once: int | None = None):
        self.items = items
        self.fail_item_once = fail_item_once
        self._failed_once: set[int] = set()
        self.rows: dict[tuple, dict] = {}
        self.states: dict[int, dict] = {}

    def list_pending_news_items(
        self,
        session,
        *,
        model_id,
        model_revision,
        inference_version,
        limit=100,
        reprocess_all=False,
    ):
        pending = []
        for it in self.items:
            st = self.states.get(it.news_item_id)
            if (
                reprocess_all
                or st is None
                or st["status"] == "failed"
                or st["model_id"] != model_id
                or st["model_revision"] != model_revision
                or st["inference_version"] != inference_version
            ):
                pending.append(it)
        return pending[:limit]

    def insert_sentiment_segments(self, session, segments, *, processed_at_utc=None):
        inserted = 0
        dup = 0
        for seg in segments:
            if (
                self.fail_item_once == seg.news_item_id
                and seg.news_item_id not in self._failed_once
            ):
                self._failed_once.add(seg.news_item_id)
                raise RuntimeError("Simulated DB insert error")
            key = (
                seg.news_item_id,
                seg.segment_type,
                seg.segment_index,
                seg.input_hash,
                seg.model_id,
                seg.model_revision,
                seg.inference_version,
            )
            if key in self.rows:
                dup += 1
            else:
                self.rows[key] = seg.model_dump()
                inserted += 1
        return inserted, dup

    def record_processing_state(self, session, **kwargs):
        self.states[kwargs["news_item_id"]] = kwargs


class _NoopSession:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def commit(self):
        return None

    @contextmanager
    def begin_nested(self):
        yield


def test_processing_idempotency_failure_recovery_and_revision_preservation() -> None:
    items = [
        SentimentItemInput(news_item_id=1, title="Stocks rally on profit"),
        SentimentItemInput(news_item_id=2, title="Company faces penalty"),
    ]
    repo = _InMemorySentimentRepo(items, fail_item_once=2)
    s_v1 = _test_settings()
    svc_v1 = FinBERTSentimentService(s_v1, backend_factory=lambda s: _FakeFinBERTBackend())

    proc_v1 = SentimentProcessingService(
        session_factory=lambda: _NoopSession(),  # type: ignore[arg-type]
        repository=repo,  # type: ignore[arg-type]
        sentiment_service=svc_v1,
        settings=s_v1,
    )

    # Run 1: item 1 succeeds, item 2 fails DB insert -> marked failed
    r1 = proc_v1.process_pending_news()
    assert r1.items_examined == 2
    assert r1.items_processed == 1
    assert r1.items_failed == 1
    assert r1.segments_scored == 1
    assert r1.segments_skipped == 1
    assert r1.segments_failed == 2
    assert r1.skip_reasons == {"empty_text": 1}
    assert repo.states[2]["status"] == "failed"
    rows_after_r1 = len(repo.rows)

    # Run 2: recovers failed item 2
    r2 = proc_v1.process_pending_news()
    assert r2.items_examined == 1
    assert r2.items_processed == 1
    assert r2.items_failed == 0
    assert r2.segments_scored == 1
    assert r2.segments_skipped == 1
    assert r2.segments_failed == 0
    rows_after_r2 = len(repo.rows)
    assert rows_after_r2 > rows_after_r1

    # Run 3: idempotent no-op
    r3 = proc_v1.process_pending_news()
    assert r3.items_examined == 0

    # Run 4: new model/inference version preserves historical outputs and appends new rows
    s_v2 = _test_settings(
        finbert_model_revision="new_rev_sha_999", finbert_inference_version="1.1.0"
    )
    svc_v2 = FinBERTSentimentService(s_v2, backend_factory=lambda s: _FakeFinBERTBackend())
    proc_v2 = SentimentProcessingService(
        session_factory=lambda: _NoopSession(),  # type: ignore[arg-type]
        repository=repo,  # type: ignore[arg-type]
        sentiment_service=svc_v2,
        settings=s_v2,
    )
    r4 = proc_v2.process_pending_news()
    assert r4.items_examined == 2
    assert r4.items_processed == 2
    assert len(repo.rows) == rows_after_r2 * 2
    assert any(row["inference_version"] == "1.0.0" for row in repo.rows.values())
    assert any(row["inference_version"] == "1.1.0" for row in repo.rows.values())


def test_sentiment_evaluation_metrics_and_unannotated_handling() -> None:
    # Unannotated template does not fabricate accuracy
    unannotated = [
        SentimentEvalRecord(
            article_id=1,
            segment_type="headline",
            segment_index=0,
            text="Headline 1",
            human_sentiment_label=None,
            model_prediction="neutral",
            positive_prob=0.1,
            negative_prob=0.1,
            neutral_prob=0.8,
        )
    ]
    report_un = compute_sentiment_evaluation(unannotated)
    assert report_un.annotated_count == 0
    assert report_un.measured_accuracy is None
    assert report_un.model_prediction_distribution["neutral"] == 1

    # Annotated sample computes exact confusion matrix and macro F1
    annotated = [
        SentimentEvalRecord(
            article_id=1,
            segment_type="headline",
            segment_index=0,
            text="A",
            human_sentiment_label="positive",
            model_prediction="positive",
        ),
        SentimentEvalRecord(
            article_id=2,
            segment_type="headline",
            segment_index=0,
            text="B",
            human_sentiment_label="negative",
            model_prediction="negative",
        ),
        SentimentEvalRecord(
            article_id=3,
            segment_type="headline",
            segment_index=0,
            text="C",
            human_sentiment_label="neutral",
            model_prediction="positive",
        ),
    ]
    report = compute_sentiment_evaluation(annotated)
    assert report.annotated_count == 3
    assert report.measured_accuracy == pytest.approx(0.6667, abs=1e-4)
    assert report.confusion_matrix["neutral"]["positive"] == 1
    assert report.per_class["negative"].f1 == pytest.approx(1.0)
    assert report.macro_f1 is not None


def test_generic_rss_titles_detected_and_skipped_without_model_load() -> None:
    company_titles = [
        "Websol Energy System Limited",
        "Gammon India Limited",
        "Reliance Industries",
        "State Bank of India",
        "Infosys Limited (NSE: INFY)",
    ]
    for title in company_titles:
        ok, reason = assess_segment_informativeness(title, segment_type="headline")
        assert ok is False
        assert reason == "company_name_only_title"

    generic_labels = [
        "Corporate Announcement",
        "Outcome of Board Meeting",
        "Infosys Limited - Financial Results",
        "Press Release - RBI",
        "Notification No. 12/2026",
    ]
    for title in generic_labels:
        ok, reason = assess_segment_informativeness(title, segment_type="headline")
        assert ok is False
        assert reason == "generic_non_descriptive_title"

    ok_short, reason_short = assess_segment_informativeness("Overview", segment_type="headline")
    assert ok_short is False
    assert reason_short == "non_informative_short_segment"

    meaningful_titles = [
        "Infosys Limited reports 14% rise in Q3 net profit",
        "Directions under Section 35A of the Banking Regulation Act, 1949 - Sample Co-op Bank Ltd",
        "Second Meeting of Payments Regulatory Board",
    ]
    for title in meaningful_titles:
        ok, reason = assess_segment_informativeness(title, segment_type="headline")
        assert ok is True
        assert reason is None

    svc = FinBERTSentimentService(_test_settings(), backend_factory=lambda s: _FakeFinBERTBackend())
    skipped_only = svc.analyze_items(
        [
            SentimentItemInput(
                news_item_id=101, title="Websol Energy System Limited", summary=None
            ),
            SentimentItemInput(
                news_item_id=102, title="Outcome of Board Meeting", summary="See attached file"
            ),
        ]
    )
    assert svc.is_loaded is False
    assert len(skipped_only) == 4
    assert all(
        r.status in {SegmentStatus.SKIPPED_NON_INFORMATIVE, SegmentStatus.SKIPPED_EMPTY}
        for r in skipped_only
    )
    assert all(r.predicted_label is None and r.probabilities is None for r in skipped_only)


def test_independent_headline_and_summary_scoring_and_no_neutral_fallback() -> None:
    svc = FinBERTSentimentService(_test_settings(), backend_factory=lambda s: _FakeFinBERTBackend())
    items = [
        # Generic title skipped, meaningful summary scored independently
        SentimentItemInput(
            news_item_id=201,
            title="Sadbhav Engineering Limited",
            summary="Company posts strong profit rally after infrastructure order win.",
        ),
        # Meaningful title scored, empty summary skipped independently
        SentimentItemInput(
            news_item_id=202,
            title="Stocks rally on strong quarterly profit",
            summary="   ",
        ),
    ]
    results = svc.analyze_items(items)
    by_key = {(r.news_item_id, r.segment_type): r for r in results}

    h201 = by_key[(201, "headline")]
    assert h201.status == SegmentStatus.SKIPPED_NON_INFORMATIVE
    assert h201.skip_reason == "company_name_only_title"
    assert h201.predicted_label is None
    assert h201.model_confidence is None
    assert h201.probabilities is None

    s201 = by_key[(201, "summary_chunk")]
    assert s201.status == SegmentStatus.SCORED
    assert s201.predicted_label == SentimentLabel.POSITIVE

    h202 = by_key[(202, "headline")]
    assert h202.status == SegmentStatus.SCORED
    assert h202.predicted_label == SentimentLabel.POSITIVE

    s202 = by_key[(202, "summary_chunk")]
    assert s202.status == SegmentStatus.SKIPPED_EMPTY
    assert s202.skip_reason == "empty_text"
    assert s202.predicted_label is None

    # Enforce model validator rejects skipped segments carrying a neutral default
    with pytest.raises(ValueError, match="must not carry predicted_label"):
        SentimentSegmentResult(
            news_item_id=999,
            segment_type="headline",
            segment_index=0,
            input_hash="abc",
            status=SegmentStatus.SKIPPED_NON_INFORMATIVE,
            predicted_label=SentimentLabel.NEUTRAL,
            model_id="ProsusAI/finbert",
            model_revision="0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031",
            inference_version="1.1.0",
            device="cpu",
            skip_reason="company_name_only_title",
        )

    # Evaluation report counts skipped/missing separately from neutral
    eval_report = compute_sentiment_evaluation(
        [
            SentimentEvalRecord(
                article_id=201,
                segment_type="headline",
                segment_index=0,
                text="Sadbhav Engineering Limited",
                human_sentiment_label=None,
                model_prediction=None,
            )
        ]
    )
    assert eval_report.skipped_or_missing_predictions == 1
    assert eval_report.model_prediction_distribution["neutral"] == 0
