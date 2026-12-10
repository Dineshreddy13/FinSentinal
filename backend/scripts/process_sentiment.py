"""Manual CLI command for local FinBERT sentiment processing.

Run explicitly from `backend/`:
    uv run python scripts/process_sentiment.py --limit 100
    uv run python scripts/process_sentiment.py --device cpu --offline --limit 100
"""

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FinSentinel local FinBERT sentiment CLI.")
    parser.add_argument("--limit", type=int, default=100, help="Max pending news items.")
    parser.add_argument(
        "--device",
        choices=("cpu", "cuda"),
        default=None,
        help="Override FINBERT_DEVICE (default from settings: cpu).",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Require local cached weights only (local_files_only=True).",
    )
    parser.add_argument(
        "--reprocess",
        action="store_true",
        help="Reprocess already-scored items without overwriting prior revisions.",
    )
    return parser.parse_args()


def main() -> None:
    from app.core.config import get_settings
    from app.services.sentiment_processing import SentimentProcessingService

    args = _parse_args()
    settings = get_settings()
    if args.device is not None or args.offline:
        settings = settings.model_copy(
            update={
                "finbert_device": args.device or settings.finbert_device,
                "finbert_local_files_only": args.offline or settings.finbert_local_files_only,
            }
        )

    service = SentimentProcessingService(settings=settings)
    summary = service.process_pending_news(
        limit=args.limit,
        reprocess_all=args.reprocess,
    )
    print(summary.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
