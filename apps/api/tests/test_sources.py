from collections.abc import Iterator

import pytest
from httpx import AsyncClient

from src.ingestion import runtime
from src.search.factory import set_search_backend
from tests.fakes import FakeEmbeddings, FakeSearchBackend


@pytest.fixture
def ingestion_env() -> Iterator[FakeSearchBackend]:
    backend = FakeSearchBackend()
    set_search_backend(backend)
    runtime.set_overrides(
        search_backend=backend, embeddings=FakeEmbeddings(), chat_model=None, storage=None
    )
    yield backend
    runtime.clear_overrides()
    set_search_backend(None)


async def _project(client: AsyncClient) -> str:
    response = await client.post("/v1/projects", json={"name": "KB"})
    return response.json()["id"]


async def test_upload_indexes_document_and_chunks(
    authed_client: AsyncClient, ingestion_env: FakeSearchBackend
) -> None:
    project_id = await _project(authed_client)

    response = await authed_client.post(
        f"/v1/projects/{project_id}/documents/upload",
        files={
            "file": (
                "policy.txt",
                "本公司提供三十天內免費退貨。退貨需保持商品完整。".encode(),
                "text/plain",
            )
        },
    )

    assert response.status_code == 201
    document_id = response.json()["document_id"]

    detail = await authed_client.get(f"/v1/documents/{document_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "ready"
    assert body["chunk_count"] > 0
    assert len(ingestion_env.chunks) == body["chunk_count"]


async def test_upload_rejects_empty_file(
    authed_client: AsyncClient, ingestion_env: FakeSearchBackend
) -> None:
    project_id = await _project(authed_client)

    response = await authed_client.post(
        f"/v1/projects/{project_id}/documents/upload",
        files={"file": ("empty.txt", b"", "text/plain")},
    )

    assert response.status_code == 400


async def test_freshly_indexed_document_is_not_stale(
    authed_client: AsyncClient, ingestion_env: FakeSearchBackend
) -> None:
    project_id = await _project(authed_client)
    await authed_client.post(
        f"/v1/projects/{project_id}/documents/upload",
        files={"file": ("a.txt", "內容測試段落。".encode(), "text/plain")},
    )

    listing = await authed_client.get(f"/v1/projects/{project_id}/documents")

    assert listing.json()[0]["is_stale"] is False


async def test_aged_document_is_stale_until_verified(
    authed_client: AsyncClient, ingestion_env: FakeSearchBackend
) -> None:
    from datetime import UTC, datetime, timedelta

    from src.db.models import Document
    from src.db.session import session_scope

    project_id = await _project(authed_client)
    upload = await authed_client.post(
        f"/v1/projects/{project_id}/documents/upload",
        files={"file": ("a.txt", "內容測試段落。".encode(), "text/plain")},
    )
    document_id = upload.json()["document_id"]

    async with session_scope() as session:
        document = await session.get(Document, document_id)
        assert document is not None
        document.last_verified_at = datetime.now(UTC) - timedelta(days=400)

    listing = await authed_client.get(f"/v1/projects/{project_id}/documents")
    assert listing.json()[0]["is_stale"] is True

    stale_only = await authed_client.get(
        f"/v1/projects/{project_id}/documents", params={"stale_only": True}
    )
    assert len(stale_only.json()) == 1

    verified = await authed_client.post(f"/v1/documents/{document_id}/verify")
    assert verified.status_code == 200
    assert verified.json()["is_stale"] is False


async def test_delete_document_removes_index_entries(
    authed_client: AsyncClient, ingestion_env: FakeSearchBackend
) -> None:
    project_id = await _project(authed_client)
    upload = await authed_client.post(
        f"/v1/projects/{project_id}/documents/upload",
        files={"file": ("b.txt", "另一份文件的內容。".encode(), "text/plain")},
    )
    document_id = upload.json()["document_id"]
    assert ingestion_env.chunks

    response = await authed_client.delete(f"/v1/documents/{document_id}")

    assert response.status_code == 204
    assert ingestion_env.chunks == {}


async def test_create_url_source_requires_url(
    authed_client: AsyncClient, ingestion_env: FakeSearchBackend
) -> None:
    project_id = await _project(authed_client)

    response = await authed_client.post(
        f"/v1/projects/{project_id}/sources", json={"type": "url_crawl", "config": {}}
    )

    assert response.status_code == 400


class _CrawlResponseFetcher:
    def __init__(self, responses: dict[str, str]) -> None:
        self.responses = responses
        self.requested_urls: list[str] = []

    async def fetch(self, url: str) -> str | None:
        self.requested_urls.append(url)
        return self.responses.get(url)


@pytest.mark.parametrize(
    ("responses", "expected"),
    [
        ({"https://example.test/robots.txt": "User-agent: *\nDisallow: /"}, "robots.txt"),
        ({"https://example.test/robots.txt": "", "https://example.test": ""}, "403 Forbidden"),
        ({"https://example.test/robots.txt": "", "https://example.test": ""}, "429"),
    ],
)
async def test_failed_website_crawl_reason_is_saved_and_returned_by_api(
    authed_client: AsyncClient,
    ingestion_env: FakeSearchBackend,
    monkeypatch: pytest.MonkeyPatch,
    responses: dict[str, str],
    expected: str,
) -> None:
    from src.ingestion import jobs
    from src.ingestion.web import CrawlFailure

    project_id = await _project(authed_client)

    fetcher = None
    if expected == "robots.txt":
        fetcher = _CrawlResponseFetcher(responses)
        runtime.set_overrides(page_fetcher=fetcher)
    else:
        async def fail_crawl(*args: object, **kwargs: object) -> list[object]:
            message = "The website returned 403 Forbidden." if expected.startswith("403") else (
                "The website rate limited this crawl (HTTP 429). Please try again later."
            )
            raise CrawlFailure(message)

        monkeypatch.setattr(jobs, "crawl_site", fail_crawl)

    created = await authed_client.post(
        f"/v1/projects/{project_id}/sources",
        json={"type": "url_crawl", "config": {"url": "https://example.test/"}},
    )
    assert created.status_code == 201
    listed = await authed_client.get(f"/v1/projects/{project_id}/sources")
    source = listed.json()[0]
    assert source["status"] == "failed"
    assert expected in source["last_error"]
    if fetcher is not None:
        assert "disallowed" in source["last_error"]
        assert "https://example.test/robots.txt" in fetcher.requested_urls
        assert "https://example.test" not in fetcher.requested_urls
    assert (await authed_client.get(f"/v1/sources/{source['id']}")).json()["last_error"] == source[
        "last_error"
    ]


async def test_crawl_site_keeps_successful_static_page(ingestion_env: FakeSearchBackend) -> None:
    from src.ingestion.web import crawl_site

    html = "<html><title>Example</title><main>" + "Useful content. " * 20 + "</main></html>"
    fetcher = _CrawlResponseFetcher(
        {"https://example.test/robots.txt": "", "https://example.test": html}
    )
    pages = await crawl_site(
        "https://example.test/", fetcher=fetcher, allow_render=False, delay=0
    )
    assert len(pages) == 1
    assert "Useful content" in pages[0].text


@pytest.mark.parametrize(
    ("status_code", "message"),
    [(403, "403 Forbidden"), (429, "HTTP 429")],
)
async def test_http_fetcher_reports_blocking_status_without_network(
    monkeypatch: pytest.MonkeyPatch, status_code: int, message: str
) -> None:
    from src.ingestion import web
    from src.ingestion.web import CrawlFailure, HttpPageFetcher

    class Response:
        is_redirect = False
        headers: dict[str, str] = {}
        encoding = "utf-8"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

    Response.status_code = status_code

    class Client:
        def stream(self, *args: object, **kwargs: object) -> Response:
            return Response()

    monkeypatch.setattr(web, "pinned_client", lambda **kwargs: Client())

    async def allow_url(url: str) -> None:
        return None

    monkeypatch.setattr(web, "assert_public_url", allow_url)
    with pytest.raises(CrawlFailure, match=message):
        await HttpPageFetcher().fetch("https://example.test/")


async def test_source_config_secrets_are_redacted(
    authed_client: AsyncClient, ingestion_env: FakeSearchBackend
) -> None:
    project_id = await _project(authed_client)

    response = await authed_client.post(
        f"/v1/projects/{project_id}/sources",
        json={"type": "notion", "config": {"token": "secret-token-value"}},
    )

    assert response.status_code == 201
    assert response.json()["config"]["token"] == "***"


async def test_delete_source_cascades_to_documents_and_vectors(
    authed_client: AsyncClient, ingestion_env: FakeSearchBackend
) -> None:
    from src.db.models import Document, DocumentChunk, IngestionSource
    from src.db.session import session_scope
    from src.search.base import IndexedChunk

    project_id = await _project(authed_client)

    async with session_scope() as session:
        source = IngestionSource(
            project_id=project_id,
            type="url_crawl",
            config={"url": "https://example.com"},
            status="ready",
        )
        session.add(source)
        await session.flush()
        source_id = source.id

        document = Document(
            project_id=project_id,
            source_id=source.id,
            title="page",
            url="https://example.com/a",
            status="ready",
        )
        session.add(document)
        await session.flush()
        document_id = document.id

        chunk = DocumentChunk(
            document_id=document.id,
            project_id=project_id,
            content="爬取到的子頁內容。",
            ordinal=0,
        )
        session.add(chunk)
        await session.flush()
        await ingestion_env.upsert(
            [
                IndexedChunk(
                    chunk_id=chunk.id,
                    project_id=project_id,
                    document_id=document.id,
                    text=chunk.content,
                    embedding=FakeEmbeddings().embed_query(chunk.content),
                )
            ]
        )

    assert ingestion_env.chunks

    response = await authed_client.delete(f"/v1/sources/{source_id}")
    assert response.status_code == 204

    async with session_scope() as session:
        assert await session.get(Document, document_id) is None
    assert ingestion_env.chunks == {}


async def test_documents_are_scoped_to_owner(
    authed_client: AsyncClient, client: AsyncClient, ingestion_env: FakeSearchBackend
) -> None:
    project_id = await _project(authed_client)
    upload = await authed_client.post(
        f"/v1/projects/{project_id}/documents/upload",
        files={"file": ("c.txt", "私密內容。".encode(), "text/plain")},
    )
    document_id = upload.json()["document_id"]

    other = await client.post(
        "/auth/signup", json={"email": "intruder@example.com", "password": "sup3r-secret-pass"}
    )
    headers = {"Authorization": f"Bearer {other.json()['access_token']}"}

    response = await client.get(f"/v1/documents/{document_id}", headers=headers)
    assert response.status_code == 404
