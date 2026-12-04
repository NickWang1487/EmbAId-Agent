from collections.abc import Iterator

import pytest
from httpx import AsyncClient

from src.ingestion import jobs, runtime, web
from src.ingestion.crawl_errors import INTERNAL_ERROR_MESSAGE, CrawlFailure
from src.ingestion.web import HttpPageFetcher, crawl_site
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


class _StaticFetcher:
    def __init__(self, responses: dict[str, str]) -> None:
        self.responses = responses
        self.requested_urls: list[str] = []

    async def fetch(self, url: str) -> str | None:
        self.requested_urls.append(url)
        return self.responses.get(url)


class _StubResponse:
    def __init__(self, status_code: int, body: bytes = b"") -> None:
        self.status_code = status_code
        self.is_redirect = False
        self.headers: dict[str, str] = {}
        self.encoding = "utf-8"
        self._body = body

    async def aiter_bytes(self):  # type: ignore[no-untyped-def]
        if self._body:
            yield self._body

    async def __aenter__(self) -> "_StubResponse":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


def _patch_http_routes(
    monkeypatch: pytest.MonkeyPatch, routes: dict[str, _StubResponse | Exception]
) -> list[str]:
    requested: list[str] = []

    class _Client:
        def stream(self, method: str, url: str) -> _StubResponse:
            requested.append(url)
            target = routes.get(url, _StubResponse(404))
            if isinstance(target, Exception):
                raise target
            return target

        async def aclose(self) -> None:
            return None

    async def _allow_url(url: str) -> None:
        return None

    monkeypatch.setattr(web, "pinned_client", lambda **kwargs: _Client())
    monkeypatch.setattr(web, "assert_public_url", _allow_url)
    return requested


async def test_robots_denial_is_saved_and_returned_by_api(
    authed_client: AsyncClient, ingestion_env: FakeSearchBackend
) -> None:
    project_id = await _project(authed_client)
    fetcher = _StaticFetcher(
        {"https://example.test/robots.txt": "User-agent: *\nDisallow: /"}
    )
    runtime.set_overrides(page_fetcher=fetcher)

    created = await authed_client.post(
        f"/v1/projects/{project_id}/sources",
        json={"type": "url_crawl", "config": {"url": "https://example.test/"}},
    )
    assert created.status_code == 201
    source = (await authed_client.get(f"/v1/projects/{project_id}/sources")).json()[0]
    assert source["status"] == "failed"
    assert "robots.txt" in source["last_error"]
    assert "disallowed" in source["last_error"]
    assert fetcher.requested_urls == ["https://example.test/robots.txt"]
    detail = await authed_client.get(f"/v1/sources/{source['id']}")
    assert detail.json()["last_error"] == source["last_error"]


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [
        (401, "HTTP 401"),
        (403, "403 Forbidden"),
        (404, "HTTP 404"),
        (429, "HTTP 429"),
        (502, "HTTP 502"),
    ],
)
async def test_http_failure_reason_is_saved_through_real_fetcher_pipeline(
    authed_client: AsyncClient,
    ingestion_env: FakeSearchBackend,
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    expected: str,
) -> None:
    project_id = await _project(authed_client)
    requested = _patch_http_routes(
        monkeypatch,
        {
            "https://example.test/robots.txt": _StubResponse(200, b""),
            "https://example.test": _StubResponse(status_code),
        },
    )

    created = await authed_client.post(
        f"/v1/projects/{project_id}/sources",
        json={"type": "url_crawl", "config": {"url": "https://example.test/"}},
    )
    assert created.status_code == 201
    source = (await authed_client.get(f"/v1/projects/{project_id}/sources")).json()[0]
    assert source["status"] == "failed"
    assert expected in source["last_error"]
    assert requested == ["https://example.test/robots.txt", "https://example.test"]


async def test_connection_error_masks_raw_exception_details(
    authed_client: AsyncClient,
    ingestion_env: FakeSearchBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id = await _project(authed_client)
    _patch_http_routes(
        monkeypatch,
        {
            "https://example.test/robots.txt": _StubResponse(200, b""),
            "https://example.test": RuntimeError("internal-socket-secret-token"),
        },
    )

    await authed_client.post(
        f"/v1/projects/{project_id}/sources",
        json={"type": "url_crawl", "config": {"url": "https://example.test/"}},
    )
    source = (await authed_client.get(f"/v1/projects/{project_id}/sources")).json()[0]
    assert source["status"] == "failed"
    assert "connection or timeout error" in source["last_error"]
    assert "internal-socket-secret-token" not in source["last_error"]


async def test_unexpected_internal_error_is_masked_in_source_last_error(
    authed_client: AsyncClient,
    ingestion_env: FakeSearchBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id = await _project(authed_client)

    async def explode(*args: object, **kwargs: object) -> list[object]:
        raise RuntimeError("sensitive stack detail")

    monkeypatch.setattr(jobs, "crawl_site", explode)

    await authed_client.post(
        f"/v1/projects/{project_id}/sources",
        json={"type": "url_crawl", "config": {"url": "https://example.test/"}},
    )
    source = (await authed_client.get(f"/v1/projects/{project_id}/sources")).json()[0]
    assert source["status"] == "failed"
    assert source["last_error"] == INTERNAL_ERROR_MESSAGE


async def test_crawl_site_skips_failing_subpages_and_blocked_robots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home_html = (
        "<html><title>Home</title><main>"
        '<a href="/blocked">Blocked</a>'
        + "Useful home content. " * 20
        + "</main></html>"
    ).encode()
    _patch_http_routes(
        monkeypatch,
        {
            "https://example.test/robots.txt": _StubResponse(403),
            "https://example.test": _StubResponse(200, home_html),
            "https://example.test/blocked": _StubResponse(403),
        },
    )

    pages = await crawl_site(
        "https://example.test/", fetcher=HttpPageFetcher(), allow_render=False, delay=0
    )
    assert len(pages) == 1
    assert "Useful home content" in pages[0].text


@pytest.mark.parametrize(
    ("status_code", "message"),
    [(401, "HTTP 401"), (403, "403 Forbidden"), (404, "HTTP 404"), (429, "HTTP 429"), (503, "503")],
)
async def test_http_fetcher_reports_status_without_network(
    monkeypatch: pytest.MonkeyPatch, status_code: int, message: str
) -> None:
    _patch_http_routes(monkeypatch, {"https://example.test/": _StubResponse(status_code)})
    with pytest.raises(CrawlFailure, match=message):
        await HttpPageFetcher().fetch("https://example.test/")
