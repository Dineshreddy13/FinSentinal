"""Manual CLI command for deterministic financial event intelligence processing.

Run explicitly from `backend/`:
    uv run python scripts/process_events.py --limit 100
    uv run python scripts/process_events.py --reprocess --limit 100
"""

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FinSentinel deterministic event extraction CLI.")
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Maximum pending news items to process (default: 100).",
    )
    parser.add_argument(
        "--reprocess",
        action="store_true",
        help="Reprocess already-processed items regardless of extraction version.",
    )
    return parser.parse_args()


def main() -> None:
    from app.services.event_processing import EventProcessingService

    args = _parse_args()
    summary = EventProcessingService().process_pending_news(
        limit=args.limit,
        reprocess_all=args.reprocess,
    )
    print(summary.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
