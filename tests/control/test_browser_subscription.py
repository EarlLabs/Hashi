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
    app.state.settings = SimpleNamespace(public_base_url="https://control.example:8443")
    monkeypatch.setattr(delivery.subscriptions, "device_entries", AsyncMock(return_value=[]))
    app.dependency_overrides[delivery.session_dependency] = lambda: object()
    lookup = AsyncMock(return_value=SimpleNamespace(user=object(), id=1))
    render = AsyncMock(return_value=b"cGxhaW4=")
    monkeypatch.setattr(delivery.subscriptions, "find_by_token", lookup)
    monkeypatch.setattr(delivery.subscriptions, "render", render)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, lookup, render


@pytest.mark.parametrize("accept", [
    NAVIGATION["accept"],
    NAVIGATION["accept"] + ",application/signed-exchange;v=b3;q=0.7",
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
    assert "V2Box" not in page.text
    assert "Direct traffic" not in page.text
    assert PATH.split("/")[-1] not in page.text
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "no-store" in page.headers["cache-control"]
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert "set-cookie" not in page.headers
    lookup.assert_awaited_once()
    render.assert_not_awaited()


@pytest.mark.parametrize("switches", [(False,), (False, False), (False, True), (True,)])
async def test_rr1_rr4_choices_follow_eligible_listeners(endpoint, switches):
    """RR-1 RR-4: only an eligible listener with bypass offers rules and the warning."""
    client, _, _ = endpoint
    delivery.subscriptions.device_entries.return_value = [
        delivery.subscriptions.DeviceEntry({}, enabled) for enabled in switches
    ]
    page = await client.get(PATH, headers=NAVIGATION)
    assert page.status_code == 200
    assert 'href="?format=v1-uri-list"' in page.text
    assert 'href="?format=v2box-plain"' in page.text
    assert "Import V2Box · Plain" in page.text
    assert ("v2box-rules" in page.text) == any(switches)
    assert ("Import V2Box · With rules" in page.text) == any(switches)
    assert ("Direct traffic exposes your address" in page.text) == any(switches)


@pytest.mark.parametrize("body", [b"", b"cGxhaW4="])
@pytest.mark.parametrize("query,headers", [
    ("?format=v1-uri-list", NAVIGATION),
    ("", {}),
    ("", {**NAVIGATION, "accept": "text/html;q=0.7,*/*;q=0.8"}),
    ("", {**NAVIGATION, "accept": "text/html;q=0.7,text/plain"}),
    ("", {**NAVIGATION, "accept": "text/html,text/html;q=0"}),
    ("", {**NAVIGATION, "accept": "text/html,text/plain;q=1,text/plain;q=0"}),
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


@pytest.mark.parametrize("_rules", [None], ids=["RR-8 RR-11"])
def test_device_policy_inputs(_rules):
    """RR-8 RR-11: normalize configured zones and reject incomplete or oversize lists."""
    from dataclasses import replace

    from control.app.services.routing import Lists, device_routes

    lists = Lists(
        sources=(("active", ("source.example", "192.0.2.0/24")),),
        always=("=exact.example",), never=("veto.example",),
    )
    settings = SimpleNamespace(routing_device_suffixes=" .РФ.,xn--p1ai, Example ",
                               routing_max_entries=6)
    routes = device_routes(lists, settings)
    assert routes.direct.suffixes == ("example", "source.example", "xn--p1ai")
    assert routes.direct.networks == ("192.0.2.0/24",)
    assert routes.direct.names == ("exact.example",)
    assert routes.never.suffixes == ("veto.example",)
    assert device_routes(replace(lists, sources=(("missing", ()),)), settings) is None
    assert device_routes(replace(lists, never=("bad name",)), settings) is None
    mapped_source = replace(lists, sources=(("active", ("::ffff:0:0/96",)),))
    assert device_routes(mapped_source, settings) is None
    assert device_routes(replace(lists, never=("::ffff:c000:200/120",)), settings) is None
    assert device_routes(replace(lists, never=("2001:db8::/32",)), settings) is not None
    settings.routing_max_entries = 5
    assert device_routes(lists, settings) is None
    settings.routing_max_entries = 6
    for invalid in ("", "test,,example", "test,bad name", "192.0.2.1"):
        settings.routing_device_suffixes = invalid
        assert device_routes(lists, settings) is None


@pytest.mark.parametrize("_rules", [None], ids=["RR-7 RR-12"])
async def test_rr7_relay_and_file_cannot_opt_in(client, session, _rules):
    """RR-7 RR-12: even an authenticated operator cannot target an unsupported row."""
    import re

    from control.app.models import NodeTransport, TransportPurpose

    from .test_node_scopes import _node, _transport

    node = await _node(session, "private")
    listener = await _transport(session, node, "eligible")
    file = await _transport(session, node, "file")
    file.transport_name = "amneziawg"
    relay = await _transport(session, node, "relay", purpose=TransportPurpose.RELAY_ENTRY)
    relay.transport_name = listener.transport_name
    await session.commit()
    screen = (await client.get("/panel/transports")).text
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', screen)[1]
    for row in (file, relay):
        url = f"/panel/transports/{row.id}/device-bypass"
        assert url not in screen
        reply = await client.post(url, data={"csrf_token": csrf, "state": "on"})
        assert reply.status_code == 409
        assert not (await session.get(NodeTransport, row.id, populate_existing=True)).device_bypass
