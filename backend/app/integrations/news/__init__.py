"""News-discovery provider interfaces, models, deduplication, and adapters."""

from app.integrations.news.base import NewsProvider
from app.integrations.news.dedup import (
    canonicalize_url,
    compute_stable_article_id,
    deduplicate_articles,
)
from app.integrations.news.gdelt import GDELTDocAdapter
from app.integrations.news.gdelt_gkg import GDELTGKGAdapter
from app.integrations.news.models import (
    GKGFeedResult,
    GKGTone,
    GKGUpdateEntry,
    NewsArticle,
    NewsSearchQuery,
    NewsSearchResponse,
    RSSFeedConfig,
    RSSFeedResult,
)
from app.integrations.news.rss import OFFICIAL_RSS_FEEDS, OfficialRSSAdapter

__all__ = [
    "GDELTDocAdapter",
    "GDELTGKGAdapter",
    "GKGFeedResult",
    "GKGTone",
    "GKGUpdateEntry",
    "NewsArticle",
    "NewsProvider",
    "NewsSearchQuery",
    "NewsSearchResponse",
    "OFFICIAL_RSS_FEEDS",
    "OfficialRSSAdapter",
    "RSSFeedConfig",
    "RSSFeedResult",
    "canonicalize_url",
    "compute_stable_article_id",
    "deduplicate_articles",
]
