"""Delivery negotiation at the public route with synthetic subscription material."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from control.app.api import delivery

NAVIGATION = {
    "accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    "sec-fetch-mode": "navigate",
    "sec-fetch-dest": "document",
    "user-agent": "Mozilla/5.0",
}
PATH = "/sub/synthetic-fixture-only"


@pytest.fixture
async def endpoint(monkeypatch):
    app = FastAPI()
    app.include_router(delivery.router)
    app.dependency_overrides[delivery.session_dependency] = lambda: object()
    lookup = AsyncMock(return_value=SimpleNamespace(user=object(), id=1))
    render = AsyncMock(return_value=b"cGxhaW4=")
    monkeypatch.setattr(delivery.subscriptions, "find_by_token", lookup)
    monkeypatch.setattr(delivery.subscriptions, "render", render)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, lookup, render


@pytest.mark.parametrize("accept", [
    NAVIGATION["accept"],
    "text/html;q=1.0",
    "TEXT/HTML ; Q = 0.750 , */*;q=0.5",
])
async def test_rr1_rr4_rr6_navigation(endpoint, accept):
    """RR-1 RR-4 RR-6: offer only the plain list without recording the visit."""
    client, lookup, render = endpoint
    page = await client.get(PATH, headers={**NAVIGATION, "accept": accept})
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert page.text.count("href=") == 1
    assert 'href="?format=v1-uri-list"' in page.text
    assert PATH.split("/")[-1] not in page.text
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "no-store" in page.headers["cache-control"]
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert "set-cookie" not in page.headers
    lookup.assert_awaited_once()
    render.assert_not_awaited()


@pytest.mark.parametrize("body", [b"", b"cGxhaW4="])
@pytest.mark.parametrize("query,headers", [
    ("?format=v1-uri-list", NAVIGATION),
    ("", {}),
    ("", {**NAVIGATION, "accept": "text/html;q=0.7,*/*;q=0.8"}),
    ("", {**NAVIGATION, "accept": "text/html;q=0.7,text/plain"}),
    ("", {**NAVIGATION, "accept": "text/html,text/html;q=0"}),
    ("", {**NAVIGATION, "accept": "text/html,text/plain;q=bogus"}),
    ("", {**NAVIGATION, "accept": "text/html;q=1.001"}),
    ("", {"user-agent": "Mozilla/5.0", "accept": "text/html"}),
    ("", {**NAVIGATION, "sec-fetch-mode": "cors"}),
    ("", {**NAVIGATION, "sec-fetch-dest": "iframe"}),
    ("", {**NAVIGATION, "accept": "*/*"}),
    ("", {**NAVIGATION, "accept": "text/html;q=0,*/*"}),
])
async def test_rr3_rr5_payload(endpoint, query, headers, body):
    """RR-3 RR-5: explicit or ambiguous requests keep even an empty payload verbatim."""
    client, _, render = endpoint
    render.return_value = body
    response = await client.get(PATH + query, headers=headers)
    assert response.status_code == 200
    assert response.content == body


async def test_rr2_lookup_refusal(endpoint):
    """RR-2: a refused lookup stays an empty 404 even on navigation."""
    client, lookup, _ = endpoint
    lookup.return_value = None
    response = await client.get(PATH, headers=NAVIGATION)
    assert (response.status_code, response.content) == (404, b"")


async def test_rr3_archive_on_navigation(endpoint, monkeypatch):
    """RR-3: the existing archive keeps its bytes and filename on browser navigation."""
    client, _, render = endpoint
    monkeypatch.setattr(delivery.subscriptions, "config_files_for", AsyncMock(return_value=[]))
    response = await client.get(PATH + "?format=client-config-file", headers=NAVIGATION)
    assert response.status_code == 200
    assert response.content == delivery.subscriptions.archive_of([])
    assert response.headers["content-disposition"] == 'attachment; filename="hashi-configs.zip"'
    render.assert_not_awaited()


async def test_rr3_invalid_format_on_navigation(endpoint):
    """RR-3: an invalid format still fails validation before lookup."""
    client, lookup, _ = endpoint
    response = await client.get(PATH + "?format=unknown", headers=NAVIGATION)
    assert response.status_code == 422
    lookup.assert_not_awaited()
