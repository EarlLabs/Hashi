"""Minting subscription tokens and rendering what a user's client fetches.

WHAT: Mint subscription tokens and render the ordinary list, config archive,
      explicit V2Box documents and browser choices.
WHY:  backlog item 8, charter criterion 5, and amendment A: a v1 subscription is a
      base64-encoded list of client-entry URIs. This module is `control`'s ENTIRE
      half of the transport contract — order the entries, compose the display text,
      append it as the fragment, join, encode.

      The second shape is backlog item 27, and it is the charter's largest open
      question of phase 1 answered: the owner chose option (b) on 2026-08-09 —
      per-client config files behind the same token, rather than betting on what a
      third party's client will accept. Both shapes live here, behind ONE token and
      ONE route, because the token in the path is a bearer credential and every rule
      that protects it is written for that one route.
HOW:  the arithmetic that proves the contract: adding a transport adds ZERO lines
      to this file. Nothing here parses ``entry`` or a file's contents, branches on a
      transport name, or compares a label to a literal. It cannot, because it never
      learns which protocol produced any given line. Adding a FORMAT adds one
      function; adding a protocol adds none.
"""

import base64
import dataclasses
import io
import json
import logging
import secrets as secrets_module
import zipfile
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import quote, urlencode

from jinja2 import Environment, FileSystemLoader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from control.app.models import Credential, Node, NodeTransport, Subscription, TransportPurpose, User
from control.app.services import access, addresses, keymaterial, nodes, relay, routing
from control.app.settings import bound_settings
from edge.device_routing import DeviceRoutes, Variant, with_routes
from edge.egress import EgressNotRenderable
from edge.node import Credential as EdgeCredential
from edge.node import NodeView
from edge.registry import ClientConfig, ClientEntry, SubscriptionFormat, profile

logger = logging.getLogger(__name__)

# A fixed date for every archive entry. Not "now": see ``archive_of``. 1980-01-01 is
# the earliest a ZIP entry can express, so it reads as "deliberately none" rather than
# as a plausible-but-wrong build time.
ARCHIVE_TIMESTAMP = (1980, 1, 1, 0, 0, 0)

# 32 bytes of urlsafe entropy, per the control rulebook's ">= 32 bytes" rule. This
# is the ONLY authentication on the delivery route, so it is sized to be
# unguessable rather than convenient.
TOKEN_BYTES = 32

# WHAT AN EMPTY ARCHIVE IS — M23, round 1's item 4, re-confirmed on the real hosts in
# round 3. A link resolving to nothing answered 200 with a 22-byte ZIP: the bytes of an
# empty central directory and nothing else. A user's unarchiver opens it, shows an empty
# folder and says nothing, which is indistinguishable from a download that went wrong —
# and the walk watched one person's archive go 3897 B to 22 B after a failed revocation
# degraded both nodes, with nothing anywhere telling them their link was still good.
#
# So an empty archive holds one file saying so. That is the whole of the change, and the
# alternatives were both worse: a 404 says the token is unknown, which is the answer a
# REVOKED link gets and must keep getting, and an error status turns a fleet that is
# momentarily degraded into a client reporting a dead subscription.
#
# THE NAME CARRIES THE ANSWER, because a listing is often all a user sees before they
# decide the download failed.
#
# WHAT IT MAY NOT SAY is the rest of it: this text is served on a bearer path to whoever
# holds the token, so it names no node, no country, no address and no count, and it does
# not say whether this person has ever had anything. It says the link is fine, that
# nothing on their device needs changing, and who to ask — which is everything they can
# act on and nothing a stranger learns from.
#
# THAT RULE HAS A SECOND READER SINCE M27.2, which is why it is stricter than it reads:
# ``services/delivery.artifacts_for_node`` calls ``archive_of`` below and has what it
# returns placed on a node, so this text is held by whoever holds that box as well as by
# whoever holds the token. It says nothing about the fleet
# today and may go on saying nothing — M27.5 weighed a sentence here about a subscription
# being answered in part and refused it (``docs/decisions.md``, 2026-09-27).
EMPTY_ARCHIVE_NOTE_NAME = "no-configurations-right-now.txt"
EMPTY_ARCHIVE_NOTE = """\
There is nothing in this archive at the moment.

That is not a broken download and your link is not dead: the same link keeps
working, and there is simply nothing for it to hand over right now. Nothing on
your device needs to change and nothing needs re-importing.

Fetch the link again later. If it stays empty, ask the person who gave it to you.
"""


def token_digest(token: str) -> str:
    """The indexed lookup key for a token.

    Delegates to the bound ``SecretBox``, which owns the derived digest key — this
    module never holds the secret. See ``SecretBox.digest`` for why the digest is
    keyed rather than a plain hash.
    """
    from control.app.models.base import secret_box

    return secret_box().digest(token)


def issue(session: AsyncSession, user: User, *, label: str = "First link") -> Subscription:
    """Mint a fresh subscription for a user. Does not commit.

    The digest is derived through the bound secret box rather than from a key passed
    in, so a caller cannot accidentally use a different key than lookups will —
    that would produce a subscription that exists and can never be found.
    """
    token = secrets_module.token_urlsafe(TOKEN_BYTES)
    subscription = Subscription(
        user_id=user.id,
        label=label,
        token=token,
        token_digest=token_digest(token),
    )
    session.add(subscription)
    return subscription


async def find_by_token(session: AsyncSession, token: str) -> Subscription | None:
    """Resolve a token to a live subscription, or ``None``.

    Returns None for unknown, revoked, and revoked-user alike. The caller answers
    404 for all three — the control rulebook is explicit that a 403 would confirm a
    token once existed, which is more than a stranger should learn.

    The lookup is by digest, which is a single indexed equality comparison inside
    Postgres. That is what makes it constant-time with respect to the token's
    VALUE: there is no prefix scan and no early exit that a timing attack could
    measure to recover the token character by character.
    """
    digest = token_digest(token)
    result = await session.execute(
        select(Subscription).where(Subscription.token_digest == digest)
    )
    subscription = result.scalars().first()
    if subscription is None or not subscription.is_active:
        return None
    return subscription


def compose_label(entry: ClientEntry) -> str:
    """The display text a client shows for one entry.

    `control`'s job, not a transport's, because the fragment is a property of the
    subscription FORMAT that every scheme in it shares — writing it here means the
    charter's "pick an exit country" behaviour exists once instead of once per
    protocol.

    Country first: in a client's list, the country is what a user is choosing by.
    """
    if entry.country_label and entry.country_label != entry.display_label:
        return f"{entry.country_label} · {entry.display_label}"
    return entry.display_label or entry.country_label


async def _renderable_credentials(
    session: AsyncSession, user: User, subscription_id: str | None,
    over: Sequence[NodeTransport] | None,
) -> list[Credential]:
    """A host apply may prepare its own draft rows. Scope always applies."""
    link_id = await _selected_link(session, user, subscription_id)
    query = select(Credential).where(
        Credential.user_id == user.id, Credential.subscription_id == link_id,
        await access.credential_allowed(session, require_serving=over is None),
    )
    if over is not None:
        query = query.where(Credential.node_transport_id.in_([row.id for row in over]))
    return list((await session.scalars(query)).unique())


async def _selected_link(
    session: AsyncSession, user: User, subscription_id: str | None
) -> str | None:
    """Legacy callers receive the oldest active link; delivery always chooses explicitly."""
    if subscription_id is not None:
        return subscription_id
    return await session.scalar(
        select(Subscription.id).where(
            Subscription.user_id == user.id, Subscription.revoked_at.is_(None)
        ).order_by(Subscription.created_at, Subscription.id).limit(1)
    )


async def _subscriber_view(session: AsyncSession, row: NodeTransport) -> NodeView | None:
    view = nodes.node_view(row.node)
    if not row.dedicated and row.bound_hop_id is None:
        return view
    far = await relay.eligible_far_node(session, row, require_serving=True)
    if far is None:
        return None
    return dataclasses.replace(
        view, display_name=f"{far.name} via {row.node.name}", location_label=far.location_label,
    )


async def _route_fields(session: AsyncSession, row: NodeTransport) -> str:
    """Describe the configured exit, including a shared hop that is temporarily down."""
    far_end = aliased(NodeTransport)
    query = (
        select(Node.name).select_from(NodeTransport)
        .outerjoin(far_end, far_end.id == NodeTransport.peer_node_transport_id)
        .outerjoin(Node, Node.id == far_end.node_id)
        .where(NodeTransport.node_id == row.node_id,
               NodeTransport.purpose == TransportPurpose.RELAY_ENTRY)
    )
    if row.dedicated:
        query = query.where(NodeTransport.id == row.bound_hop_id)
    else:
        query = query.where(NodeTransport.dedicated.is_(False))
    exits = (await session.scalars(query.limit(2))).all()
    if len(exits) > 1 or (exits and exits[0] is None):
        return ""
    far = exits[0] if exits else None
    parts = (far or row.node.name, row.transport_name, row.node.name if far else "")
    return "&".join(
        f"hashi_{key}={quote(part, safe='')}"
        for key, part in zip(("node", "transport", "via"), parts, strict=True)
    )


async def entries_for(
    session: AsyncSession, user: User, *, over: Sequence[NodeTransport] | None = None,
    subscription_id: str | None = None
) -> list[ClientEntry]:
    """Every client entry this user should currently receive.

    Built from their credentials, so a revoked user yields nothing (their rows are
    gone) and — where ``over`` is left at its default, which is every caller a user's
    own fetch reaches — a user on a draft or degraded node yields nothing for it,
    because the node-transport is not serving. A caller that passes ``over`` gets the
    eligible entries on those rows, including a host being put into service.
    """
    rendered: list[ClientEntry] = []
    for credential in await _renderable_credentials(session, user, subscription_id, over):
        node_transport = credential.node_transport
        view = await _subscriber_view(session, node_transport)
        if view is None:
            continue
        transport = profile(node_transport.transport_name)
        if SubscriptionFormat.V1_URI_LIST not in transport.meta.subscription_formats:
            # Not this shape. Necessary since item 27 and not before it: until the
            # endpoint could deliver a file, a transport with no URI form could not be
            # enabled for users at all, so this loop only ever met URI transports.
            # Now one node can carry both, and without this line a user holding a
            # file transport would get a 500 on their ordinary subscription link —
            # their whole access broken by a node they were merely also given.
            continue

        entry = transport.profile.render_client(
            view,
            nodes.render_params(node_transport),
            EdgeCredential(subject=credential.subject),
        )
        fields = await _route_fields(session, node_transport)
        if fields:
            separator = "&" if "?" in entry.entry else "?"
            entry = dataclasses.replace(entry, entry=f"{entry.entry}{separator}{fields}")
        rendered.append(entry)

    # Sorted by the label a user actually reads, so the list in their client does
    # not reorder itself between refreshes — a reordering list looks like nodes
    # appearing and disappearing.
    rendered.sort(key=lambda entry: (entry.country_label, entry.display_label, entry.entry))
    return rendered


@dataclasses.dataclass(frozen=True)
class DeviceEntry:
    config: dict = dataclasses.field(repr=False)
    bypass: bool


async def device_entries(
    session: AsyncSession, subscription: Subscription,
    *, over: Sequence[NodeTransport] | None = None,
) -> list[DeviceEntry]:
    """Project only eligible credentials for this link and, on apply, this host."""
    entries = []
    credentials = await _renderable_credentials(session, subscription.user, subscription.id, over)
    for credential in sorted(credentials, key=lambda item: item.node_transport_id):
        row = credential.node_transport
        render = profile(row.transport_name).render_xray
        if render is None:
            continue
        view = await _subscriber_view(session, row)
        if view is not None:
            config = render(
                view, nodes.render_params(row), EdgeCredential(subject=credential.subject)
            )
            entries.append(DeviceEntry(config, row.device_bypass))
    return entries


async def current_routes(session: AsyncSession) -> DeviceRoutes | None:
    settings = bound_settings()
    if not settings.routing_device_suffixes.strip():
        return None
    return routing.device_routes(await routing.lists_in_force(session), settings)


def device_document(entries: Sequence[DeviceEntry], routes: DeviceRoutes | None) -> bytes:
    return json.dumps([
        with_routes(entry.config, routes) if entry.bypass and routes else entry.config
        for entry in entries
    ], separators=(",", ":"), ensure_ascii=False).encode()


_PAGE = Environment(
    loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates/pages"),
    autoescape=True,
).get_template("subscription.html")


def subscription_page(origin: str, name: str, *, entries: Sequence[DeviceEntry]) -> bytes:
    """Offer variants only for the listeners eligible on this link and host."""
    with_rules = any(entry.bypass for entry in entries)
    choices = []
    if entries:
        for variant, title in ((Variant.PLAIN, "Plain"), (Variant.RULES, "With rules")):
            if variant is Variant.RULES and not with_rules:
                continue
            query = "?" + urlencode({"format": variant.value})
            target = f"{origin}/sub/{quote(name, safe='')}{query}"
            install = "v2box://install-sub?url=" + quote(target, safe="")
            choices.append((title, install + "#" + quote(f"Hashi {title}"), query, variant.value))
    return _PAGE.render(choices=choices, with_rules=with_rules).encode()


async def config_files_for(
    session: AsyncSession, user: User, *, over: Sequence[NodeTransport] | None = None,
    subscription_id: str | None = None
) -> list[ClientConfig]:
    """Every configuration FILE this user should currently receive — item 27.

    The second representation, and `control`'s whole half of it: ask each transport
    that declared it produces a file to produce one, then order and name the results.
    Nothing here reads a file's contents, and nothing compares a transport name to a
    literal — the arithmetic is the same as ``entries_for``'s, and adding a transport
    still adds zero lines.

    A user on only URI transports gets an empty list, which is correct rather than an
    error: they have nothing in this shape, and the endpoint says so with an empty
    archive for the same reason ``render`` returns an empty document.

    ``over`` is ``entries_for``'s, and means the same thing here: the rows to render
    this user's files from, defaulting to every row the fleet is serving.

    FOUR THINGS ARE SKIPPED RATHER THAN REFUSED, and the last two are M23's: a row that
    is not serving, a transport with no file shape, a credential that does not carry what
    its transport declares a consumer's material is, and — round 2 — a row whose
    parameters cannot be rendered into a tunnel at all. All four for one reason, and it
    is a property of this LOOP rather than a judgement about any of them: this is the
    only route a user touches, and a refusal anywhere in it is a 500 that takes away
    every node they have, not just the one it was about.
    """
    produced: list[ClientConfig] = []
    for credential in await _renderable_credentials(session, user, subscription_id, over):
        node_transport = credential.node_transport
        view = await _subscriber_view(session, node_transport)
        if view is None:
            continue
        transport = profile(node_transport.transport_name)
        if SubscriptionFormat.CLIENT_CONFIG_FILE not in transport.meta.subscription_formats:
            # Not this shape. Skipped rather than refused: a user with one URI
            # transport and one file transport must get the file, not an error about
            # the other one.
            continue

        # THE SAME BUILDER the render below is handed, built once so the credential that
        # is checked is the credential that is rendered.
        rendering = addresses.edge_credential(
            credential, addresses.spec_for(node_transport.transport_name)
        )

        # A credential that does not carry what its transport declares a consumer's
        # material IS — M23. A transport that gains a per-consumer value leaves every
        # credential minted before it unrenderable, and the renderer says so by refusing
        # rather than by handing the older, shared value out again. Skipped here, for the
        # reason the two skips above are: this user may hold working credentials on
        # other nodes, and letting one refusal out of this loop answers their whole
        # subscription with a 500 — every node they have, lost to one stale row.
        #
        # SILENT TO THE USER AND LOUD TO THE OPERATOR, which is the only honest split
        # available: this route may not explain itself to a stranger holding a token, and
        # the person who can fix it is reading the Keys screen, which counts exactly these
        # (``console.stale_material``). Their existing tunnel is unaffected — the node's
        # own config still authorises them.
        #
        # Asked of the DECLARATION rather than by catching the renderer's refusal: a
        # transport's exceptions share no base class, and giving them one in `control`
        # would mean importing a protocol's own module here.
        if keymaterial.missing_client_material(transport.meta.key_material, {
            **rendering.secrets, "subject": rendering.subject
        }):
            continue

        try:
            produced.append(
                transport.serialise(
                    SubscriptionFormat.CLIENT_CONFIG_FILE,
                    view,
                    nodes.render_params(node_transport),
                    # THE SAME BUILDER the node's own config is rendered from — M17. This
                    # file's ``Address`` line and that config's ``AllowedIPs`` are two
                    # renders of one allocation, and a second builder here is exactly how
                    # a person ends up authorised for an address their device does not
                    # use: a tunnel that comes up and carries nothing, with every screen
                    # green.
                    rendering,
                )
            )
        except EgressNotRenderable:
            # THE FOURTH SKIP, and the general form of the third — M23, round 2. A row
            # whose stored parameters no longer describe a tunnel anything can be built
            # for: a resolver in a family this tunnel cannot carry, or one inside the
            # tunnel's own range. Both are refused at input now, on every path that can
            # store one — but a fleet that stored one before that landed still holds it,
            # and this is the route that meets it.
            #
            # Skipped for the reason the three above are, which is the property this loop
            # has rather than a judgement about resolvers: this is the only route a user
            # touches, and ONE refusal escaping it answers their whole subscription with a
            # 500 — every node they hold, lost to one row that is not even about them. A
            # user whose only node is this one gets an empty archive instead, which is the
            # same answer a momentarily degraded fleet gives them and is not mistakable
            # for a revocation.
            #
            # ``EgressNotRenderable`` and nothing wider. It is ``edge``'s own type, shared
            # by every transport and owned by none, so catching it names no protocol —
            # which is exactly why the skip above asks a DECLARATION instead: a
            # transport's own exceptions share no base class, and reaching for one here
            # would mean importing a protocol's module into this file.
            #
            # WHAT THIS DOES NOT DO is tell the operator. The screen that counts the skip
            # above (``console.stale_material``) reads a credential's material, which is
            # `control`'s own vocabulary; whether a ROW can be rendered is a question only
            # the transport's parameters answer, and nothing declares which of them a
            # client file needs. So this one is silent on both sides until a declaration
            # exists to hang it on — recorded here rather than papered over, because the
            # repair is the same one the input refusal now forces: retype the resolver.
            continue

    # Same ordering rule, and the same reason, as ``entries_for``: a list that reorders
    # itself between refreshes looks like nodes appearing and disappearing.
    produced.sort(key=lambda config: (config.country_label, config.display_label, config.filename))
    return produced


def archive_of(configs: Sequence[ClientConfig]) -> bytes:
    """Several config files as one deterministic ZIP.

    One response body can hold one artefact, and a user may have several nodes — so
    the choice is an archive or a path per file. An archive keeps the public surface at
    exactly one route, which is the property this endpoint is most careful about: every
    logging rule, every cache header and the 404-for-everything behaviour are written
    once for ``/sub/{token}`` and would have to be re-established for anything new.

    Deterministic on purpose. ``ZipInfo`` defaults to the current clock, which would
    make two refreshes of an unchanged fleet return different bytes — noise that hides
    a real change, and a timestamp inside a file a user stores. Fixed entry dates and
    a sorted order instead.

    Names come from the transports (``ClientConfig.filename``), because a name is part
    of what makes a config importable. A collision between two nodes is resolved by
    suffixing rather than by overwriting: a ZIP with two identical names is one a client
    unpacks into a single file, and the user would silently be missing an exit.

    AN EMPTY ONE IS NOT EMPTY — M23. It carries one note instead, so a user can tell an
    archive with nothing in it from a download that failed; see ``EMPTY_ARCHIVE_NOTE``
    for what it may and may not say. Written through the same entry code as any config,
    so it is as deterministic and as unreadable-by-others as the rest.
    """
    buffer = io.BytesIO()
    used: set[str] = set()

    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        if not configs:
            note = zipfile.ZipInfo(
                filename=EMPTY_ARCHIVE_NOTE_NAME, date_time=ARCHIVE_TIMESTAMP
            )
            note.external_attr = 0o600 << 16
            archive.writestr(note, EMPTY_ARCHIVE_NOTE)

        for config in configs:
            name = config.safe_filename()
            if name in used:
                stem, _, suffix = name.rpartition(".")
                # The node id, not a counter: a counter depends on iteration order, so
                # the same fleet could name the same file differently between refreshes.
                marker = config.node_id.replace("-", "")[:8]
                name = f"{stem}-{marker}.{suffix}" if stem else f"{name}-{marker}"
            used.add(name)

            entry = zipfile.ZipInfo(filename=name, date_time=ARCHIVE_TIMESTAMP)
            # 0o600: this file is a credential on the user's disk, and an archive that
            # unpacks world-readable on a shared machine is one more copy than intended.
            entry.external_attr = 0o600 << 16
            archive.writestr(entry, config.content)

    return buffer.getvalue()


async def render(
    session: AsyncSession, user: User, *, over: Sequence[NodeTransport] | None = None,
    subscription_id: str | None = None
) -> str:
    """The subscription document, exactly as a client receives it.

    Base64 of newline-joined URIs — charter amendment A. Standard base64 with
    padding, because that is what the stock clients accept.

    An empty result is returned as an empty document rather than an error: a user
    whose every node is temporarily degraded gets a subscription that resolves to
    nothing, and their client keeps its last-known config. A 500 here would make a
    node outage look like a revocation.

    ``over`` is ``entries_for``'s and is passed straight through, so a document
    rendered over one node's rows is a SHORTER list and not a different shape.
    """
    entries = await entries_for(session, user, over=over, subscription_id=subscription_id)
    # The label is percent-encoded: it contains a space and a separator, and an
    # unencoded fragment is not a valid URI. Clients are forgiving about it, but a
    # user's client is the one thing we cannot debug remotely.
    lines = [f"{entry.entry}#{quote(compose_label(entry))}" for entry in entries]
    document = "\n".join(lines)
    return base64.b64encode(document.encode()).decode()
