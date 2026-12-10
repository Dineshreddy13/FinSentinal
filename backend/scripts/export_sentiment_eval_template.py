"""Export human-annotation sentiment template or score manually annotated JSON.

Run explicitly from `backend/`:
    uv run python scripts/export_sentiment_eval_template.py \
        --output ../docs/sentiment_eval_template.json
    uv run python scripts/export_sentiment_eval_template.py --evaluate path/to/annotated.json
"""

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export or score FinBERT evaluation templates.")
    parser.add_argument("--limit", type=int, default=50, help="Max records to export.")
    parser.add_argument("--output", type=Path, default=None, help="Output JSON template path.")
    parser.add_argument(
        "--segment-type",
        choices=("all", "headline", "summary_chunk"),
        default="all",
        help="Scored segment types to include in the template.",
    )
    parser.add_argument(
        "--evaluate",
        type=Path,
        default=None,
        help="Path to manually annotated JSON file to score.",
    )
    return parser.parse_args()


def _resolve_segment_text(
    *,
    title: str,
    summary: str | None,
    segment_type: str,
    segment_index: int,
    input_hash: str,
    chunks_by_hash: dict[str, str],
) -> str:
    from app.services.sentiment import compute_input_hash, preprocess_text

    if segment_type == "headline":
        return preprocess_text(title)
    if input_hash in chunks_by_hash:
        return chunks_by_hash[input_hash]
    cleaned_summary = preprocess_text(summary)
    if segment_index == 0 and compute_input_hash(cleaned_summary) == input_hash:
        return cleaned_summary
    return cleaned_summary


def main() -> None:
    from sqlalchemy import select

    from app.core.config import get_settings
    from app.db.models import NewsItem, NewsItemSentiment
    from app.db.session import SessionLocal
    from app.services.sentiment import chunk_text_sentence_aware, preprocess_text
    from app.services.sentiment_evaluation import (
        SentimentEvalRecord,
        compute_sentiment_evaluation,
    )

    args = _parse_args()
    if args.evaluate is not None:
        raw = json.loads(args.evaluate.read_text(encoding="utf-8"))
        records = [SentimentEvalRecord.model_validate(item) for item in raw]
        report = compute_sentiment_evaluation(records)
        print(report.model_dump_json(indent=2))
        return

    settings = get_settings()
    filters = [
        NewsItemSentiment.status == "scored",
        NewsItemSentiment.inference_version == settings.finbert_inference_version,
    ]
    if args.segment_type != "all":
        filters.append(NewsItemSentiment.segment_type == args.segment_type)

    with SessionLocal() as session:
        rows = session.execute(
            select(
                NewsItem.id,
                NewsItem.title,
                NewsItem.summary,
                NewsItemSentiment.segment_type,
                NewsItemSentiment.segment_index,
                NewsItemSentiment.input_hash,
                NewsItemSentiment.predicted_label,
                NewsItemSentiment.positive_prob,
                NewsItemSentiment.negative_prob,
                NewsItemSentiment.neutral_prob,
            )
            .join(NewsItemSentiment, NewsItemSentiment.news_item_id == NewsItem.id)
            .where(*filters)
            .order_by(
                NewsItem.id.asc(),
                NewsItemSentiment.segment_type.asc(),
                NewsItemSentiment.segment_index.asc(),
            )
            .limit(args.limit)
        ).all()

    chunks_cache: dict[int, dict[str, str]] = {}
    template: list[dict[str, object]] = []
    for r in rows:
        if r.id not in chunks_cache:
            cleaned = preprocess_text(r.summary)
            # Word-count chunk mapping recovers matching single/multi-sentence summary chunks
            approx_chunks = chunk_text_sentence_aware(
                cleaned,
                segment_type="summary_chunk",
                count_tokens=lambda txt: len(txt.split()),
                max_length=settings.finbert_max_length,
            )
            chunks_cache[r.id] = {c.input_hash: c.text for c in approx_chunks}
        seg_text = _resolve_segment_text(
            title=r.title,
            summary=r.summary,
            segment_type=r.segment_type,
            segment_index=r.segment_index,
            input_hash=r.input_hash,
            chunks_by_hash=chunks_cache[r.id],
        )
        template.append(
            SentimentEvalRecord(
                article_id=r.id,
                segment_type=r.segment_type,
                segment_index=r.segment_index,
                text=seg_text,
                human_sentiment_label=None,
                model_prediction=r.predicted_label,
                positive_prob=r.positive_prob,
                negative_prob=r.negative_prob,
                neutral_prob=r.neutral_prob,
            ).model_dump()
        )

    rendered = json.dumps(template, indent=2)
    if args.output is not None:
        args.output.write_text(rendered + "\n", encoding="utf-8")
        print(f"Wrote {len(template)} unannotated records to {args.output}")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
