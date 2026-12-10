from collections.abc import Sequence

from pydantic import BaseModel

LABELS_ORDER: tuple[str, ...] = ("positive", "negative", "neutral")
VALID_LABELS = frozenset(LABELS_ORDER)


class SentimentEvalRecord(BaseModel):
    """Human-annotation evaluation template record (human_sentiment_label never fabricated)."""

    article_id: int
    segment_type: str
    segment_index: int
    text: str
    human_sentiment_label: str | None = None
    model_prediction: str | None = None
    positive_prob: float | None = None
    negative_prob: float | None = None
    neutral_prob: float | None = None


class ClassEvalMetrics(BaseModel):
    """Per-class precision, recall, F1, and support."""

    precision: float
    recall: float
    f1: float
    support: int


class SentimentEvaluationReport(BaseModel):
    """Evaluation metrics computed strictly from manually annotated ground-truth samples."""

    total_records: int
    annotated_count: int
    unannotated_count: int
    skipped_or_missing_predictions: int = 0
    measured_accuracy: float | None = None
    macro_precision: float | None = None
    macro_recall: float | None = None
    macro_f1: float | None = None
    per_class: dict[str, ClassEvalMetrics] = {}
    confusion_matrix: dict[str, dict[str, int]] = {}
    model_prediction_distribution: dict[str, int] = {}
    note: str = ""


def compute_sentiment_evaluation(
    records: Sequence[SentimentEvalRecord],
) -> SentimentEvaluationReport:
    """Compute accuracy, precision, recall, macro F1, and confusion matrix on annotated rows.

    Model predictions are counted separately from measured accuracy; unannotated rows
    (`human_sentiment_label` is None or blank) are never fabricated or scored as accurate.
    """
    pred_dist: dict[str, int] = {lbl: 0 for lbl in LABELS_ORDER}
    annotated: list[tuple[str, str]] = []
    unannotated_count = 0
    missing_or_skipped_count = 0

    for rec in records:
        if rec.model_prediction in VALID_LABELS:
            pred_dist[rec.model_prediction] += 1
        else:
            # Missing or skipped predictions must never default to or count as "neutral".
            missing_or_skipped_count += 1

        human = (rec.human_sentiment_label or "").strip().lower()
        if not human:
            unannotated_count += 1
            continue
        if human not in VALID_LABELS:
            raise ValueError(
                f"Invalid human_sentiment_label {rec.human_sentiment_label!r} "
                f"for article_id={rec.article_id}; expected {sorted(VALID_LABELS)}."
            )
        if rec.model_prediction not in VALID_LABELS:
            raise ValueError(
                f"Annotated article_id={rec.article_id} is missing valid model_prediction."
            )
        annotated.append((human, rec.model_prediction))

    if not annotated:
        return SentimentEvaluationReport(
            total_records=len(records),
            annotated_count=0,
            unannotated_count=unannotated_count,
            skipped_or_missing_predictions=missing_or_skipped_count,
            model_prediction_distribution=pred_dist,
            note=(
                "No human annotations present; accuracy and F1 are omitted to avoid "
                "fabricating ground-truth labels."
            ),
        )

    matrix: dict[str, dict[str, int]] = {
        actual: {pred: 0 for pred in LABELS_ORDER} for actual in LABELS_ORDER
    }
    correct = 0
    for actual, pred in annotated:
        matrix[actual][pred] += 1
        if actual == pred:
            correct += 1

    per_class: dict[str, ClassEvalMetrics] = {}
    for lbl in LABELS_ORDER:
        tp = matrix[lbl][lbl]
        fp = sum(matrix[other][lbl] for other in LABELS_ORDER if other != lbl)
        fn = sum(matrix[lbl][other] for other in LABELS_ORDER if other != lbl)
        support = sum(matrix[lbl].values())

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
        per_class[lbl] = ClassEvalMetrics(
            precision=round(precision, 4),
            recall=round(recall, 4),
            f1=round(f1, 4),
            support=support,
        )

    accuracy = round(correct / len(annotated), 4)
    macro_precision = round(sum(m.precision for m in per_class.values()) / len(LABELS_ORDER), 4)
    macro_recall = round(sum(m.recall for m in per_class.values()) / len(LABELS_ORDER), 4)
    macro_f1 = round(sum(m.f1 for m in per_class.values()) / len(LABELS_ORDER), 4)

    return SentimentEvaluationReport(
        total_records=len(records),
        annotated_count=len(annotated),
        unannotated_count=unannotated_count,
        skipped_or_missing_predictions=missing_or_skipped_count,
        measured_accuracy=accuracy,
        macro_precision=macro_precision,
        macro_recall=macro_recall,
        macro_f1=macro_f1,
        per_class=per_class,
        confusion_matrix=matrix,
        model_prediction_distribution=pred_dist,
        note="Metrics computed strictly over manually annotated records.",
    )
