import hashlib
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.integrations.news.models import NewsArticle

TRACKING_QUERY_PARAMS = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid", "ref"})


def canonicalize_url(url: str) -> str:
    """Normalize an article URL for deterministic duplicate detection."""
    stripped = url.strip()
    parts = urlsplit(stripped)
    scheme = parts.scheme.lower()
    hostname = (parts.hostname or "").lower()
    if hostname.startswith("www."):
        hostname = hostname[4:]

    port = parts.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    netloc = f"{hostname}:{port}" if port is not None else hostname

    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    filtered_params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_QUERY_PARAMS
    ]
    filtered_params.sort()
    query = urlencode(filtered_params)
    return urlunsplit((scheme, netloc, path, query, ""))


def compute_stable_article_id(
    *,
    canonical_url: str,
    title: str = "",
    source_timestamp_raw: str | None = None,
    feed_id: str | None = None,
    upstream_id: str | None = None,
) -> str:
    """Compute a deterministic SHA-256 prefix identifier for a news item."""
    if upstream_id and upstream_id.strip():
        seed = f"{feed_id or 'news'}:{upstream_id.strip()}"
    else:
        seed = f"{canonical_url}|{title.strip()}|{source_timestamp_raw or ''}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def deduplicate_articles(articles: list[NewsArticle]) -> tuple[list[NewsArticle], int]:
    """Deduplicate normalized articles using stable identifiers and canonical URLs.

    Articles with matching `stable_id` are collapsed. Cross-feed duplicates sharing a
    canonical URL are also collapsed, while distinct filings inside a single feed that
    share a generic portal link (different titles/timestamps) are preserved via `stable_id`.
    """
    unique: list[NewsArticle] = []
    seen_stable_ids: set[str] = set()
    seen_canonical_urls: dict[str, str | None] = {}
    duplicates_removed = 0

    for article in articles:
        canonical = article.canonical_url or (canonicalize_url(article.url) if article.url else "")
        stable = article.stable_id or compute_stable_article_id(
            canonical_url=canonical,
            title=article.title,
            source_timestamp_raw=article.source_timestamp_raw,
            feed_id=article.feed_id,
        )

        if stable in seen_stable_ids:
            duplicates_removed += 1
            continue

        if canonical and canonical in seen_canonical_urls:
            previous_feed = seen_canonical_urls[canonical]
            if previous_feed != article.feed_id:
                duplicates_removed += 1
                continue

        seen_stable_ids.add(stable)
        if canonical and canonical not in seen_canonical_urls:
            seen_canonical_urls[canonical] = article.feed_id
        unique.append(article)

    return unique, duplicates_removed
