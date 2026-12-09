from typing import Protocol

from app.integrations.news.models import NewsSearchQuery, NewsSearchResponse


class NewsProvider(Protocol):
    """Replaceable interface for financial news-discovery adapters."""

    async def search_articles(self, query: NewsSearchQuery) -> NewsSearchResponse:
        """Search recent news articles matching the given query."""
        ...
