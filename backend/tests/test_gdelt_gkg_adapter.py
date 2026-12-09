import asyncio
import hashlib
import io
import zipfile
from datetime import UTC, datetime

import httpx
import pytest

from app.core.config import Settings
from app.integrations.common import ProviderClientError, ProviderResponseError
from app.integrations.news import GDELTGKGAdapter, NewsSearchQuery


def _build_gkg_zip(tsv_content: str) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("20261209163000.gkg.csv", tsv_content.encode("utf-8"))
    raw = buf.getvalue()
    return raw, hashlib.md5(raw).hexdigest()


def _make_27_col_row(
    *,
    record_id: str = "20261209163000-0",
    pub_date: str = "20261209163000",
    domain: str = "example.com",
    url: str = "https://example.com/reliance-earnings",
    v1_themes: str = "ECON_STOCKMARKET;WB_1099_CORPORATE_FINANCE",
    v1_orgs: str = "Reliance Industries;NSE",
    tone: str = "1.5,3.0,1.5,4.5,12.0,0.0,320",
    title: str = "Reliance Q3 Update",
) -> str:
    cols = [""] * 27
    cols[0] = record_id
    cols[1] = pub_date
    cols[2] = "1"
    cols[3] = domain
    cols[4] = url
    cols[7] = v1_themes
    cols[13] = v1_orgs
    cols[15] = tone
    cols[18] = "https://example.com/thumb.jpg"
    cols[26] = f"<PAGE_TITLE>{title}</PAGE_TITLE>"
    return "\t".join(cols)


def _test_settings(**overrides: object) -> Settings:
    return Settings(
        provider_max_retries=1,
        provider_retry_base_delay_seconds=0.01,
        **overrides,
    )


def test_gkg_adapter_verifies_md5_and_parses_27_column_schema() -> None:
    row = _make_27_col_row()
    zip_bytes, md5_hex = _build_gkg_zip(row + "\n")
    lastupdate_body = (
        f"100 {'a' * 32} http://data.gdeltproject.org/gdeltv2/20261209163000.export.CSV.zip\n"
        f"{len(zip_bytes)} {md5_hex} http://data.gdeltproject.org/gdeltv2/20261209163000.gkg.csv.zip\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("lastupdate.txt"):
            return httpx.Response(200, text=lastupdate_body)
        if str(request.url) == "https://data.gdeltproject.org/gdeltv2/20261209163000.gkg.csv.zip":
            return httpx.Response(200, content=zip_bytes)
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GDELTGKGAdapter(_test_settings(), http_client=client)

    result = asyncio.run(adapter.fetch_latest_gkg())
    assert result.md5_expected == md5_hex
    assert result.md5_actual == md5_hex
    assert result.downloaded_bytes == len(zip_bytes)
    assert result.total_rows_parsed == 1
    assert len(result.articles) == 1

    article = result.articles[0]
    assert article.title == "Reliance Q3 Update"
    assert article.url == "https://example.com/reliance-earnings"
    assert article.domain == "example.com"
    assert article.organizations == ["Reliance Industries", "NSE"]
    assert article.themes == ["ECON_STOCKMARKET", "WB_1099_CORPORATE_FINANCE"]
    assert article.tone is not None
    assert article.tone.tone == 1.5
    assert article.tone.word_count == 320
    assert article.published_at_utc == datetime(2026, 12, 9, 16, 30, 0, tzinfo=UTC)
    assert result.retrieved_at_utc.tzinfo == UTC

    filtered = asyncio.run(
        adapter.search_articles(NewsSearchQuery(query="Reliance", max_records=5))
    )
    assert filtered.provider == "gdelt_gkg_v2"
    assert filtered.total_returned == 1


def test_gkg_adapter_rejects_md5_checksum_mismatch() -> None:
    zip_bytes, _ = _build_gkg_zip(_make_27_col_row() + "\n")
    lastupdate_body = (
        f"{len(zip_bytes)} {'0' * 32} "
        "http://data.gdeltproject.org/gdeltv2/20261209163000.gkg.csv.zip\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("lastupdate.txt"):
            return httpx.Response(200, text=lastupdate_body)
        return httpx.Response(200, content=zip_bytes)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GDELTGKGAdapter(_test_settings(), http_client=client)

    with pytest.raises(ProviderResponseError, match="checksum mismatch"):
        asyncio.run(adapter.fetch_latest_gkg())


def test_gkg_adapter_enforces_bounded_download_limit() -> None:
    zip_bytes, md5_hex = _build_gkg_zip(_make_27_col_row() + "\n")
    lastupdate_body = (
        f"{len(zip_bytes)} {md5_hex} "
        "http://data.gdeltproject.org/gdeltv2/20261209163000.gkg.csv.zip\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("lastupdate.txt"):
            return httpx.Response(200, text=lastupdate_body)
        return httpx.Response(200, content=zip_bytes)

    # Generate incompressible payload > 1024 bytes when zipped
    import os

    padded_row = _make_27_col_row(title=os.urandom(2048).hex())
    big_zip, big_md5 = _build_gkg_zip(padded_row + "\n")
    assert len(big_zip) > 1024
    lastupdate_big = (
        f"{len(big_zip)} {big_md5} "
        "http://data.gdeltproject.org/gdeltv2/20261209163000.gkg.csv.zip\n"
    )

    def big_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("lastupdate.txt"):
            return httpx.Response(200, text=lastupdate_big)
        return httpx.Response(200, content=big_zip)

    client = httpx.AsyncClient(transport=httpx.MockTransport(big_handler))
    adapter = GDELTGKGAdapter(
        _test_settings(gdelt_gkg_max_download_bytes=1024),
        http_client=client,
    )
    with pytest.raises(ProviderResponseError, match="exceeds limit"):
        asyncio.run(adapter.fetch_latest_gkg())


def test_gkg_adapter_refreshes_manifest_once_on_404_and_recovers() -> None:
    zip_bytes, md5_hex = _build_gkg_zip(_make_27_col_row() + "\n")
    manifest_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal manifest_calls
        if str(request.url).endswith("lastupdate.txt"):
            manifest_calls += 1
            ts = "20261209164500" if manifest_calls == 1 else "20261209170000"
            body = (
                f"{len(zip_bytes)} {md5_hex} "
                f"http://data.gdeltproject.org/gdeltv2/{ts}.gkg.csv.zip\n"
            )
            return httpx.Response(200, text=body)
        if "164500" in str(request.url):
            return httpx.Response(404)
        if "170000" in str(request.url):
            return httpx.Response(200, content=zip_bytes)
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GDELTGKGAdapter(_test_settings(), http_client=client)
    result = asyncio.run(adapter.fetch_latest_gkg())
    assert manifest_calls == 2
    assert result.manifest_refreshed is True
    assert result.feed_url.endswith("20261209170000.gkg.csv.zip")
    assert len(result.articles) == 1


def test_gkg_adapter_surfaces_404_after_single_manifest_refresh() -> None:
    zip_requests = 0
    manifest_requests = 0
    lastupdate_body = (
        f"6007597 {'f' * 32} http://data.gdeltproject.org/gdeltv2/20261209164500.gkg.csv.zip\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal zip_requests, manifest_requests
        if str(request.url).endswith("lastupdate.txt"):
            manifest_requests += 1
            return httpx.Response(200, text=lastupdate_body)
        zip_requests += 1
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = GDELTGKGAdapter(_test_settings(), http_client=client)

    with pytest.raises(ProviderClientError, match="HTTP 404"):
        asyncio.run(adapter.fetch_latest_gkg())

    assert manifest_requests == 2
    assert zip_requests == 2
