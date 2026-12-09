"""News-discovery provider interfaces, models, and adapters."""

from app.integrations.news.base import NewsProvider
from app.integrations.news.gdelt import GDELTDocAdapter
from app.integrations.news.models import NewsArticle, NewsSearchQuery, NewsSearchResponse

__all__ = [
    "GDELTDocAdapter",
    "NewsArticle",
    "NewsProvider",
    "NewsSearchQuery",
    "NewsSearchResponse",
]
