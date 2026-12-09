"""Database repositories."""

from app.db.repositories.news import BatchUpsertResult, NewsRepository

__all__ = ["BatchUpsertResult", "NewsRepository"]
