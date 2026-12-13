"""M43.1 — the control plane's side of the channel to the prober container.

WHAT: ``services/prober.HttpProber`` and ``from_settings``.
WHY:  HW-26 (ADR 0002): the in-tunnel client is in a container of its own, and the control
      plane knows only an address from configuration and a JSON shape.
HOW:  ``httpx.MockTransport`` stands in for the prober; nothing opens a socket.
"""

import json
import logging

import httpx

from control.app.services import prober
from control.app.settings import Settings

SECRET_CONTENT = "vless://secret-subject@192.0.2.9:443"


def a_prober(handler) -> prober.HttpProber:
    return prober.HttpProber(
        "http://prober.invalid:8080/", timeout=1, transport=httpx.MockTransport(handler)
    )


REQUEST = prober.TunnelRequest(
    format="v1-uri-list", content=SECRET_CONTENT, fetch_url="https://fetch.example.com"
)


async def test_the_request_and_the_answer_have_the_documented_shape() -> None:
    """HW-26: POST /tunnel with format, content, fetch_url; answered fetched + exit_address."""
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"fetched": True, "exit_address": "192.0.2.10"})

    answer = await a_prober(handler).tunnel(REQUEST)

    assert answer == prober.TunnelAnswer(fetched=True, exit_address="192.0.2.10")
    assert seen["url"] == "http://prober.invalid:8080/tunnel"
    assert seen["body"] == {
        "format": "v1-uri-list",
        "content": SECRET_CONTENT,
        "fetch_url": "https://fetch.example.com",
    }


async def test_a_fetch_that_failed_is_an_answer_not_a_missing_one() -> None:
    """HW-4: the prober saying the tunnel did not carry the fetch is the failure itself."""
    answer = await a_prober(
        lambda r: httpx.Response(200, json={"fetched": False, "exit_address": None})
    ).tunnel(REQUEST)

    assert answer == prober.TunnelAnswer(fetched=False, exit_address=None)


async def test_a_prober_that_cannot_be_asked_is_none_and_logs_no_credential(caplog) -> None:
    """HW-9/HW-22: down, erroring or answering nonsense is "could not ask", by type only."""

    def refuses(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url} with {SECRET_CONTENT}")

    caplog.set_level(logging.DEBUG)
    assert await a_prober(refuses).tunnel(REQUEST) is None
    assert await a_prober(lambda r: httpx.Response(500)).tunnel(REQUEST) is None
    assert await a_prober(lambda r: httpx.Response(200, json={"fetched": "yes"})).tunnel(
        REQUEST
    ) is None
    assert await a_prober(lambda r: httpx.Response(200, text="not json")).tunnel(REQUEST) is None

    logged = caplog.text
    assert SECRET_CONTENT not in logged
    assert "prober.invalid" not in logged


def test_a_request_never_prints_its_credential() -> None:
    """HW-22: the content holds the probe's credential, so the repr leaves it out."""
    assert SECRET_CONTENT not in repr(REQUEST)
    assert SECRET_CONTENT not in str(REQUEST)


def test_no_prober_is_configured_by_default(settings: Settings) -> None:
    """HW-1/HW-26: the prober's address is configuration, with no default of ours."""
    assert prober.from_settings(settings) is None
    configured = settings.model_copy(update={"prober_url": "http://prober.invalid:8080"})
    assert isinstance(prober.from_settings(configured), prober.HttpProber)
