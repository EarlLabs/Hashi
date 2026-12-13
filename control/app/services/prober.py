"""Asking the prober to open a tunnel and fetch a URL through it — M43.1.

WHAT: the control plane's side of the channel to the prober container (ADR 0002): one
      request per tunnel, one answer, and ``HttpProber``, which speaks it over HTTP.
WHY:  the protocol clients (Xray, amneziawg-go) and the NET_ADMIN they need live in a
      container of their own, so a bug in one of them cannot reach the secret key, the
      nodes' SSH keys or the users' tokens. This module is everything the control plane
      knows about it: an address from configuration and a JSON shape.
HOW:  ``POST {prober_url}/tunnel`` with ``{"format", "content", "fetch_url"}``, where
      ``format`` is the value of the ``SubscriptionFormat`` the content is in and
      ``content`` is the transport's own client entry or config file, rendered for the
      probe's credential. The prober answers ``{"fetched": bool, "exit_address": str|null}``.
      The channel carries a credential, so it stays on the local docker network and is
      never logged, and a failure is reported by TYPE only, never by message: an HTTP
      client's error text can quote the URL it dialled.

      THREE ANSWERS. ``None`` means the prober could not be asked (down, unreachable, an
      answer that is not the shape above), which the watch reports as "could not ask" and
      does not alert on. ``fetched=False`` is the prober saying it asked and the tunnel
      did not carry the fetch, which is the failure inside the protocol.
"""

import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TunnelRequest:
    """One tunnel to open. ``content`` holds a credential: never log or format this."""

    format: str
    content: str = ""
    fetch_url: str = ""

    def __repr__(self) -> str:
        return "TunnelRequest(...)"


@dataclass(frozen=True)
class TunnelAnswer:
    fetched: bool
    exit_address: str | None


class Prober(Protocol):
    async def tunnel(self, request: TunnelRequest) -> TunnelAnswer | None:
        """Open the tunnel and fetch through it; ``None`` when the prober cannot be asked."""
        ...


class HttpProber:
    """The prober over HTTP on the local docker network."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._transport = transport

    async def tunnel(self, request: TunnelRequest) -> TunnelAnswer | None:
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                response = await client.post(
                    f"{self._base_url}/tunnel",
                    json={
                        "format": request.format,
                        "content": request.content,
                        "fetch_url": request.fetch_url,
                    },
                )
            body = response.json()
            fetched = body["fetched"]
            exit_address = body.get("exit_address")
            if (
                response.status_code != 200
                or not isinstance(fetched, bool)
                or not (exit_address is None or isinstance(exit_address, str))
            ):
                return None
        except Exception as exc:
            # The TYPE only — see the module header.
            logger.warning("the prober could not be asked: %s", type(exc).__name__)
            return None
        return TunnelAnswer(fetched=fetched, exit_address=exit_address)


def from_settings(settings) -> Prober | None:
    """The prober the configuration names, or ``None`` when none is configured."""
    if not settings.prober_url:
        return None
    return HttpProber(settings.prober_url, timeout=settings.prober_timeout)
