"""The delivery endpoint — the only route a user ever touches.

WHAT: ``GET /sub/{token}`` returns that user's subscription — the base64 document by
      default, explicit archive or V2Box JSON by format, and the choice page
      for browser document navigation.
WHY:  backlog item 8, charter criterion 5. This is the single artefact a user
      holds, and the reason a node or protocol can be swapped without them acting:
      their client re-fetches this URL and gets the new fleet.
HOW:  unauthenticated by design — the token IS the credential — which makes this the
      most exposed route in the system and the one with the most rules:

      * **404 for unknown AND revoked.** A 403 would confirm that a token once
        existed, which is more than a stranger should learn. Both go through the same
        path so they are also indistinguishable by timing.
      * **The token is never logged.** Not by uvicorn (``--no-access-log``), not by
        Caddy (``output discard``), and not here — no logger call in this module
        includes the path or the token, and the exception handler for the app is
        written the same way.
      * **No cache headers that would let a proxy keep it.** A cached subscription is
        a credential-bearing response sitting in someone else's storage, and it also
        defeats the whole rotation mechanism.
"""

import re

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.dependencies import session_dependency
from control.app.services import subscriptions
from edge.device_routing import Variant
from edge.registry import SubscriptionFormat

PAGE_POLICY = "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"

router = APIRouter()


# The headers every shape of this response carries. One mapping rather than one per
# branch: a second shape that quietly lost ``no-store`` would be a bearer-credential
# body sitting in a proxy's cache, and nothing would fail.
DELIVERY_HEADERS = {
    # no-store rather than no-cache: no-cache still permits storage with
    # revalidation, and this body is a bearer credential.
    "Cache-Control": "no-store, max-age=0",
    # Honour the declared type for both the page and payloads.
    "X-Content-Type-Options": "nosniff",
    # Nothing here is embeddable, and this is the one route an attacker can
    # cause a victim's browser to fetch.
    "X-Frame-Options": "DENY",
    # Keeps the token out of the Referer header if the body is ever opened in
    # a browser context that follows a link.
    "Referrer-Policy": "no-referrer",
}

# What the archive is called when a browser saves it. Fixed, and deliberately carrying
# nothing about the user or the token: this string ends up in a downloads folder and
# in a browser's own history.
ARCHIVE_FILENAME = "hashi-configs.zip"


# A signed exchange version can accompany HTML on Chromium navigations.
# Keep rejecting other unrecognised parameters and ambiguous weights.
_ACCEPT_RANGE = re.compile(
    r"(application/signed-exchange;v=b3|"
    r"[a-z0-9!#$%&'^_`|~.+-]+/(?:[a-z0-9!#$%&'^_`|~.+-]+|\*)|\*/\*)"
    r"(?:[ \t]*;[ \t]*q[ \t]*=[ \t]*(0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?))?",
    re.ASCII | re.IGNORECASE,
)


def _prefers_html(accept: str) -> bool:
    """Require one explicit, positive HTML range at the highest offered weight."""
    weights = {}
    for item in accept.split(","):
        match = _ACCEPT_RANGE.fullmatch(item.strip())
        if match is None:
            return False
        media_type = match[1].lower().partition(";")[0]
        if media_type in weights:
            return False
        weights[media_type] = float(match[2] or "1")
    html = weights.get("text/html", 0)
    return html > 0 and html == max(weights.values())


@router.get("/sub/{token}")
async def deliver_subscription(
    request: Request,
    # Bounded so an absurd path cannot become an expensive digest computation, and
    # so the route does not accept something that could never be a real token.
    token: str = Path(min_length=16, max_length=512),
    subscription_format: SubscriptionFormat | Variant = Query(
        default=SubscriptionFormat.V1_URI_LIST,
        alias="format",
    ),
    session: AsyncSession = Depends(session_dependency),
) -> Response:
    """Serve explicit formats first, or offer the list on a browser navigation."""
    subscription = await subscriptions.find_by_token(session, token)

    if subscription is None:
        # Deliberately identical for unknown, revoked, and revoked-user — and
        # identical across shapes, so which formats a token supports cannot be probed
        # either. Note there is no logging here at all: a "subscription not found" log
        # line with the path attached would be the leak this whole module is written
        # to avoid.
        return Response(status_code=status.HTTP_404_NOT_FOUND)

    if isinstance(subscription_format, Variant):
        entries = await subscriptions.device_entries(session, subscription)
        routes = None
        if (
            subscription_format is Variant.RULES
            and len(request.query_params.getlist("format")) == 1
            and any(entry.bypass for entry in entries)
        ):
            routes = await subscriptions.current_routes(session)
        return Response(
            content=subscriptions.device_document(entries, routes),
            media_type="application/json",
            headers=DELIVERY_HEADERS,
        )

    if (
        "format" not in request.query_params
        and request.headers.getlist("sec-fetch-mode") == ["navigate"]
        and request.headers.getlist("sec-fetch-dest") == ["document"]
        and _prefers_html(",".join(request.headers.getlist("accept")))
    ):
        return Response(
            content=subscriptions.subscription_page(
                request.app.state.settings.public_base_url, token,
                compatible=bool(await subscriptions.device_entries(session, subscription)),
            ),
            media_type="text/html",
            headers={
                **DELIVERY_HEADERS,
                "Content-Security-Policy": PAGE_POLICY,
            },
        )

    user = subscription.user

    if subscription_format is SubscriptionFormat.CLIENT_CONFIG_FILE:
        configs = await subscriptions.config_files_for(
            session, user, subscription_id=subscription.id
        )
        # An empty archive rather than a 404, for the same reason ``render`` returns an
        # empty document: a user whose nodes are momentarily degraded has not been
        # revoked, and their client must not report it as though they had been.
        return Response(
            content=subscriptions.archive_of(configs),
            media_type="application/zip",
            headers={
                **DELIVERY_HEADERS,
                # A fixed name with nothing identifying in it. Quoted because the
                # header's grammar requires it for anything but a bare token.
                "Content-Disposition": f'attachment; filename="{ARCHIVE_FILENAME}"',
            },
        )

    return Response(
        content=await subscriptions.render(session, user, subscription_id=subscription.id),
        # text/plain is what stock clients expect for a base64 subscription; a JSON
        # content type makes some of them refuse the response outright.
        media_type="text/plain; charset=utf-8",
        headers=DELIVERY_HEADERS,
    )
