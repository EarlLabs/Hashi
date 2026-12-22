"""The admin panel — the screen the owner lives in.

WHAT: login, the console (Overview, Users, Nodes, Hops, Transports, Keys & configs,
      Audit log, Settings), and every action on each.
WHY:  criteria 2 and 3 are both phrased "from the panel", so this is not a
      convenience layer over the API — it is where those criteria are met.
HOW:  full pages for navigations, HTML FRAGMENTS for HTMX actions. The control
      rulebook names the trap: returning a full document from a partial route nests
      ``<html>`` inside the page and the bug looks like CSS.

      Autoescaping stays on everywhere. Node names, user nicknames and error
      strings are attacker-influenced text — a user's nickname is typed by the
      operator, but a node's ``state_detail`` can contain text from a remote host —
      and a ``|safe`` on any of them is an injection.

ONE panel, since M9.6. The CONSOLE is the redesign in ``design/`` — a persistent
sidebar over a swappable ``#main``, one screen per route, every creation flow in a
dialog. Overview, Users, Nodes, Hops, Transports, Keys & configs, Audit log and
Settings are its eight screens — the last two read-only, with no action on either —
and every action the pre-redesign fleet page carried has a home on one of them: enabling,
withdrawing and offering a transport and moving a node between states on the Nodes
screen, both rotations on Keys & configs, both halves of a hop on Hops.

``pages/index.html`` and ``pages/node.html`` are gone, and with them the two fragments
only they rendered into, ``panel/outcome.html`` and ``panel/health.html``. Every route
that had taken a longer name to keep out of theirs has the short one back:
``/nodes/{id}/apply``, ``POST /panel/hops`` and ``/hops/{id}/dissolve``,
``/nodes/{id}/state``, and ``/transports/{id}/withdraw`` + ``/offer`` — two routes
rather than the one toggle that name used to be, because one of them is destructive
and confirms first and the other is not and does not.

WHAT DID NOT GO WITH THEM. The two routes that answered a plain browser form with a
303 — ``POST /panel/nodes`` and ``POST /panel/nodes/{id}/transports`` — no longer
redirect: the console is the only caller and it asks with htmx.

AND THE REFUSAL SPLIT IS GONE TOO, since M23's eighth round. Those two routes kept one
last piece of the pre-redesign form: a caller that was not htmx got the ``DomainError``
envelope at 400 instead of the dialog at 422, on the reading that such a caller has
nowhere to render a field error. ``POST /panel/users`` never had it — it re-renders
its dialog for every caller — so one console answered the same kind of refusal in two
shapes, and the walk read the worse of them: 400 with the field sentences joined into
one paragraph that named no field and repeated itself once per missing box. Every panel
form now refuses the same way, which is the dialog at 422 with the message under the
box it is about. A caller that wants a machine-readable refusal has ``/api/**``, where
a request model answers per field and a service refusal answers in the envelope — the
panel is the operator's screen and was never the second API it was being read as.
"""

import dataclasses
import json
import logging
import pathlib
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from control.app import auth
from control.app.dependencies import session_dependency
from control.app.errors import (
    Conflict,
    DomainError,
    HopEndRefused,
    NodeCannotServe,
    NothingToApply,
    ParamsRefused,
)
from control.app.models import NodeState, OwnerList, TransportPurpose
from control.app.panel import wording
from control.app.services import (
    access,
    access_dialogs,
    addresses,
    apply,
    backups,
    console,
    health,
    hop_editor,
    links,
    listener_effects,
    node_editor,
    node_registration,
    nodes,
    onboarding,
    relay,
    revocation,
    rotation,
    routing,
    routing_refresh,
    topology,
    transports,
    users,
)

logger = logging.getLogger(__name__)

TEMPLATES = Jinja2Templates(directory=str(pathlib.Path(__file__).resolve().parent.parent
                                          / "templates"))

# Two routers: the login screen must NOT require a session, everything else must.
public = APIRouter(prefix="/panel")
router = APIRouter(prefix="/panel", dependencies=[Depends(auth.require_operator_page)])


# --- login -------------------------------------------------------------------

@public.get("/login", response_class=HTMLResponse)
async def login_form(request: Request) -> Response:
    return TEMPLATES.TemplateResponse(request, "pages/login.html", {"error": None})


@public.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
) -> Response:
    """Check a login and open a session.

    A failed attempt returns 401 with the same generic message for a wrong username
    and a wrong password. Distinguishing them would confirm the username, and the
    slow KDF in ``authenticate`` means the two paths also take comparable time.
    """
    if not auth.authenticate(request.app.state.settings, username, password):
        logger.info("failed operator login")
        return TEMPLATES.TemplateResponse(
            request,
            "pages/login.html",
            {"error": "Those credentials were not accepted."},
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    auth.log_in(request, username)
    request.session["limit_form_token"] = secrets.token_urlsafe(32)
    return RedirectResponse(url="/panel/", status_code=status.HTTP_303_SEE_OTHER)


@public.post("/logout")
async def logout(request: Request) -> Response:
    auth.log_out(request)
    return RedirectResponse(url="/panel/login", status_code=status.HTTP_303_SEE_OTHER)


# --- the console -------------------------------------------------------------

# The sidebar, in the order the design lists it. Every screen the console can reach
# is here and nothing else is: an entry pointing nowhere is the failure this list
# exists to prevent.
#
# Every entry is a boosted navigation that swaps ``#main``. The ``boost`` and ``note``
# keys that let one entry be an ordinary browser navigation to a not-yet-redesigned
# page went with the Fleet entry in M9.6: there is no such page left, and a flag no
# entry ever sets is a flag the next screen has to guess the meaning of.
#
# There is no Traffic entry, and its slot is given to nothing. That is decision 6's
# sharper half: a screen that exists to say "we do not measure this" is an invitation
# to add the measurement later.
NAV = (
    {"key": "overview", "label": "Overview", "url": "/panel/"},
    {"key": "users", "label": "Users", "url": "/panel/users"},
    {"key": "nodes", "label": "Nodes", "url": "/panel/nodes"},
    {"key": "hops", "label": "Hops", "url": "/panel/hops"},
    # M34's, beside Hops because it is about the same question — which way out a user's
    # traffic takes — and it shows the lists, never their use.
    {"key": "routing", "label": "Routing", "url": "/panel/routing"},
    {"key": "transports", "label": "Transports", "url": "/panel/transports"},
    {"key": "keys", "label": "Keys & configs", "url": "/panel/keys"},
    # M10.4's, in the design's own order: before Settings, so the two screens that are
    # about this control plane rather than about the fleet sit together at the bottom.
    {"key": "audit", "label": "Audit log", "url": "/panel/audit"},
    {"key": "settings", "label": "Settings", "url": "/panel/settings"},
)


def _is_htmx(request: Request) -> bool:
    """Whether htmx asked for this, rather than a browser navigating or reloading.

    A HISTORY RESTORE is the exception, and it is why this is a function rather than
    one header lookup. When the operator presses Back, htmx re-asks the server for
    the URL with ``HX-Request: true`` AND ``HX-History-Restore-Request: true``, then
    swaps what comes back into the HISTORY ELEMENT — the whole ``<body>``, not
    ``#main``. Answering that with a fragment replaces the shell with a bare screen:
    no sidebar, no header, no dialog slot. So a restore is served the whole document,
    exactly like a browser navigation, and htmx takes the body out of it.
    """
    if request.headers.get("HX-History-Restore-Request") == "true":
        return False
    return request.headers.get("HX-Request") == "true"


def _screen(
    request: Request,
    *,
    screen: str,
    current: str,
    title: str,
    subtitle: str,
    context: dict | None = None,
) -> Response:
    """One console screen, as a whole page or as the fragment ``#main`` takes.

    Both branches include the SAME screen template, so a reload and a sidebar click
    cannot render different things — which is the way this kind of shell usually
    rots. The fragment additionally carries the nav list out of band, because the
    sidebar sits outside ``#main`` and would otherwise keep highlighting the screen
    the operator just left.
    """
    payload = {
        "screen": screen,
        "current": current,
        "title": title,
        "subtitle": subtitle,
        "nav": NAV,
        "operator": request.app.state.settings.operator_username,
        **(context or {}),
    }
    if _is_htmx(request):
        return TEMPLATES.TemplateResponse(
            request, "panel/screen.html", {**payload, "oob": True}
        )
    return TEMPLATES.TemplateResponse(request, "pages/console.html", payload)


async def _overview(request: Request, session: AsyncSession) -> console.Overview:
    """The Overview's content, and the one thing on it that is not a database read.

    The backup record is a file on a read-only mount, written by the host's own schedule
    (M28.5), so it is fetched here — at the door, where every other dependency of a screen
    is resolved — and handed to ``console.overview`` as a value. Both routes below go
    through this rather than each reading the file, so the screen and its refresh cannot
    come to two accounts of one host's backups.

    ``backups.read`` never raises: a missing mount, a damaged record or a path pointing at
    something else all come back as a reading the screen has a sentence for. That is
    deliberate and it is the reason there is no try/except here — a shell script that
    wrote a file badly must not be able to take the panel's front page down.
    """
    return await console.overview(
        session,
        settings=request.app.state.settings,
        backup=await backups.read(request.app.state.settings.backup_record),
    )


@router.get("/", response_class=HTMLResponse)
async def overview(request: Request, session: AsyncSession = Depends(session_dependency)):
    """The map can refresh independently, without fetching the overview previews."""
    # Only the mounted map can ask for names. Opening or reloading the page starts without.
    users = _is_htmx(request) and request.query_params.get("users") == "on"
    fleet = await topology.overview(session, request.query_params.get("inspect"), users=users)
    context = {"fleet": fleet, "csrf_token": _limit_form_token(request)}
    if _is_htmx(request):
        target = request.headers.get("HX-Target")
        if target in {"fleet", "inspect"}:
            template = "panel/fleet_detail.html" if target == "inspect" else "panel/fleet.html"
            response = TEMPLATES.TemplateResponse(request, template, context)
            if users and target == "inspect":
                # Keep the checkbox and a person's id out of the address bar and history.
                shown = "none" if fleet.selected_user or fleet.stale else fleet.selection
                response.headers["HX-Replace-Url"] = f"/panel/?inspect={shown}"
            return response
    return _screen(
        request,
        screen="panel/screens/overview.html",
        current="overview",
        title="Overview",
        subtitle=(
            "what is serving, who can dial it, and whether the nodes are running "
            "what you told them to"
        ),
        context={**context, "overview": await _overview(request, session)},
    )


@router.post("/overview/panel-host", response_class=HTMLResponse)
async def panel_host(
    request: Request, host: str = Form(""), csrf_token: str = Form(""), users: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    """Save an authenticated operator's map choice and keep the panel selected."""
    expected = _limit_form_token(request)
    if not csrf_token.isascii() or not secrets.compare_digest(expected, csrf_token):
        raise HTTPException(status_code=403, detail="Reopen the panel host picker and try again.")
    error = None
    try:
        await topology.place_panel(session, host)
    except DomainError as exc:
        error = exc.message
    if not error and not _is_htmx(request):
        return RedirectResponse("/panel/?inspect=admin-service", status_code=303)
    fleet = await topology.overview(session, "admin-service", users=users == "on")
    return TEMPLATES.TemplateResponse(
        request, "panel/fleet.html",
        {"fleet": fleet, "csrf_token": csrf_token, "placement_error": error},
        status_code=422 if error else 200,
    )


@router.get("/nodes/{node_id}/profile", response_class=HTMLResponse)
async def fleet_profile(
    node_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    """The Overview inspector on its own, with the existing node edit operations."""
    fleet = await topology.profile(session, node_id)
    return _screen(
        request,
        screen="panel/fleet_profile.html",
        current="nodes",
        title=fleet.selected_node.name,
        subtitle="",
        context={"fleet": fleet, "standalone": True},
    )


@router.get("/overview/body", response_class=HTMLResponse)
async def overview_body(
    request: Request, session: AsyncSession = Depends(session_dependency)
):
    """The Overview's content on its own, for the refresh after a mutation."""
    return TEMPLATES.TemplateResponse(
        request,
        "panel/overview_body.html",
        {"overview": await _overview(request, session)},
    )


@router.get("/users", response_class=HTMLResponse)
async def users_screen(
    request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Users — the people who can dial the mesh.

    The screen says "users" and this function, its route and everything under it say
    ``user`` too, since M29 — the screens had said it for eleven milestones while the
    code said something else, and that is the gap M29 closed rather than a new rule.
    """
    return _screen(
        request,
        screen="panel/screens/users.html",
        current="users",
        title="Users",
        subtitle="who can dial the mesh, and the links each of them holds",
        context=await _users_context(session),
    )


@router.get("/users/table", response_class=HTMLResponse)
async def users_table(
    request: Request, session: AsyncSession = Depends(session_dependency)
):
    """The users table on its own, for the refresh after a mutation."""
    return TEMPLATES.TemplateResponse(
        request, "panel/users_table.html", await _users_context(session)
    )


async def _users_context(session: AsyncSession) -> dict:
    """What the users table needs, in one place so the screen and the refresh agree."""
    # READ ONCE and handed to both — M23, round 3. The note above the table and the cell
    # on a revoked row are two answers to the same question, and asking it twice is how
    # they come to disagree: the cell may only say the access is gone while the note says
    # nothing is in doubt.
    rows = await console.user_rows(session)
    unconfirmed = await console.unconfirmed_nodes(
        session, revoked_users=any(not row.is_active for row in rows)
    )
    return {
        "users": rows,
        "serving": len(await nodes.serving_transports(session)),
        # The nodes that are behind, as the block every screen draws with its own Apply
        # button — M32, out of M26's first walk's note. The note beside it is about a
        # withdrawal that cannot be confirmed, which is the other direction.
        "not_pushed": console.not_pushed(
            await console.nodes_missing_what_they_would_be_given(session)
        ),
        # What a withdrawal on this screen cannot promise — M23, round 2. Composed in
        # services/console.py from the Nodes screen's own two readings, and ``None`` on a
        # fleet where every host is confirmed, so the table carries no standing warning.
        #
        "withdrawal_doubt": console.withdrawal_doubt(unconfirmed),
        # The cell that used to read "no access", and since round 3 reads nothing at all
        # while that note is up. Passed in rather than written in the template because
        # whether it may be said is a decision this zone makes — see ``withdrawn_cell``.
        "access_withdrawn": console.withdrawn_cell(unconfirmed),
    }


@router.get("/users/new", response_class=HTMLResponse)
async def add_user_dialog(
    request: Request, session: AsyncSession = Depends(session_dependency)
) -> Response:
    return TEMPLATES.TemplateResponse(
        request, "panel/add_user_dialog.html", await _add_user_form(request, session)
    )


async def _add_user_form(
    request: Request, session: AsyncSession, *, nickname: str = "", error: str | None = None,
    scope: access.UserScope | None = None,
) -> dict:
    # A full public pool blocks the default batch, but the operator can still
    # select individual nodes for a new user.
    full = await console.full_pools(session)
    return {
        "nickname": nickname, "error": error, "batch_error": error and scope is None,
        "scope": scope or access.UserScope(), "fleet": await access_dialogs.choices(session),
        "csrf_token": _limit_form_token(request), "full_pools": full,
        "no_room": console.no_room_for_another_user(len(full)),
    }


# --- Nodes (M9.1) ------------------------------------------------------------

# These three come BEFORE ``/nodes/{node_id}`` further down the file, and the order is
# load-bearing: FastAPI matches in registration order, so a literal path declared after
# a path parameter would be swallowed by it.

@router.get("/nodes", response_class=HTMLResponse)
async def nodes_screen(
    request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Nodes — the machines that serve traffic and the machines that exit it."""
    return _screen(
        request,
        screen="panel/screens/nodes.html",
        current="nodes",
        title="Nodes",
        subtitle=(
            "the machines a user's link resolves to, and whether each is running "
            "what you told it to"
        ),
        context=await _nodes_context(request, session),
    )


@router.get("/nodes/table", response_class=HTMLResponse)
async def nodes_table(
    request: Request, session: AsyncSession = Depends(session_dependency)
):
    """The nodes table on its own, for the refresh after a mutation."""
    return TEMPLATES.TemplateResponse(
        request, "panel/nodes_table.html", await _nodes_context(request, session)
    )


async def _nodes_context(request: Request, session: AsyncSession) -> dict:
    """The rows, and the not-pushed block composed from those same rows (M32)."""
    rows = await console.node_rows(session, request.app.state.settings)
    return {
        "nodes": rows,
        "health": await console.health_notes(
            session, sender_configured=request.app.state.settings.health_alert_sender_configured
        ),
        "not_pushed": console.fleet_not_pushed(rows),
    }


@router.get("/nodes/{node_id}/edit", response_class=HTMLResponse)
async def edit_node_dialog(
    node_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    return TEMPLATES.TemplateResponse(
        request, "panel/edit_node_dialog.html",
        {**await node_editor.form(session, node_id), "errors": {}},
    )


@router.post("/nodes/{node_id}/edit", response_class=HTMLResponse)
async def edit_node(
    node_id: str, request: Request, name: str = Form(""), provider: str = Form(""),
    country: str = Form(""), location_label: str = Form(""), version: str = Form(""),
    confirmation: str = Form(""), session: AsyncSession = Depends(session_dependency),
):
    """Keep the original version on refusal, including across confirmation."""
    editor = await node_editor.form(session, node_id, lock=True, confirming=bool(confirmation))
    data = await request.form()
    values = editor["values"].copy()
    for key, value in (("name", name), ("location_label", location_label)):
        if key in data:
            values[key] = value.strip()
    for key, value in (("provider", provider), ("country", country)):
        if key in data:
            values[key] = value.strip() or None
    for key in ("address", "role", "visibility", "owner", "service"):
        if key in data:
            values[key] = str(data[key]).strip()
    try:
        review = await node_editor.submit(
            session, editor, values, version, confirmation, request.app.state.settings
        )
    except ValidationError as exc:
        errors = {str(e["loc"][0]): _refused_field(e) for e in exc.errors()}
    except DomainError as exc:
        field = getattr(exc, "field", "review")
        errors = {field: wording.for_the_page(exc.message)}
    else:
        if review:
            return TEMPLATES.TemplateResponse(
                request, "panel/edit_node_dialog.html",
                {**editor, **review, "values": values, "errors": {}},
            )
        toast = f"{values['name']} updated"
        if values["owner"] != editor["values"]["owner"]:
            hosts = await console.owner_apply_hosts(session, node_id)
            if hosts:
                toast += f" — apply {' and '.join(hosts)} to update credentials"
        return _mutation(request, toast=toast, keeping=values["name"],
                         events="nodes-changed, users-changed")
    await session.rollback()
    editor = await node_editor.form(session, node_id)
    for field in editor["restrictions"]:
        values[field] = editor["values"][field]
    return TEMPLATES.TemplateResponse(
        request, "panel/edit_node_dialog.html",
        {**editor, "values": values, "version": version, "errors": errors}, status_code=422,
    )


@router.get("/nodes/new", response_class=HTMLResponse)
async def add_node_dialog(request: Request, session: AsyncSession = Depends(session_dependency)):
    return TEMPLATES.TemplateResponse(
        request, "panel/add_node_dialog.html",
        _node_form(people=await console.owner_choices(session)),
    )


def _node_form(
    values: dict | None = None,
    errors: dict | None = None,
    *,
    key_dropped: bool = False,
    people=(),
) -> dict:
    """What the add-node dialog needs, in one place so first paint and refusal agree.

    ``defaults`` comes from ``services/nodes.py`` rather than from the template because
    M9 forbids a template naming a port — and because the value the form suggests and
    the value the service applies when the box is left empty must be the same one.

    ``key_dropped`` is true when the operator pasted a private key into a submission
    that was then refused. The key is deliberately not put back into the markup, and
    saying so AT THAT MOMENT is the difference between a rule and a trap: otherwise
    somebody fixes the field that was wrong, resubmits, and registers a node with no
    key at all — a failure that surfaces much later as an apply that cannot connect.
    It is false when they pasted nothing, because "your key was not kept" about a key
    that never existed is its own confusion.
    """
    return {
        "values": values or {},
        "errors": errors or {},
        "key_dropped": key_dropped,
        "people": people,
        "defaults": {
            "ssh_user": nodes.DEFAULT_SSH_USER,
            "ssh_port": nodes.DEFAULT_SSH_PORT,
        },
    }


# --- Nodes: what one offers, and what state it is in (M9.5) -------------------
#
# The three actions the pre-redesign node page was the only home for — enable a
# transport, withdraw one, move a node between states — reached from the Nodes screen's
# own row actions. Until they were here, M9's acceptance walk ("every step from the new
# screens, with no URL typed by hand") could not be completed, and M9.6 could not delete
# the page that still carries them.
#
# WHERE THEY LIVE, AND WHY THERE. A node's transports are a LIST inside a row, and a row
# has one actions cell: a withdraw button beside every chip would put controls in a data
# cell, which nothing else in this console does (UI-PATTERNS §3 — actions are the
# actions column). So the row's ``transports`` button opens a dialog about exactly one
# subject, what this node offers, where each transport gets its own line and its own
# button and the form that adds another sits under them. Moving a node between states is
# its own dialog because it is about the node rather than about what it runs.
#
# M15.2 added a FOURTH action to the same dialog — removing the row altogether, which is
# the only thing that frees the port and the config name it holds — and it lives beside
# withdraw for the same reason: it is about one node-transport, and the list of them is
# already here. Two buttons on a row rather than one toggle with a mode, because
# withdrawing and removing differ in what survives them and each states its own reach.
#
# The dialogs are on ``/nodes/{node_id}/...`` and the two mutations on
# ``/transports/{node_transport_id}/...``, because they are about different subjects: a
# dialog is about a NODE and asks what it offers, while withdrawing or offering is about
# one NODE-TRANSPORT row. Both of those mutations wore a ``/nodes/`` prefix until M9.6,
# only to stay clear of the pre-redesign page's ``POST /transports/{id}/state``, which
# drove the same job with htmx and so could not be told apart from them by a header.

# What a required box that was left empty is answered with. Field-level, at 422, like
# every other refusal in this console: a form with a box per parameter the transport
# declares cannot be corrected from one sentence at the top — and how many that is, is
# the transport's business and not a number to write down here. Shared with the
# establish-hop route below, which asks the same question of the same kind of box: a
# parameter the transport declares no default for is refused when it is left empty,
# whichever form it was left empty on.
NO_DEFAULT = "required — this transport declares no default to fall back on"

# What a form submitted with no protocol chosen is answered with, under the one control
# that was not answered. Its own sentence rather than the one above because nothing was
# left empty here that a transport declares anything about: this is the choice the rest
# of the form is built from.
NO_TRANSPORT_CHOSEN = "required — choose which protocol this node should offer"

# What the pool box is answered with when what arrived is not a count — M17. The panel's
# own refusal rather than the service's, because the service's parameter is a number and
# a form gives it text: there is nothing to hand over. It echoes nothing back and names no
# figure, since the box's own placeholder already says what it will take.
POOL_NOT_A_NUMBER = "a whole number — how many people this transport hands an address to"

# The longest a typed box may be, and what it is answered with over that — M17.2's
# acceptance. THE CAUSE, where ``relay.TOO_LONG_TO_REPEAT`` is the symptom: a transport's
# validator quotes the value it rejected, so a thousand characters pasted into an address
# box came back as a thousand characters under it and pushed the form off the screen. The
# echo is bounded in the service for every path at once; this is the box saying no first,
# in a sentence of its own, so what the operator reads is a limit rather than a
# validator's complaint about a value they can see is wrong.
#
# NO ``maxlength`` IN THE MARKUP, which this console has already learned once
# (``panel/add_user_dialog.html``): the attribute silently clips a paste and the record
# is then written under something other than what the operator typed. Refused, not
# trimmed.
#
# 255 is what ``api/schemas.py`` bounds a node's own address and host at, and no parameter
# any shipped transport declares takes more — the longest is a hostname. It echoes nothing
# back: the value is in the box beside the sentence, and repeating it is the defect.
VALUE_MAX_LENGTH = 255
VALUE_TOO_LONG = (
    f"{VALUE_MAX_LENGTH} characters or fewer — nothing was enabled, and the value is not "
    "repeated here"
)

# What a submission naming something this form cannot read is answered with. Above the
# form and not under a box, because the name it is about has no box — that is the whole
# complaint.
#
# REFUSED RATHER THAN DROPPED, and that is the same rule as the one above it: a value an
# operator supplied is used or refused, never quietly ignored. Before this route filtered
# anything, an unknown name reached the transport's model, which declares
# ``extra="forbid"`` and refused it — so a misspelled parameter came back as a refusal
# rather than as a node silently enabled with the transport's default in its place. That
# is worth keeping, and the sentence covers a minted name in the same breath: a
# submission cannot name one either, and being told why beats being told nothing.
#
# No rendered box can produce this. The console's own boxes are named for their group and
# every one of them is a field its transport declares, and another group's boxes are
# ignored rather than refused — a hidden input is the dialog's own doing, not the
# operator's.
NOT_ITS_PARAMETER = (
    "nothing was enabled — this form cannot read: {names}. A parameter this transport "
    "does not declare, or one the control plane mints for you, is never taken from a "
    "submission."
)

# The sentence a submission naming a retired transport is answered with used to be
# written here and now lives beside the declaration it reads — ``transports.
# NO_LONGER_OFFERED``, M20's acceptance. Three surfaces format it since the enable
# service began refusing the operation as well, and the one this module shows above the
# form is the same one an API caller is answered with.


@router.get("/transports/{node_transport_id}/withdraw", response_class=HTMLResponse)
async def withdraw_transport_dialog(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """The confirmation. UI-PATTERNS §3: a destructive action confirms in a dialog."""
    return TEMPLATES.TemplateResponse(
        request,
        "panel/withdraw_transport_dialog.html",
        {"offer": await console.offer_row(session, node_transport_id)},
    )


@router.post("/transports/{node_transport_id}/withdraw", response_class=HTMLResponse)
async def withdraw_transport(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Withdraw a transport from eligible links — criterion 3's other half.

    On this path rather than the pre-redesign page's ``POST /transports/{id}/state``
    only until M9.6 deleted that page; the direction stays in the URL rather than in a
    field for the reason ``_set_offered`` gives.
    """
    return await _set_offered(request, session, node_transport_id, offered=False)


@router.post("/transports/{node_transport_id}/offer", response_class=HTMLResponse)
async def offer_transport(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Restore a withdrawn transport to eligible links. No confirmation: it takes
    nothing away, and what it gives is stated on the row the button sits on."""
    return await _set_offered(request, session, node_transport_id, offered=True)


async def _set_offered(
    request: Request,
    session: AsyncSession,
    node_transport_id: str,
    *,
    offered: bool,
) -> Response:
    """Both directions, one implementation, and the direction in the URL rather than in
    a field.

    The service reads an explicit wanted value rather than toggling, so that a
    double-submitted form cannot put the fleet into the state the operator was trying to
    leave (``nodes.set_transport_enabled``). Two routes keep that property while the
    console gains what a toggle cannot have: one of them is destructive and confirms
    first, the other is not and does not.

    A toast rather than a banner, the same call the tear-down makes: this is the
    operator's own deliberate act and it succeeded. What it LEAVES BEHIND — a node still
    configured to serve what nobody is being offered — is in the sentence, and the
    confirmation said it before they pressed.
    """
    offer = await console.offer_row(session, node_transport_id)
    try:
        await nodes.set_transport_enabled(
            session, node_transport_id=node_transport_id, enabled=offered
        )
    except DomainError as exc:
        # Shown rather than raised: nothing was changed, and the operator is on the
        # screen this is about. Reachable only by a typed URL — the dialog offers no
        # button on a hop end, which is the one thing this refuses.
        #
        # IN THE CONSOLE'S OWN WORDS for that one thing, and not the service's. The
        # service sentence ends by naming a raw API call — with its path placeholder
        # unsubstituted — which is the opposite of the milestone whose acceptance line is
        # "no URL typed by hand", and it disagrees with what the dialog behind this
        # button says about the same row. It is not this route's to reword: the API is
        # its other caller and that envelope is what a script reads. So the console picks
        # the sentence the dialog already uses, from the same constant, and the two
        # cannot drift. Anything else this ever refuses keeps the service's words.
        return _mutation(
            request,
            banner=(
                console.OFFER_HOP_END
                if not offer.for_users
                else wording.for_the_page(exc.message)
            ),
            keeping=offer.node,
            events="nodes-changed",
        )
    if offered:
        # Offering again runs the same grant fan-out ``enable_transport`` does, so the
        # material a user holds moves and the Keys screen's "users on it" count with it.
        events = "nodes-changed, keys-changed, users-changed"
        toast = console.offer_summary(
            offer.node, offer.transport, effect=offer.effect
        )
    else:
        # Withdrawing fires two as well. What it does NOT take away is a MINTED
        # CREDENTIAL — that stays minted, which is why the Keys screen is left alone —
        # but the Users table's own columns are derived from ``serving_transports``,
        # which counts only ENABLED rows, so both of them move the moment this commits.
        events = "nodes-changed, users-changed"
        # Asked AFTER the flag moved, because the sentence is about what is true now:
        # withdrawing the node's last enabled row leaves the apply it would otherwise
        # send the operator to with nothing to push — M18.1's review.
        toast = console.withdrawal_summary(
            offer.node,
            offer.transport,
            nothing_left_enabled=await console.nothing_left_enabled_on(
                session, offer.node_id
            ),
        )
    return _mutation(
        request,
        toast=toast,
        keeping=offer.node,
        events=events,
    )


@router.get("/transports/{node_transport_id}/remove", response_class=HTMLResponse)
async def remove_transport_dialog(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """The confirmation for the one destructive action on this row — M15.2.

    Its own dialog rather than a second button on the withdraw one: UI-PATTERNS §3 asks
    a destructive action to state its blast radius, and these two have different ones.
    The subject is ``console.offer_row``, so the title names the row the way every other
    screen does — qualified by the config name where a node runs two instances of one
    transport, which is the only thing telling them apart.
    """
    return TEMPLATES.TemplateResponse(
        request,
        "panel/remove_transport_dialog.html",
        {"offer": await console.offer_row(session, node_transport_id)},
    )


@router.post("/transports/{node_transport_id}/remove", response_class=HTMLResponse)
async def remove_transport(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Delete one transport from a node, with the material minted under it — M15.2.

    The row is read BEFORE the service runs, which is not the ordering the neighbouring
    withdraw route merely happens to use: after this commits there is no row to project,
    so the toast's subject has to have been taken while it existed.

    A toast rather than a banner, like every other deliberate act that succeeded. What it
    leaves behind — a host still serving what this panel no longer knows about — is in
    the sentence, and the confirmation said it before they pressed.
    """
    offer = await console.offer_row(session, node_transport_id)
    try:
        await nodes.remove_transport(session, node_transport_id=node_transport_id)
    except DomainError as exc:
        # Nothing was changed and the operator is on the screen this is about, so it is
        # shown rather than raised. The one thing this refuses is a hop end, and the
        # console answers that in its own words: the service's sentence ends by naming a
        # raw API path, which is the opposite of what this panel promises. Anything else
        # it ever refuses keeps the service's words. Same SPLIT as ``_set_offered``, and
        # deliberately not the same plumbing: the service's sentence is handed over raw,
        # because ``_mutation`` translates it already and does so with ``keeping``, where
        # pre-translating it — as the neighbour does — runs the rule once over a sentence
        # with the node's name unprotected. One translation, not two. Do not align this
        # backwards.
        return _mutation(
            request,
            banner=console.REMOVE_HOP_END if not offer.for_users else exc.message,
            keeping=offer.node,
            events="nodes-changed",
        )
    return _mutation(
        request,
        # Asked after the delete, on the node the deleted row was on — which is why
        # ``offer`` carries a node id and not only the operator's name for it.
        toast=console.removal_summary(
            offer.node,
            offer.transport,
            nothing_left_enabled=await console.nothing_left_enabled_on(
                session, offer.node_id
            ),
        ),
        keeping=offer.node,
        # Three, because a row leaving takes three collections with it: the node's chips,
        # the Keys screen's row for it, and the Users table's counts, which are derived
        # from ``serving_transports``.
        events="nodes-changed, keys-changed, users-changed",
    )


@router.get("/nodes/{node_id}/transports", response_class=HTMLResponse)
async def node_transports_dialog(
    node_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """What this node offers, and the form that adds one more.

    Two things in one dialog on purpose, and it is the one dialog in this console that
    holds both a list and a creation form: they are a single subject — which protocols
    this node hands to a user — and the operator reading the list is almost always about
    to act on it. Splitting them would put the same node's answer behind two buttons in
    one row's actions cell.

    ``GET`` and ``POST`` of this path are two different jobs and that is not a collision:
    the POST is the enable route further down, which this dialog's form submits to.
    """
    return TEMPLATES.TemplateResponse(
        request, "panel/node_transports_dialog.html", await _enable_form(session, node_id)
    )


def _enable_tuning(installed: list[str]) -> dict[str, tuple]:
    """Both enable forms expose only the registry's operator-supplied fields."""
    return {
        name: _in_the_pages_words(transports.operator_tuning(name))
        for name in installed
    }


@router.get("/transports/new", response_class=HTMLResponse)
async def transport_picker(
    request: Request,
    node_id: str = "",
    session: AsyncSession = Depends(session_dependency),
):
    return await _placement_dialog(request, session, node_id)


async def _placement_dialog(
    request: Request, session: AsyncSession, node_id: str, *,
    values: dict | None = None, errors: dict | None = None, failure: str | None = None,
) -> Response:
    """One placement choice, including after refusal. No fleet-specific defaults."""
    choices = await listener_effects.placements(session)
    if node_id and node_id not in choices:
        errors = {**(errors or {}), "node_id": "Choose a node that is still available."}
    installed = transports.offerable_transports()
    # The operator can change node in place. A floor computed for the initial
    # selection would go stale, so leave sizing to the selected node's validator.
    pools = {
        name: transports.TuningField(addresses.POOL_BOX, "", console.POOL_BOX_HINT, None)
        for name in installed if addresses.spec_for(name) is not None
    }
    return TEMPLATES.TemplateResponse(
        request, "panel/enable_transport_dialog.html",
        {
            "choices": choices, "node_id": node_id, "tuning": _enable_tuning(installed),
            "delivery": console.delivery_notes(installed),
            "port_field": transports.PORT_FIELD, "pools": pools,
            "unavailable": [row for row in console.transport_rows() if row.name not in installed],
            "values": values or {}, "errors": errors or {}, "failure": failure,
        },
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT if errors or failure else 200,
    )


async def _enable_form(
    session: AsyncSession,
    node_id: str,
    values: dict | None = None,
    errors: dict | None = None,
    *,
    failure: str | None = None,
) -> dict:
    """What the transports dialog needs, in one place so first paint and refusal agree.

    ``tuning`` is per transport and comes from ``services/transports.py``, which reads
    every box out of the transport's own model — so this dialog names no protocol, no
    field and no port, exactly as the establish-hop dialog does not. The list of
    protocols it may offer is the image's own answer (``offerable_transports``) and
    nothing else is subtracted from it.

    WHAT THAT ANSWER NOW SUBTRACTS is a transport the registry declares retired — M20,
    on the owner's instruction after one was measured twice on a live node completing a
    handshake and carrying no traffic. The subtraction is in the service, asked of the
    declaration and never of a name, so retiring a future transport empties its group out
    of this dialog with no edit here and none in its template.

    IT USED TO SUBTRACT what the node already ran, on the reasoning that the form should
    not present an action whose only outcome is a refusal. That reasoning went with the
    rule it was built on: since M15 a node may carry two instances of one transport —
    the runbook asks for exactly that, a user-facing AmneziaWG and a hop over
    AmneziaWG on one box — and the subtraction counted hop ends too, so hop-then-users
    was impossible from the only surface an operator has while users-then-hop worked.
    A filter cannot answer "is a second one legal here" without repeating the port rule,
    which is ``services.placement``'s single answer; so it does not try, and a genuine
    collision arrives as a refusal on this dialog with the port named.

    NO BOX CAN EXIST FOR KEY MATERIAL and that is structural: ``operator_tuning`` is
    built from ``supplied_params``, which subtracts everything the transport declares as
    material and every public counterpart of one. Enabling is the moment material is
    MINTED, which is exactly why the form it is minted from may not ask for any.

    ``supplied_params`` AND NOT ``operator_params`` SINCE M23, so a parameter the
    transport defaults finally has a box here — the route has always read one, and no
    form drew it. The subtraction above is the same either way; only the ``is_required``
    filter went, which is why this dialog's one rule is untouched.
    """
    node = await nodes.get_node(session, node_id)
    offers = await console.offers_on(session, node_id)
    installed = list(transports.offerable_transports())
    return {
        "node": node,
        "offers": offers,
        "transports": installed,
        "tuning": _enable_tuning(installed),
        # ONE MORE BOX, and only for the transports that declare each person needs an
        # address of their own — M17. Keyed by transport so the template renders it in
        # that group and nowhere else, and composed in ``services/console.py`` so the
        # number in its placeholder is not a literal in markup. It is deliberately NOT in
        # ``tuning`` above: that list is the transport's own required parameters, and the
        # pool size is a column on the node-transport record rather than anything the
        # transport declares or validates.
        "pools": await console.pool_boxes(session, installed, node_id=node.id),
        # WHAT ENABLING THIS ONE DOES, per transport — M20's acceptance, round 2. Keyed
        # like ``pools`` above and printed inside the group, because the dialog's footer
        # said it once for every protocol on it and a config-file transport is in nobody's
        # link: the one sentence on this screen that is read while the operator is
        # deciding was the one making a promise the product does not keep. Composed in
        # ``services/console.py`` from ``subscription_expressible``, so this file and its
        # template still know one protocol from another only as data.
        "enabling": console.enabling_notes(installed, private=node.owner_user_id is not None),
        "values": values or {},
        "errors": errors or {},
        # A refusal about the request rather than about one box — a transport this image
        # cannot deliver, a port this node already binds, a node that is gone. Shown
        # inside the dialog because that is where the operator is.
        "failure": failure,
        # …and the pointer to a refusal that IS about a box, because this dialog is
        # taller than the window and comes back from a 422 at the top of itself, with the
        # pool box last — M17.2's acceptance. Composed here rather than in the template so
        # the count agrees with the list and the group prefix is stripped once.
        "refused": console.refused_under_boxes(sorted(errors)) if errors else None,
    }


async def _refuse_enable(
    request: Request,
    session: AsyncSession,
    node_id: str,
    *,
    values: dict,
    errors: dict | None = None,
    failure: str | None = None,
) -> Response:
    """The transports dialog again, at 422, with what was typed still in it.

    Every caller of this has already established that htmx asked: a caller that did not
    has nowhere to render a field error and gets the error envelope instead.
    """
    if "node_id" not in request.path_params:
        return await _placement_dialog(
            request, session, node_id, values=values, errors=errors, failure=failure
        )
    return TEMPLATES.TemplateResponse(
        request,
        "panel/node_transports_dialog.html",
        await _enable_form(session, node_id, values=values, errors=errors, failure=failure),
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


def _on_its_boxes(exc: ParamsRefused, transport_name: str, boxes: set[str]) -> dict:
    """One transport's per-field refusal, on the boxes this dialog rendered for it.

    Every decision is ``_refused_parameters``' — which sentence may be printed at all
    (an allow-list: only a complaint located at exactly one of this form's boxes, since
    a box holds a value the operator typed), and what is said in place of one that may
    not be. What this adds is the group prefix and nothing else: the dialog renders a set
    of boxes per transport and names each one for its own group, so an error keyed by a
    bare field name would land nowhere. No message is read here.
    """
    sorted_out = _refused_parameters(exc, boxes)
    return {
        "errors": {
            f"{transport_name}-{field}": message
            for field, message in sorted_out["errors"].items()
        },
        "failure": sorted_out["failure"],
    }


@router.get("/nodes/{node_id}/resolver", response_class=HTMLResponse)
async def node_resolver_dialog(
    node_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Where this node's lookups go through its hop — the one edit a node record admits."""
    return TEMPLATES.TemplateResponse(
        request,
        "panel/node_resolver_dialog.html",
        {"node": await nodes.get_node(session, node_id), "values": {}, "errors": {}},
    )


@router.post("/nodes/{node_id}/resolver", response_class=HTMLResponse)
async def set_node_resolver(
    node_id: str,
    request: Request,
    resolver: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    """Set a node's resolver from the console — M16, after the node was registered.

    It exists because a node that dials a hop does not render without one and the upgrade
    that added the field gave every existing node none: without it, the field's own entry
    node could not be applied again, nor reached by a revocation. Everything else on a
    node record stays fixed, and a new host is still a new node.

    Both refusals land under the one box at 422 — an empty box, and a value ``edge`` would
    never render — with what was typed kept, because an address is not a secret.
    """
    node = await nodes.get_node(session, node_id)
    typed = {"resolver": resolver.strip()}
    if not typed["resolver"]:
        return _refuse_resolver(
            request, node, values=typed, errors={"resolver": console.RESOLVER_REQUIRED}
        )
    try:
        node = await nodes.set_resolver(
            session, node_id=node_id, resolver=typed["resolver"]
        )
    except DomainError as exc:
        return _refuse_resolver(
            request,
            node,
            values=typed,
            errors={"resolver": wording.for_the_page(exc.message)},
        )
    return _mutation(
        request,
        toast=console.resolver_set(node.name),
        keeping=node.name,
        events="nodes-changed",
    )


def _refuse_resolver(
    request: Request, node, *, values: dict, errors: dict
) -> Response:
    """The resolver dialog again, at 422, with the message under the box it is about."""
    return TEMPLATES.TemplateResponse(
        request,
        "panel/node_resolver_dialog.html",
        {"node": node, "values": values, "errors": errors},
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


@router.get("/nodes/{node_id}/ssh-key", response_class=HTMLResponse)
async def node_ssh_key_dialog(
    node_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Give this node the key `control` reaches it with — M23.

    The second edit a node record admits, and it exists because the add-node dialog
    invites a node without a key (*"Optional now"*) while nothing could supply one
    afterwards: the real-host walk found every candidate route 404ing, leaving such a
    node unappliable and unreachable by a revocation for good.

    ``has_key`` and never the key. Whether one is stored is a fact the operator needs —
    it decides whether this dialog is supplying or replacing — and the value itself is
    the one credential in this system that reaches every host in the fleet.
    """
    return TEMPLATES.TemplateResponse(
        request,
        "panel/node_ssh_key_dialog.html",
        await node_editor.ssh_key_form(session, node_id, request.app.state.settings),
    )


@router.post("/nodes/{node_id}/ssh-key", response_class=HTMLResponse)
async def set_node_ssh_key(
    node_id: str,
    request: Request,
    ssh_private_key: str = Form(""),
    review: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    """Store the pasted key, or say why it cannot be read — M23.

    NOTHING TYPED COMES BACK. Every other refusal in this console re-fills the boxes it
    refused, and this one may not: putting a submitted private key back into the markup
    would make the panel a place key material appears, which is the rule the add-node
    dialog states for the same box. The refusal quotes no part of what was pasted either
    — ``SSH_KEY_UNUSABLE`` is a sentence about the shape of a key and never about this
    one.
    """
    settings = request.app.state.settings
    try:
        node = await node_editor.replace_ssh_key(
            session, node_id, settings, review, ssh_private_key
        )
    except DomainError as exc:
        form = await node_editor.ssh_key_form(session, node_id, settings)
        form["errors"]["ssh_private_key"] = wording.for_the_page(exc.message)
        return TEMPLATES.TemplateResponse(
            request, "panel/node_ssh_key_dialog.html", form,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return _mutation(
        request,
        toast=console.ssh_key_set(node.name),
        keeping=node.name,
        events="nodes-changed",
    )


@router.get("/nodes/{node_id}/state", response_class=HTMLResponse)
async def node_state_dialog(
    node_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Where this node may go from where it is, and what each of those does to a link."""
    return TEMPLATES.TemplateResponse(
        request,
        "panel/node_state_dialog.html",
        await _state_form(session, await nodes.get_node(session, node_id)),
    )


async def _state_form(
    session: AsyncSession, node, values: dict | None = None, errors: dict | None = None
) -> dict:
    """What the state dialog needs, in one place so first paint and refusal agree.

    ``choices`` is ``NodeState.allowed_from`` projected through ``services/console.py``,
    never restated here: a dialog offering a transition the service refuses is a button
    whose only outcome is a 409. ``retired`` is absent from a retired node's list for the
    reason the state machine gives — bringing back a record whose host is gone puts an
    address that may now belong to a stranger into every user's subscription.

    ASYNC SINCE M17.2, because one more transition can now be refused for a reason the
    state machine knows nothing about: a node that starts serving gives every active user
    an address on each transport it offers, and a pool too small to hold them refuses the
    move. ``state_choices`` measures that against the node's own enabled rows, which is a
    query, and withholds the serving option with the pool named instead of offering a
    control whose outcome is already known.
    """
    return {
        "node": node,
        "choices": await console.state_choices(session, node),
        "values": values or {},
        "errors": errors or {},
        # Passed in rather than written into the markup, for the reason M9 gives about a
        # port: a number a template carries is a number nobody finds when it changes. The
        # hint says it because the box no longer clips silently — see the dialog.
        "detail_limit": nodes.STATE_DETAIL_MAX_LENGTH,
    }


@router.post("/nodes/{node_id}/state", response_class=HTMLResponse)
async def set_node_state(
    node_id: str,
    request: Request,
    state: str = Form(""),
    detail: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    """Move a node between states from the console — charter criterion 2.

    ``GET`` and ``POST`` of this path are two different jobs and that is not a collision:
    the GET above renders the dialog, this answers what it was submitted with. The name
    was ``/set-state`` until M9.6, only because the pre-redesign page drove the short one
    with htmx and so could not be told apart from the console by a header.

    Both refusals land on the ``state`` control at 422 rather than becoming a banner, and
    both are about that control: an unknown word, or a transition this node may not make.
    The second is only reachable from a dialog opened before somebody else moved the node
    — which is exactly when the operator needs to see the current answer, and re-rendering
    the dialog is what gives them one.
    """
    typed = {"state": state, "detail": detail}
    if not state:
        return await _refuse_state(
            request, session, node_id, values=typed, errors={"state": NO_STATE_CHOSEN}
        )
    try:
        wanted = NodeState(state)
    except ValueError:
        # An unknown word, before the service ever sees it. The message names no value:
        # this one came from a form, and the states themselves are on screen already.
        return await _refuse_state(
            request, session, node_id, values=typed, errors={"state": NO_SUCH_STATE}
        )

    # The one refusal on this route that is about the OTHER control, which is the whole
    # reason it is asked here — M23, round 12. The service refuses this too, for every
    # caller and in the same words; what the panel adds is nothing but WHICH BOX the
    # sentence lands under, because ``_refuse_state`` puts a service refusal under
    # ``state`` and this one is not about the state at all. The limit and the sentence
    # are both read from ``services/nodes.py``: repeating either here is how a box comes
    # to disagree with the layer that actually enforces it (``_refused_field``).
    if len(detail) > nodes.STATE_DETAIL_MAX_LENGTH:
        return await _refuse_state(
            request,
            session,
            node_id,
            values=typed,
            errors={"detail": nodes.STATE_DETAIL_TOO_LONG},
        )

    try:
        moved = await nodes.set_node_state(
            session, node_id=node_id, state=wanted, detail=detail or None
        )
    except DomainError as exc:
        return await _refuse_state(
            request,
            session,
            node_id,
            values=typed,
            errors={"state": wording.for_the_page(exc.message)},
        )

    return _mutation(
        request,
        toast=f"{moved.name} is now {moved.state}",
        keeping=moved.name,
        # Both, and the second is not decoration: a node becoming serving hands every
        # active user a credential on it, which is what criterion 2 rests on and what
        # the Users table's own column counts.
        events="nodes-changed, users-changed",
    )


# The two answers to a state that cannot be acted on, both landing on the one control
# they are about. Neither echoes what arrived: it came from a form, and the dialog behind
# this answer already lists the states this node may actually move to.
NO_STATE_CHOSEN = "required — choose the state to move this node into"
NO_SUCH_STATE = "that is not a state this node can be moved into"


async def _refuse_state(
    request: Request, session: AsyncSession, node_id: str, *, values: dict, errors: dict
) -> Response:
    """The state dialog again, at 422, with the message under the control it is about.

    IT RE-READS THE NODE, like ``_refuse_enable`` and ``_refuse_params`` do, and that is
    required rather than symmetrical — M17. Since this milestone, moving a node to
    serving grants every active user inside the same transaction, and a pool with no
    room refuses by ROLLING BACK (``users.grant_everywhere``). A rollback expires every
    object in the session's identity map whatever ``expire_on_commit`` says, so a ``Node``
    this route had fetched before the call is a husk afterwards: reading ``node.state``
    to compose this dialog would emit a SELECT from a plain frame on an async session —
    ``MissingGreenlet``, which is not a ``DomainError``, so it escapes as a 500 and the
    console swaps nothing at all. The operator would watch the spinner stop and never see
    the refusal. Re-reading inside the answer is what makes every refusal on this route
    renderable, whatever the service did to the session on its way out.
    """
    return TEMPLATES.TemplateResponse(
        request,
        "panel/node_state_dialog.html",
        await _state_form(
            session,
            await nodes.get_node(session, node_id),
            values=values,
            errors=errors,
        ),
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


# --- Hops (M9.2) -------------------------------------------------------------

# The two ends of a hop, in the order the topology forces: the entry is the node
# users dial and the one that DIALS OUT, because a node behind a Russian carrier NAT
# cannot be dialled. ``prefix`` is what each end's parameters are named with in the
# form, and it is the same prefix ``create_hop`` below has always stripped — declared
# once here so the dialog that writes it and the route that reads it cannot drift.
#
# ``purpose`` is the same end in the vocabulary ``services/relay.py`` speaks, so a
# refusal that names one end can be put back on that end's boxes. One table, so the two
# mappings cannot disagree about which end is which.
HOP_SIDES = (
    {
        "prefix": "entry",
        "label": "entry end",
        "note": "the node users dial",
        "purpose": TransportPurpose.RELAY_ENTRY,
    },
    {
        "prefix": "leaf",
        "label": "leaf end",
        "note": "the node traffic leaves from",
        "purpose": TransportPurpose.RELAY_LEAF,
    },
)

@router.get("/hops", response_class=HTMLResponse)
async def hops_screen(
    request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Hops — the tunnel a node's traffic leaves through, and where it comes out."""
    return _screen(
        request,
        screen="panel/screens/hops.html",
        current="hops",
        title="Hops",
        subtitle=(
            "which node a user's traffic arrives at, and which node it leaves from"
        ),
        context={"hops": await console.hop_rows(session)},
    )


@router.get("/hops/table", response_class=HTMLResponse)
async def hops_table(
    request: Request, session: AsyncSession = Depends(session_dependency)
):
    """The hops table on its own, for the refresh after a mutation."""
    return TEMPLATES.TemplateResponse(
        request, "panel/hops_table.html", {"hops": await console.hop_rows(session)}
    )


@router.get("/hops/new", response_class=HTMLResponse)
async def establish_hop_dialog(
    request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Resolve a connector drop against the current fleet before opening a dialog."""
    entry = request.query_params.get("entry_node_id")
    leaf = request.query_params.get("leaf_node_id")
    if entry and leaf:
        for hop in await console.hop_rows(session):
            if (hop.entry_id, hop.leaf_id) == (entry, leaf):
                return await edit_hop_dialog(hop.id, request, session)

    form = await _hop_form(session)
    if len(form["transports"]) == 1:
        form["values"]["transport_name"] = form["transports"][0]
    available = {node.id for node in form["nodes"]}
    if entry in available:
        form["values"]["entry_node_id"] = entry
        if leaf in available and leaf != entry:
            form["values"]["leaf_node_id"] = leaf
    return TEMPLATES.TemplateResponse(request, "panel/establish_hop_dialog.html", form)


def _in_the_pages_words(boxes: tuple) -> tuple:
    """Every box's hint in the words the operator reads, not the code's.

    A box's hint is the FIELD'S OWN ``description``, written in the transport's package
    and rendered straight onto a console dialog — which makes it a server-composed
    sentence a console template renders, and every one of those comes through
    ``wording.for_the_page``. It was the one that did not, and it went unnoticed while
    no shipped transport's description used the word the panel refuses (M17 widened
    ``peer_tunnel_address``'s description, and three dialogs started saying it at once).
    M29 made the two vocabularies one, so the hint no longer has a word to lose here —
    but a hint is still page copy composed in another package, and the refusals'
    directions still cross this seam, so it keeps coming through.

    Applied here rather than in ``services/transports.py`` for the reason ``wording``'s
    own header gives: a description is written for any caller, and page copy is settled
    at the moment the sentence becomes page copy. It is the hint and never the NAME: a
    box is labelled with the field the transport declared, and renaming that would be
    renaming a parameter the operator may have to type.
    """
    return tuple(
        dataclasses.replace(box, hint=wording.for_the_page(box.hint)) for box in boxes
    )


def _minted_for_both_ends(installed: list[str]) -> dict[str, str]:
    """The boxes this dialog opens with already answered, keyed as the form keys them.

    ONE draw per transport, written into EVERY side — which is the whole point: the
    parameters this covers are the ones that mean nothing unless the two ends agree, and
    a value drawn twice would be two ends that do not. ``HOP_SIDES`` is where the ends
    are named, so adding a third would carry the same value without an edit here.

    Every hop-capable transport is drawn for, not only the one on screen, because the
    dialog renders a group per transport and the operator picks afterwards. Two
    transports declaring a parameter of the same name would share one value in this
    mapping — the form has always keyed its boxes by side and field name rather than by
    transport, and only the chosen transport's fields are read on submit, so the sharing
    reaches nothing. It is noted because the day a second hop-capable transport ships is
    the day somebody reads this and wonders.
    """
    minted = {}
    for name in installed:
        for field, value in transports.minted_hop_values(name).items():
            for side in HOP_SIDES:
                minted[f"{side['prefix']}-{field}"] = value
    return minted


async def _hop_form(
    session: AsyncSession,
    values: dict | None = None,
    errors: dict | None = None,
    *,
    failure: str | None = None,
) -> dict:
    """What the establish-hop dialog needs, in one place so first paint and refusal
    agree.

    ``tuning`` is per transport and comes from ``services/transports.py``, which reads
    it out of the transport's own declaration. That is M9's "no template names a
    transport, a country, an address or a port" made structural rather than checked:
    this dialog has twenty-two boxes and not one of them has a value written into the
    markup.

    ``hop_transports`` subtracts a retired transport too, since M20, so this dialog needs
    no edit when one is retired — including a hop-capable one, which this image does not
    ship today.

    Everything the operator typed comes back on a refusal, all of it — unlike the
    add-node dialog, which drops the private key. There is no key in this form to drop:
    a hop's material is minted at both ends and the value the two must share is minted
    once for both, so the panel never asks for one.

    AND SOME OF THE BOXES ARRIVE FILLED IN — M26's second acceptance walk, which ran out
    of action budget inside this dialog. A parameter the transport declares both ends
    must carry IDENTICALLY is one the operator was being asked to type into two boxes by
    hand, with ``edge.relay`` refusing the pair if a digit differed. It is drawn once per
    hop instead and written into both ends. Only on FIRST PAINT: a refusal re-renders
    whatever was submitted, because replacing the operator's own numbers while telling
    them one of their boxes is wrong is the shape of a form nobody trusts.
    """
    installed = transports.hop_transports()
    fleet = [node for node in await nodes.list_nodes(session) if node.state != NodeState.RETIRED]
    return {
        "port_field": transports.PORT_FIELD,
        "nodes": fleet,
        "listener_templates": console.listener_templates(fleet),
        "transports": installed,
        "tcp_names": {name for name in installed if transports.tcp_hop(name)},
        "tuning": {
            name: _in_the_pages_words(transports.hop_tuning(name)) for name in installed
        },
        "sides": HOP_SIDES,
        "values": {
            **_minted_for_both_ends(installed),
            "transport_name": transports.preferred_new_hop(installed),
        }
        if values is None else values,
        "errors": errors or {},
        # A refusal the transport or the hop renderer composed, about the pair rather
        # than about one box. Shown inside the dialog because that is where the
        # operator is, and app.js clears it on the next attempt.
        "failure": failure,
        # A refusal is worthless behind a closed disclosure: the operator would read
        # "11 parameters per end" and no message at all. Open it for a refusal that
        # landed on a tuning box, and for one about the PAIR as well — everything the
        # hop renderer refuses is a disagreement between two values that are in there.
        "open_tuning": failure is not None or any("-" in key for key in (errors or {})),
    }


@router.post("/hops", response_class=HTMLResponse)
async def establish_hop(
    request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Establish both ends of an entry→leaf tunnel from the console's dialog.

    ``/hops/establish`` until M9.6, only because the pre-redesign page owned
    ``POST /panel/hops`` and asked for it with htmx too — so unlike the add-node form
    the two could not be told apart by a header.

    Each end's parameters arrive prefixed, the prefix is stripped, and below that line
    this function names no field of any protocol. The fields are also
    FILTERED to the chosen transport's own list before they are parsed — the dialog
    renders a group per hop-capable transport and only hides the ones not chosen, so
    without the filter a second transport's boxes would arrive and be refused by a
    model that forbids extras.
    """
    form = await request.form()
    typed = {key: str(value).strip() for key, value in form.multi_items()}
    confirmation = typed.pop("confirmation", None)
    if typed.pop("revise", "") == "yes":
        return TEMPLATES.TemplateResponse(
            request, "panel/establish_hop_dialog.html", await _hop_form(session, values=typed)
        )
    transport_name = typed.get("transport_name", "")

    # A hop over a transport this panel has stopped offering — M20, and the same answer
    # the enable route gives, in the same words, because it is the same refusal about the
    # same submission. UNREACHABLE TODAY: no transport this image ships is both
    # hop-capable and retired. It is written now because ``hop_transports`` already
    # subtracts one, so this dialog draws no group of boxes for it — and without this
    # line the submission would fall through with an empty ``tuning``, reach the hop
    # renderer with no parameters at all, and come back as ``_on_their_boxes``'s homeless
    # fallback: a per-field complaint about boxes nobody drew, instead of the one fact
    # the operator needs. A refusal that has to be REMEMBERED when the next transport is
    # retired is one that will not be, which is what ``hop_transports`` says about its
    # own filter.
    #
    # Before the required-field check below, and deliberately: the name is the reason
    # this submission cannot proceed, so filling in the two node boxes first would be a
    # round trip that ends in this sentence anyway. An empty ``transport_name`` is in no
    # retirement and falls through to that check like any other missing answer.
    retired = transports.retired_transports()
    if transport_name in retired:
        return await _refuse_hop(
            request,
            session,
            values=typed,
            failure=transports.NO_LONGER_OFFERED.format(
                name=transport_name, reason=retired[transport_name]
            ),
        )

    errors: dict[str, str] = {}
    for question in ("entry_node_id", "leaf_node_id", "transport_name"):
        if not typed.get(question):
            errors[question] = "required — a hop cannot be established without it"

    tuning = (
        transports.hop_tuning(transport_name)
        if transport_name in transports.hop_transports()
        else ()
    )
    tcp = transport_name in transports.hop_transports() and transports.tcp_hop(transport_name)
    for side in HOP_SIDES:
        if tcp and side["prefix"] == "entry":
            continue
        for parameter in tuning:
            field = f"{side['prefix']}-{parameter.name}"
            if tcp:
                field = f"{transport_name}-{field}"
            if parameter.required and not typed.get(field):
                errors[field] = NO_DEFAULT

    port = typed.get("listener_port", "")
    if port and (not port.isascii() or not port.isdecimal() or len(port) > 5
                 or not 1 <= int(port) <= 65535):
        return await _refuse_hop(request, session, values=typed,
                                 failure="Choose a listener port between 1 and 65535.")
    if errors:
        return await _refuse_hop(request, session, values=typed, errors=errors)

    def supplied(prefix: str) -> dict:
        return transports.parse_form(
            transport_name,
            (
                (parameter.name, typed.get(f"{prefix}-{parameter.name}", ""))
                for parameter in tuning
            ),
        )

    try:
        result = await hop_editor.connect(
            session, request.app.state.settings, typed, confirmation,
            entry_node_id=typed.get("entry_node_id", ""),
            leaf_node_id=typed.get("leaf_node_id", ""),
            transport_name=transport_name,
            dedicated=typed.get("dedicated") == "yes",
            template_id=typed.get("template_id") or None,
            listener_port=int(port) if port else None,
            entry_params={} if tcp else supplied("entry"),
            leaf_params=supplied(f"{transport_name}-leaf" if tcp else "leaf"),
        )
    except HopEndRefused as exc:
        # The transport refused one end's parameters, field by field, and this form has
        # a box for each of them — so each complaint goes under the box it is about,
        # exactly like an empty one. Flattened into a sentence at the top it would send
        # the operator scrolling twenty-four boxes hunting for the parameter the prose
        # names, mid-rotation, which is the moment this dialog exists for.
        return await _refuse_hop(
            request, session, values=typed, **_on_their_boxes(exc, tuning)
        )
    except DomainError as exc:
        # Everything else a hop refuses is about the PAIR — two ends on different tunnel
        # networks, a node that is its own exit, a transport that cannot cross the
        # border. There is no one box to put those under, so they are stated once, above
        # the form, beside what the operator typed.
        return await _refuse_hop(
            request, session, values=typed, failure=wording.for_the_page(exc.message)
        )

    if isinstance(result, dict):
        return TEMPLATES.TemplateResponse(request, "panel/hop_review.html", result)
    return _hop_saved(request, result, "hop establishing — apply both nodes to bring it up")


def _hop_saved(request: Request, entry_id: str, toast: str) -> Response:
    """Keep normal mutation feedback and refresh the exact committed leg."""
    key = f"hop-{entry_id}"
    events = {"hops-changed": {}, "nodes-changed": {"inspect": key}}
    response = _mutation(request, toast=toast, events=json.dumps(events))
    response.headers["HX-Push-Url"] = f"/panel/?inspect={key}"
    return response


def _on_their_boxes(exc: HopEndRefused, tuning: tuple) -> dict:
    """One end's per-field refusal, sorted into the boxes that can show it.

    A parameter with a box on this form gets the message under it. Anything else — a
    complaint about a field this dialog does not render, or one Pydantic located
    somewhere other than a top-level field — falls back to the sentence above the form,
    because a message addressed to a box that does not exist is a message nobody reads.
    That fallback is the whole reason this is a function: it is the case that cannot be
    seen while it works.
    """
    prefix = next(
        side["prefix"] for side in HOP_SIDES if side["purpose"] == exc.purpose
    )
    boxes = {parameter.name for parameter in tuning}
    errors = {
        f"{prefix}-{field}": wording.for_the_page(message)
        for field, message in exc.fields.items()
        if field in boxes
    }
    homeless = [
        f"{field}: {message}"
        for field, message in exc.fields.items()
        if field not in boxes
    ]
    return {
        "errors": errors,
        "failure": (
            wording.for_the_page(
                f"the {prefix} end was refused — {'; '.join(homeless)}"
            )
            if homeless
            else None
        ),
    }


async def _refuse_hop(
    request: Request,
    session: AsyncSession,
    *,
    values: dict,
    errors: dict | None = None,
    failure: str | None = None,
) -> Response:
    """The establish-hop dialog again, at 422, with what was typed still in it."""
    # Listener validation can fail after flushing both ends. Reload only persisted choices.
    await session.rollback()
    return TEMPLATES.TemplateResponse(
        request,
        "panel/establish_hop_dialog.html",
        await _hop_form(session, values=values, errors=errors, failure=failure),
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


@router.get("/hops/{hop_id}/edit", response_class=HTMLResponse)
async def edit_hop_dialog(
    hop_id: str, request: Request, session: AsyncSession = Depends(session_dependency),
):
    return TEMPLATES.TemplateResponse(
        request, "panel/edit_hop_dialog.html", await hop_editor.editor(session, hop_id)
    )


@router.post("/hops/{hop_id}/edit", response_class=HTMLResponse)
async def edit_hop(
    hop_id: str, request: Request, session: AsyncSession = Depends(session_dependency),
):
    form = await request.form()
    values = {key: str(value).strip() for key, value in form.multi_items()}
    confirmation = values.pop("confirmation", None)
    revise = values.pop("revise", "") == "yes"
    failure = None
    if not revise:
        try:
            review = await hop_editor.change_draft(
                session, request.app.state.settings, hop_id, values, confirmation,
            )
        except DomainError as exc:
            await session.rollback()
            failure = wording.for_the_page(exc.message)
        else:
            if review:
                return TEMPLATES.TemplateResponse(request, "panel/hop_review.html", review)
            return _hop_saved(request, hop_id, "hop saved — apply both nodes to bring it up")
    try:
        context = await hop_editor.editor(session, hop_id)
    except DomainError:
        return _mutation(request, banner=hop_editor.STALE, events="hops-changed, nodes-changed",
                         status_code=422)
    return TEMPLATES.TemplateResponse(
        request, "panel/edit_hop_dialog.html",
        {**context, "port": values.get("port"), "selected_leaf": values.get("leaf_node_id"),
         "failure": failure},
        status_code=422 if failure else 200,
    )


@router.get("/hops/{node_transport_id}/dissolve", response_class=HTMLResponse)
async def tear_down_hop_dialog(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """The confirmation. UI-PATTERNS §3: destructive actions confirm in a dialog."""
    return TEMPLATES.TemplateResponse(
        request,
        "panel/tear_down_hop_dialog.html",
        {"hop": await console.hop_row(session, node_transport_id)},
    )


@router.post("/hops/{node_transport_id}/dissolve", response_class=HTMLResponse)
async def tear_down_hop(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Remove both ends of a hop from the console, and say what is left to do.

    ``/tear-down`` until M9.6, for the same reason ``establish_hop`` above had a longer
    name: ``/dissolve`` belonged to the pre-redesign page, which drove it with htmx.
    ``GET`` and ``POST`` of this path are the confirmation and the act.

    A toast and not a banner: tearing a hop down is the operator's own deliberate act
    and it succeeded. What it leaves behind — two nodes still holding a tunnel to an
    exit that is gone — is in the sentence, and the row it names is gone from the table
    behind it.
    """
    try:
        affected = await relay.dissolve_hop(session, node_transport_id=node_transport_id)
    except DomainError as exc:
        # Shown, not raised: a hop that could not be torn down is a fault the operator
        # has to still be able to read while they act on it.
        return _mutation(request, banner=wording.for_the_page(exc.message))
    return _mutation(
        request,
        toast=console.tear_down_summary(await console.applicable_hosts(session, affected)),
        events="hops-changed, nodes-changed",
    )


# --- Transports (M9.3) -------------------------------------------------------

@router.post("/transports/{node_transport_id}/device-bypass", response_class=HTMLResponse)
async def device_bypass(
    request: Request,
    node_transport_id: str,
    state: Literal["on", "off"] = Form(...),
    csrf_token: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    expected = _limit_form_token(request)
    if not csrf_token.isascii() or not secrets.compare_digest(expected, csrf_token):
        raise HTTPException(status_code=403, detail="Reopen Transports and try again.")
    row = await nodes.set_device_bypass(session, node_transport_id, enabled=state == "on")
    return _mutation(
        request, events="nodes-changed", keeping=row.node.name,
        toast=f"Device bypass {state} for {row.config_name} on {row.node.name}. "
        "Apply the node to update its delivery snapshot.",
    )


@router.get("/transports", response_class=HTMLResponse)
async def transports_screen(request: Request, session: AsyncSession = Depends(session_dependency)):
    """Listeners belong to the fleet. The protocol catalog belongs to the image."""
    return _screen(
        request,
        screen="panel/screens/transports.html",
        current="transports",
        title="Transports",
        subtitle="",
        context={
            "fleet": await topology.read(session), "transports": console.transport_rows(),
            "csrf_token": _limit_form_token(request),
            "device_switches": await nodes.device_switches(session),
            "restoring": await listener_effects.listeners(session, withdrawn_only=True),
        },
    )


# --- Keys & configs (M9.4) ---------------------------------------------------

# What a form with every box empty is answered with. Field-level would be wrong here
# and it is the one place in the console where it is: an empty box on this form is a
# meaningful answer — "keep this value" — so there is no single box to put the message
# under. It is the form as a whole that said nothing.
NOTHING_TYPED = (
    "nothing was typed, so there is nothing to replace — an empty box keeps the value "
    "that is already in place"
)


@router.get("/keys", response_class=HTMLResponse)
async def keys_screen(request: Request, session: AsyncSession = Depends(session_dependency)):
    """Keys & configs — what each node holds, and how to replace it.

    The screen the charter's "rotate anything that gets blocked, all from one admin
    panel" lands on, and the one screen in this console whose whole subject is material
    that may never be displayed. UI-PATTERNS §9 is therefore its layout rule rather than
    a detail of it: every cell that could have held a value holds a fingerprint or the
    rule instead, and both come from services/console.py already composed.
    """
    return _screen(
        request,
        screen="panel/screens/keys.html",
        current="keys",
        title="Keys & configs",
        subtitle=(
            "what each node holds, and how to replace it without anyone re-importing "
            "their link"
        ),
        context={"configurations": await console.configurations(session)},
    )


@router.get("/keys/table", response_class=HTMLResponse)
async def keys_table(request: Request, session: AsyncSession = Depends(session_dependency)):
    """The keys table on its own, for the refresh after a rotation."""
    return TEMPLATES.TemplateResponse(
        request, "panel/keys_table.html",
        {"configurations": await console.configurations(session)},
    )


@router.get("/keys/{node_transport_id}/rotate", response_class=HTMLResponse)
async def rotate_keys_dialog(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """The confirmation. UI-PATTERNS §3: a destructive action confirms in a dialog."""
    key = await console.key_row(session, node_transport_id)
    return TEMPLATES.TemplateResponse(
        request,
        "panel/rotate_keys_dialog.html",
        {
            "key": key,
            # Composed in services/console.py from the transport's own declaration, so
            # the dialog states it without knowing which protocol declared it.
            "shared_with_peer": (
                console.KEY_SHARED_WITH_PEER if key.shared_with_peer else None
            ),
            # The one sentence about what a hop-end push leaves behind, shared with the
            # replace dialog and with the answer both of them produce — see
            # console.HOP_PUSH_OUTCOME for why it is a constant and not prose.
            "hop_push_outcome": console.HOP_PUSH_OUTCOME,
        },
    )


@router.post("/keys/{node_transport_id}/rotate", response_class=HTMLResponse)
async def rotate_keys(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Re-mint this transport's material and push it — item 23, from the console.

    A half-done rotation is a BANNER, not a toast. Between the write and a successful
    push the database and the nodes disagree, and for a decoy that means the blocked
    value is still what the node is serving: that sentence has to survive the operator's
    next click rather than vanish after 2200ms.

    NODES, plural, on a hop end: this action re-keys both ends in one transaction and
    pushes two hosts, so the banner may be about a push that landed at one of them and
    left the tunnel down. ``console.rotation_summary`` is what says which.
    """
    key = await console.key_row(session, node_transport_id)
    try:
        outcome = await rotation.rotate_keys(session, node_transport_id=node_transport_id)
    except ParamsRefused as exc:
        # The transport refused what we just minted for it, and NONE of its sentences
        # may be printed here. Not because nothing in that mapping was ever typed — the
        # operator's own parameters are validated alongside the new material, so some of
        # it was — but because this answer is a confirmation dialog with NO BOXES: there
        # is nothing on screen for a message to belong to, and the mapping it complains
        # about was checked together with a private key minted three lines earlier, so a
        # complaint may be quoting material whichever field it names. An empty box set
        # is what says both. Latent rather than live today (no shipped validator quotes
        # its input), which is precisely why it is guarded rather than watched.
        #
        # The service has already struck every held value out of these sentences
        # (``relay.refused_fields``). That does not make an empty box set redundant:
        # there is still no box on this answer for a per-parameter message to land in.
        return _mutation(
            request,
            # Never ``None``: ``_refused_parameters`` guarantees a refusal says
            # something, so a rotation that did nothing cannot also say nothing.
            banner=_refused_parameters(exc, boxes=set())["failure"],
            keeping=key.node,
            events="keys-changed",
        )
    except DomainError as exc:
        # Shown rather than raised: the operator is on the screen this is about, and
        # nothing was changed. These are this panel's own sentences — a transport the
        # image no longer ships, or one that declares nothing to rotate.
        return _mutation(
            request, banner=exc.message, keeping=key.node, events="keys-changed"
        )
    if not outcome.complete:
        return _mutation(
            request,
            banner=console.rotation_summary(key, outcome),
            keeping=key.node,
            events="keys-changed, nodes-changed",
        )
    return _mutation(
        request,
        toast=console.rotation_summary(key, outcome),
        keeping=key.node,
        # Both: the push moves this node's applied timestamp and can move its state, so
        # the Nodes table is as stale as this one. Copied from the hop mutations, which
        # is the established shape for a mutation touching two collections.
        events="keys-changed, nodes-changed",
    )


@router.get("/keys/{node_transport_id}/params", response_class=HTMLResponse)
async def replace_params_dialog(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """The replace-parameters form — item 24's, in the console."""
    return TEMPLATES.TemplateResponse(
        request,
        "panel/replace_params_dialog.html",
        await _params_form(session, node_transport_id),
    )


@router.post("/keys/{node_transport_id}/params", response_class=HTMLResponse)
async def replace_params(
    node_transport_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Replace operator-supplied parameters, and resize the pool — a blocked decoy, or M17.

    Reads the form the way ``enable_transport`` does and for the same reason: this
    function must not know any protocol's field names. Two things it adds. The fields
    are FILTERED to the boxes this dialog actually rendered, so nothing else in a
    submission can reach the transport's model — and every one of those boxes is a value
    the operator typed, never a minted one, because ``replaceable_params`` subtracts key
    material before a box exists. And an empty box is dropped by ``parse_form``, which
    is what makes "leave it alone" expressible at all.

    THE POOL BOX IS THE ONE BOX ON THIS FORM THE TRANSPORT KNOWS NOTHING ABOUT — M17.1c.
    It is a column on the node-transport record, so it is filtered in with the rest and
    then lifted out before the mapping reaches the transport's model, converted here
    because a form gives text where the service takes a count. This is the console's only
    way to size a row that has served since before pools existed, which is what migration
    0006 promises an operator in writing; there is deliberately no second action and no
    second endpoint for it.
    """
    key = await console.key_row(session, node_transport_id)
    if not key.installed:
        # 422 with the dialog re-rendered, like every other refusal in this console —
        # the sentence comes from ``_params_form``, which is the one place that decides
        # what an uninstalled transport can be told.
        return await _refuse_params(request, session, node_transport_id, values={})
    node_transport = await rotation.get_node_transport(session, node_transport_id)
    boxes = _replaceable_boxes(node_transport)
    names = {box.name for box in boxes}

    form = await request.form()
    typed = {
        name: str(value).strip()
        for name, value in form.multi_items()
        if name in names
    }
    # The pool size is not a parameter of the transport and must not reach its model,
    # which forbids what it did not declare — so it is lifted out here, exactly as the
    # enable route keeps it out of ``parse_form``'s input. Left in ``typed`` all the same,
    # because that is what re-fills the boxes on a refusal and this one has a box.
    pool_typed = typed.get(addresses.POOL_BOX, "")
    # THE TRANSPORT'S OWN NAME, never ``key.transport``, which is what the SCREEN calls
    # this row: ``console.placed_as`` qualifies a second instance on one node as
    # "amneziawg (amneziawg-2)", and ``parse_form`` looks the name up in the registry and
    # falls back to an empty field map when it cannot resolve one. That fallback is
    # silent, and what it disables is the comma-split for sequence parameters — so on the
    # second instance of a transport on one node (which M15 exists to allow, and which the
    # runbook's entry box has) a list typed correctly arrived as one string and the
    # transport refused a value the operator had got right.
    supplied = transports.parse_form(
        node_transport.transport_name,
        ((name, value) for name, value in typed.items() if name != addresses.POOL_BOX),
    )
    if not supplied and not pool_typed:
        return await _refuse_params(
            request, session, node_transport_id, values=typed, failure=NOTHING_TYPED
        )

    pool_size = None
    if pool_typed:
        try:
            pool_size = int(pool_typed)
        except ValueError:
            # The panel's own refusal, for the enable form's reason: the service's
            # parameter is a count and a form gives it text, so there is nothing to hand
            # over. Under the box, quoting nothing back.
            return await _refuse_params(
                request,
                session,
                node_transport_id,
                values=typed,
                errors={addresses.POOL_BOX: POOL_NOT_A_NUMBER},
            )

    try:
        outcome = await rotation.replace_params(
            session,
            node_transport_id=node_transport_id,
            params=supplied,
            pool_size=pool_size,
        )
    except ParamsRefused as exc:
        # Each complaint under the box it is about — the same treatment the hop dialog
        # gives one, and for the same reason: a sentence at the top of a form naming a
        # parameter sends the operator hunting for it mid-rotation.
        return await _refuse_params(
            request,
            session,
            node_transport_id,
            values=typed,
            **_refused_parameters(exc, names),
        )
    except DomainError as exc:
        # Everything else this refuses is about the request rather than about one value
        # — values that are already in place, most likely. Stated once, above the form.
        return await _refuse_params(
            request,
            session,
            node_transport_id,
            values=typed,
            failure=wording.for_the_page(exc.message),
        )

    if not outcome.complete:
        return _mutation(
            request,
            banner=console.replacement_summary(key, outcome),
            keeping=key.node,
            events="keys-changed, nodes-changed",
        )
    return _mutation(
        request,
        toast=console.replacement_summary(key, outcome),
        keeping=key.node,
        events="keys-changed, nodes-changed",
    )


def _replaceable_boxes(node_transport) -> tuple:
    """Every box the replace-parameters dialog renders for one row.

    The transport's own replaceable parameters, and — M17.1c — the pool size, for exactly
    the transports that declare each of their consumers needs an address
    (``TransportMeta.peer_address``, through ``addresses.spec_for``). One function because
    the dialog and the route that reads its submission back must agree about which names
    exist: the route filters the form to these names, and a box the route did not know
    about is a value an operator typed into a control that silently does nothing.

    The pool box is LAST, after the transport's own parameters, which is where it belongs
    on a form whose pool starts at one of those parameters — the size is read counting
    upwards from the address above it, and the hint says so.

    AND NOT AT ALL ON A HOP END, which is the row's own fact and not the transport's. The
    transport the runbook mandates for the hop is also the one it recommends for users,
    so deciding from the declaration alone put this box on both ends of every hop: a
    control hinted "how many users this protocol may hand an address to" on a tunnel
    between two of the owner's own nodes, two lines above this same dialog's "No user
    holds anything on it: this is one end of a hop". The plan's done-when is that hop ends
    keep the same dialog boxes, and ``rotation._resize`` refuses a size on such a row from
    the other side, so the API cannot store what this no longer offers.

    ``placeholder`` is the size in place now, empty on a row enabled before pools existed,
    exactly as every other box on this form shows what it is replacing. It is a
    ``ParamBox`` and not the enable dialog's ``TuningField`` for that dialog's own reason:
    here an empty box means KEEP.
    """
    boxes = transports.replaceable_params(
        node_transport.transport_name, node_transport.params
    )
    if (
        addresses.spec_for(node_transport.transport_name) is None
        or node_transport.purpose in TransportPurpose.relays()
    ):
        return boxes
    return (
        *boxes,
        transports.ParamBox(
            name=addresses.POOL_BOX,
            placeholder=str(node_transport.pool_size or ""),
            hint=console.POOL_BOX_RESIZE_HINT,
        ),
    )


async def _params_form(
    session: AsyncSession,
    node_transport_id: str,
    values: dict | None = None,
    errors: dict | None = None,
    *,
    failure: str | None = None,
) -> dict:
    """What the replace-parameters dialog needs, in one place so first paint and refusal
    agree.

    ``boxes`` comes from services/transports.py, which reads them out of the transport's
    own model — so this dialog names no field, no port and no address, and it cannot
    render a box for a value the control plane minted.
    """
    node_transport = await rotation.get_node_transport(session, node_transport_id)
    key = await console.key_row(session, node_transport_id)
    return {
        "key": key,
        # A node running a protocol this image no longer ships has nothing to build a
        # box from: the registry lookup would raise. The dialog says so instead — the
        # table offers no button for such a row, so this is only reachable by a typed
        # URL, and a raised domain error would answer that with a 400 the console never
        # swaps (static/app.js allows one status through, and it is 422). The operator
        # would get an open dialog with nothing in it and no message anywhere.
        "boxes": (
            _in_the_pages_words(_replaceable_boxes(node_transport))
            if key.installed
            else ()
        ),
        "values": values or {},
        "errors": errors or {},
        "failure": failure or (None if key.installed else console.KEY_NOT_IN_THIS_IMAGE),
        # Shared with the rotate dialog and with the answer both of them produce — see
        # console.HOP_PUSH_OUTCOME. Rendered only on the hop branch, which the template
        # already decides from ``key.for_users``.
        "hop_push_outcome": console.HOP_PUSH_OUTCOME,
    }


def _refused_parameters(exc: ParamsRefused, boxes: set[str]) -> dict:
    """One refusal, sorted into what may be shown and what may only be NAMED.

    The rule is an allow-list, and it is written that way after the first version got it
    the wrong way round. That one printed the transport's own sentence for anything that
    was not a declared piece of key material, which closed two instances and left the
    class open: Pydantic reports a model-level validator at an EMPTY location and a
    nested one at ``field.0``, neither of which is a name in that set, so both fell
    through to the branch that prints the message — the one place the message may quote
    the value it rejected, on a path where the mapping being validated holds this node's
    minted material.

    So: a complaint located at EXACTLY one of this form's boxes gets its message under
    that box, because a box holds a value the operator typed and nothing else. Every
    other shape — key material, a field this form does not render, a nested location, no
    location at all — is stated above the form by name, with the rule in place of the
    sentence. Erring this way costs a reason on a refusal about a field the operator
    cannot edit anyway; erring the other way prints key material.

    ``boxes`` may be empty, which is the key-rotation path: that answer is a banner and
    has no boxes at all, so there is nowhere for a message to land whatever it names.

    A falsy message counts as unprintable and is treated like a withheld one. It is
    reachable — a validator raising ``ValueError("")`` produces ``Value error, ``, which
    ``relay._plainly`` strips to nothing — and it landed under a box as an empty string,
    which the template's ``{% if %}`` then skipped: a 422 that re-rendered the dialog
    with no message anywhere, which reads as a form that simply will not submit.

    For the same reason this function, and not its callers, guarantees that a refusal
    says SOMETHING: a ``ParamsRefused`` carrying no field at all is still stated, as a
    complaint about the parameters as a whole.

    IT IS NO LONGER THE ONLY GUARD, and it is kept anyway. Sorting closes the class of
    LOCATIONS and not the class of MESSAGES: a ``field_validator`` on a field this form
    does have a box for can read the rest of the mapping through ``info.data``, so the
    complaint arrives at a real box name and this allow-list passes it. That class is
    closed in the service now, where the values are still in scope — see
    ``relay.refused_fields`` and ``docs/decisions.md`` (2026-09-10) — and this stays as
    the second line of defence, because a message can still be about something the
    operator never typed and a box is the only place a message has anywhere to belong.
    """
    errors = {}
    withheld = []
    for field, message in exc.fields.items():
        if field in boxes and message:
            errors[field] = wording.for_the_page(message)
        else:
            withheld.append(field)
    if not errors and not withheld:
        withheld.append("")
    return {
        "errors": errors,
        "failure": console.withheld_note(withheld) if withheld else None,
    }


async def _refuse_params(
    request: Request,
    session: AsyncSession,
    node_transport_id: str,
    *,
    values: dict,
    errors: dict | None = None,
    failure: str | None = None,
) -> Response:
    """The replace-parameters dialog again, at 422, with what was typed still in it."""
    return TEMPLATES.TemplateResponse(
        request,
        "panel/replace_params_dialog.html",
        await _params_form(
            session, node_transport_id, values=values, errors=errors, failure=failure
        ),
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


# --- actions (HTMX fragments) ------------------------------------------------

@router.post("/nodes", response_class=HTMLResponse)
@router.post("/nodes/confirm", response_class=HTMLResponse)
async def create_node(
    request: Request,
    name: str = Form(""),
    address: str = Form(""),
    location_label: str = Form(""),
    provider: str = Form(""),
    country: str = Form(""),
    role: str | None = Form(None),
    visibility: str = Form("public"),
    owner: str = Form(""),
    stage: str = Form(""),
    review: str = Form(""),
    resolver: str = Form(""),
    ssh_host: str = Form(""),
    ssh_user: str = Form(""),
    ssh_port: str = Form(""),
    ssh_private_key: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    """Check the guided form, then revalidate on confirmation.

    Keep direct registration for existing POST callers without a stage.
    """
    people = await console.owner_choices(session)
    typed = {
        "role": role, "visibility": visibility, "owner": owner,
        "name": name.strip(),
        "address": address.strip(),
        "location_label": location_label.strip(),
        "provider": provider.strip(),
        "country": country.strip(),
        "resolver": resolver.strip(),
        "ssh_host": ssh_host.strip(),
        "ssh_user": ssh_user.strip(),
        "ssh_port": ssh_port.strip(),
    }
    try:
        recipient = node_editor.recipient(visibility, owner, people)
        payload = node_registration.Registration(
            declared_role=role, owner_user_id=recipient,
            name=typed["name"],
            address=typed["address"],
            location_label=typed["location_label"],
            provider=typed["provider"] or None,
            country=typed["country"] or None,
            # Empty means "this node will never dial a hop", and is stored as nothing.
            resolver=typed["resolver"] or None,
            # An empty box means "the usual one", and the usual one is declared in
            # services/nodes.py. Empty string means "not supplied" for the key too —
            # storing "" would encrypt an empty key and make the failure look like a
            # wrong key rather than a missing one.
            ssh_host=typed["ssh_host"] or None,
            ssh_user=typed["ssh_user"] or nodes.DEFAULT_SSH_USER,
            ssh_port=typed["ssh_port"] or nodes.DEFAULT_SSH_PORT,
            ssh_private_key=ssh_private_key or None,
        )
    except node_editor.InvalidChoice as exc:
        return _refuse_node(
            request, people=people, values=typed, errors={exc.field: exc.message},
            key_dropped=bool(ssh_private_key),
        )
    except ValidationError as exc:
        return _refuse_node(
            request, people=people,
            values=typed,
            errors={
                ("role" if error["loc"][0] == "declared_role" else str(error["loc"][0])):
                _refused_field(error) for error in exc.errors()
            },
            key_dropped=bool(ssh_private_key),
        )

    # Asked before the service is called only so the answer lands under the box it is
    # about: ``create_node`` refuses the same key with the same sentence, through the
    # same helper, for every caller that is not this form. The predicate is in one
    # place; which surface can place it is what differs.
    if ssh_private_key and not nodes.ssh_key_is_usable(ssh_private_key):
        return _refuse_node(
            request, people=people,
            values=typed,
            errors={"ssh_private_key": nodes.SSH_KEY_UNUSABLE},
            # The box is emptied on every refusal, so it is emptied on this one too —
            # and the operator is told, exactly as they are when some OTHER field was
            # the problem. A dialog that kept the rejected key would be the one place
            # this panel renders key material.
            key_dropped=True,
        )

    if ssh_private_key and len(request.app.state.secret_box.encrypt(ssh_private_key)) > 4096:
        return _refuse_node(
            request, people=people, values=typed, key_dropped=True,
            errors={"ssh_private_key": "This private key is too large to store encrypted."},
        )

    # The resolver, asked the same way and for the same reason as the key: the service
    # refuses it with this sentence for every other caller, and asking first is only so
    # the answer lands under its own box. Kept in the form when refused — an address the
    # operator chose is not a secret, and retyping it is how a second mistake gets in.
    problem = typed["resolver"] and nodes.resolver_problem(typed["resolver"])
    if problem:
        return _refuse_node(
            request, people=people,
            values=typed,
            errors={"resolver": wording.for_the_page(problem)},
            key_dropped=bool(ssh_private_key),
        )

    confirming = request.url.path.endswith("/confirm")
    settings = request.app.state.settings
    pin = None
    try:
        if confirming:
            pin = node_registration.confirmed_pin(payload, review, settings)
        elif stage == "check":
            for field in ("address", "ssh_host"):
                if typed[field] and not node_registration.valid_host(typed[field]):
                    return _refuse_node(
                        request, people=people, values=typed,
                        errors={field: "Enter a hostname or IP address."},
                        key_dropped=bool(ssh_private_key),
                    )
            ticket = await node_registration.check(session, payload, settings)
            return TEMPLATES.TemplateResponse(
                request, "panel/node_review.html",
                {"values": typed, "review": ticket, "checked": bool(ssh_private_key),
                 "recipient": next((u.nickname for u in people if u.id == recipient), None)},
                headers={"HX-Retarget": "#node-review"},
            )
        elif stage or review:
            raise DomainError("Check the connection again before confirming.")
        node = await nodes.create_node(
            session, unique_address=True, ssh_host_key=pin, **payload.model_dump()
        )
    except DomainError as exc:
        if isinstance(exc, nodes.AddressInUse):
            field = exc.field
        else:
            field = "name" if isinstance(exc, Conflict) else "review" if confirming else "ssh_host"
        return _refuse_node(
            request, people=people, values=typed, errors={field: wording.for_the_page(exc.message)},
            key_dropped=bool(ssh_private_key),
        )

    if confirming:
        return Response(headers={"HX-Redirect": f"/panel/nodes/{node.id}/profile"})

    return _mutation(
        request,
        toast=f"{node.name} added — a draft until you apply it",
        keeping=node.name,
        events="nodes-changed",
    )


def _refuse_node(
    request: Request, *, people, values: dict, errors: dict, key_dropped: bool = False
) -> Response:
    """A refused node form: the dialog back at 422, with the message under its field.

    M8.6, and static/app.js allows exactly that one status to swap.

    ONE SHAPE FOR EVERY CALLER since M23's eighth round, which is what this function
    stopped doing rather than what it started doing. A caller that was not htmx got
    ``raise DomainError(" ".join(errors.values()))`` — the envelope at 400, carrying every
    field sentence run together with nothing saying which field any of them was about, so
    a form submitted with two boxes empty was refused with *"required — a node cannot be
    registered without it required — a node cannot be registered without it"*. Those
    sentences are written to sit under a box; joined into a paragraph they name nothing.
    ``POST /panel/users`` answers the same kind of refusal with its dialog at 422
    whoever asked, and one console may not hold two answers to one question.

    What that costs is a non-htmx caller getting markup, and it is the right cost: the
    machine surface is ``/api/**``, which refuses a node record per field through
    ``schemas.NodeCreate`` and refuses a service's own complaint in the error envelope.
    Nothing this used to say is unavailable there.
    """
    return TEMPLATES.TemplateResponse(
        request,
        "panel/add_node_dialog.html",
        _node_form(values=values, errors=errors, key_dropped=key_dropped, people=people),
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


def _refused_field(error) -> str:
    """One validation error as the sentence that goes under the field it is about.

    Written here rather than passed through from Pydantic: its own messages are about
    types ("String should have at most 64 characters"), and the panel speaks to an
    operator. The limits themselves are never repeated — they are read back out of the
    error, so the schema stays the only place they are declared.

    Nothing in here names a port, a country or an address, including in the sentence
    about a port being out of range: what the operator needs to know is that the value
    is not one a node can listen on, and the range is the schema's business.
    """
    if error["loc"][0] == "country":
        return "Enter a two-letter ISO country code."
    kind = error["type"]
    if kind in {"missing", "string_too_short"}:
        return "required — a node cannot be registered without it"
    if kind == "string_too_long":
        return f"{(error.get('ctx') or {}).get('max_length')} characters or fewer"
    if kind in {"int_parsing", "int_type", "greater_than_equal", "less_than_equal"}:
        return "a whole number, and one a node can listen on"
    return "not a value this field can take"


@router.post("/nodes/{node_id}/probe", response_class=HTMLResponse)
async def probe_node(
    node_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Ask a node what it is actually running, and say so on the console.

    BOTH ANSWERS PERSIST — M22.3, and the previous sentence here is the finding. It read
    *"a healthy answer is a toast: it is good news and it does not need to survive the
    next click"*, which is right about a mutation and wrong about this button. Acceptance
    pressed probe four times, waiting 2, 3, 4 and 8 seconds, and never saw an answer at
    all, while every FAILING probe's banner was there at the same waits — because a toast
    is cleared after 2200ms and that is shorter than the time it takes to look.

    A probe is not a mutation. Nothing changed, and its answer is not a confirmation of
    something the operator already knows they did — it IS the thing they pressed the
    button for, the only oracle this console has for "is that node working", and an
    oracle nobody can read is not an oracle. So a healthy answer is a NOTICE in the
    banner slot: the quieter weight, the same lifetime as a failure, cleared by the next
    action or by navigating away. Anything else is the failure banner, unchanged — an
    unreachable node, a crash loop, or one running a configuration older than the file
    on it, is a fault the operator has to still be able to read while they act on it.

    THE SENTENCE ITSELF IS NARROWER THAN IT WAS, and that is M22.2: it says what was
    checked — containers up, ports held, read on the node rather than dialled from
    outside — instead of the single word "serving", which is what an operator read as
    "working" about a node that was crash-looping on six consecutive probes.

    Until M9.6 there was a second probe route, ``/nodes/{id}/health``, answering the
    pre-redesign page with a ``panel/health.html`` fragment. It went with the page; the
    judgement it made in markup is ``console.health_summary``, which composes it as text.

    A node whose record cannot produce an SSH session at all — no address, or a stored
    key that will not load — never reaches the probe: ``check_node`` builds its target
    through ``apply.target_for``, which refuses those two before dialling. That refusal
    is an answer to the operator, not a fault, so it is shown here the way a failed
    apply is. Without this arm it was a 500, and a 500 on this button is the one outcome
    the screen has no way to explain.

    AND SINCE M23's ROUND 12 THIS BUTTON REFUSES A NODE OUTRIGHT, which it never did
    before: one whose record says its host is gone is not dialled at all. The walk found
    this button and the one beside it disagreeing about a single address — apply turned it
    away because it "may now answer for somebody else", and probe opened an SSH session to
    it. ``services/health.py`` holds the guard and ``apply.CANNOT_BE_DIALLED`` holds the
    reasoning, including what refusing costs; what belongs here is the word above the
    banner, which is `refused` and not `failed`.
    """
    node = await nodes.get_node(session, node_id)
    try:
        result = await health.check_node(session, node_id=node_id)
    except NodeCannotServe as exc:
        # A REFUSAL, and the word above the banner says so — M23, round 12, and the same
        # argument the apply button's own arm carries. `failed` on this button reads as
        # "that node is broken"; this node is in a state the operator set deliberately,
        # nothing was dialled, and nothing about it has moved. Caught ahead of its base
        # class rather than branched inside the handler below, for the reason that arm
        # gives: the two differ in what happened to the NODE and not only in the word.
        return _mutation(
            request,
            banner=exc.message,
            banner_label="refused",
            keeping=node.name,
            events="nodes-changed",
        )
    except DomainError as exc:
        return _mutation(
            request, banner=exc.message, keeping=node.name, events="nodes-changed"
        )
    summary = console.health_summary(node.name, result)
    return _mutation(
        request,
        notice=summary if result.healthy else None,
        banner=None if result.healthy else summary,
        keeping=node.name,
        # A probe changes nothing, but it is the moment the operator most wants the
        # row's own reading of the node refreshed beside the answer.
        events="nodes-changed",
    )


@router.post("/nodes/{node_id}/apply", response_class=HTMLResponse)
async def apply_node(
    node_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Push this node's configuration to its host — the console's "apply".

    ``/nodes/{id}/push`` until M9.6, only because ``/apply`` belonged to the
    pre-redesign page, which answered it with a different fragment.

    A failure is a banner rather than a toast, and that is the point of this button on
    the stand: a failed apply marks the node degraded, and the operator has to be able
    to read why while they fix it instead of watching it disappear after 2200ms.

    THE BANNER NOW ALSO CARRIES A REFUSAL — M18.1 — and it is deliberately the same
    element. A node with nothing enabled is refused before anything is dialled and is
    NOT degraded, so that one message is not about a broken node; it still has to stay
    on the screen while the operator goes and enables a transport on it, which is the
    one thing a toast could not do for it.

    The same element, but NOT the same word above it — M18.1's review. The banner said
    `failed` over both, and the first-run answer it says it over is a healthy draft that
    has never been dialled; on this button `failed` additionally means "the node is now
    degraded", which is the one thing the refusal exists to stop the operator believing.
    """
    node = await nodes.get_node(session, node_id)
    # READ BEFORE THE CALL AND NEVER OFF THE OBJECT AFTERWARDS — M23, round 3, and the
    # same lesson ``_refuse_state`` carries one screen over. A refusal from the fan-out
    # this apply now runs comes out of ``users.grant_everywhere``, which ROLLS BACK
    # before it raises; a rollback expires every object in the identity map whatever
    # ``expire_on_commit`` says, so ``node`` is a husk afterwards and ``node.name`` in
    # either arm below emits a SELECT from a plain frame on an async session. That is a
    # ``MissingGreenlet``, not a ``DomainError``, so it escaped as a 500 — the walk
    # pressed apply on a short pool and got ``internal_error`` from the console while the
    # API answered the refusal correctly. A string read while the session was still whole
    # cannot expire.
    name = node.name
    try:
        applied = await apply.apply_node(session, node_id=node_id)
    except (NothingToApply, addresses.PoolFull, NodeCannotServe) as exc:
        # A REFUSAL, and the label says so. Caught ahead of their base class rather than
        # branched inside one handler, because these three differ from a failure in what
        # happened to the NODE as well as in the word: nothing was dialled, nothing was
        # pushed and the node's state has not moved.
        #
        # ``PoolFull`` joined it in M23's round 3. It is the same shape — apply measures
        # the pools of the rows it is about to put into service before it renders
        # anything — and it was the one refusal on this button that was not shaped: it
        # fell through to the generic handler and the operator got a 500 where the API
        # got a sentence naming the pool.
        #
        # ``NodeCannotServe`` is the third, and the word above the banner is the point of
        # it being here rather than in the arm below: `failed` on this button additionally
        # means "the node is now degraded", and this refusal is read on a node whose state
        # the operator set deliberately and which has not moved. It is also the one
        # refusal here that fires on a node that was NEVER dialled and never will be from
        # this button, which is what `refused` says and `failed` denies.
        return _mutation(
            request,
            banner=exc.message,
            banner_label="refused",
            keeping=name,
            events="nodes-changed",
        )
    except DomainError as exc:
        # Shown, not raised: a failed apply has already recorded its reason — on a
        # degraded node's row, or since fix round 5 as the finding on a node it left in
        # service — and what the operator needs is the sentence on the screen they are on
        # rather than an error envelope. The sentence says which of the two happened.
        return _mutation(
            request,
            banner=exc.message,
            keeping=name,
            events="nodes-changed",
        )
    # ``applied`` cannot be empty: since M18.1 a node with nothing enabled is refused
    # above rather than pushed, and that was the only way this line was ever reached with
    # an empty mapping. The branch that used to toast "nothing enabled to apply" went
    # with it — it described an outcome this button never actually had, since the push it
    # was written for failed and degraded the node instead.
    if applied.unmeasured:
        # NOT THE SAME WORDS AS A MEASURED SUCCESS — fix round 5, walk 4's third finding.
        # With ``ss`` removed from the host the toast below was byte-identical to a
        # healthy run's, over an apply that had established nothing about serving. A
        # notice rather than a toast because it is a standing qualification of the
        # answer, and a qualification that disappears after two seconds was not given.
        return _mutation(
            request,
            notice=console.applied_unmeasured(
                node.name, sorted(applied.configs), applied.unmeasured
            ),
            keeping=node.name,
            events="nodes-changed",
        )
    return _mutation(
        request,
        toast=console.applied_toast(node.name, sorted(applied.configs), applied.restarted),
        keeping=node.name,
        events="nodes-changed",
    )


@router.post("/transports/new", response_class=HTMLResponse)
async def place_transport(
    request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Adapt the placement controls to the same prefixed form as the node editor."""
    form = await request.form()
    typed = {key: str(value).strip() for key, value in form.multi_items()}
    node_id = typed.pop("node_id", "")
    name = typed.get("transport_name", "")
    # Only this form has a single, always-visible port. Never let a hidden
    # protocol group override it or broaden the node editor's accepted names.
    port = typed.pop("port", "")
    typed[f"{name}-{transports.PORT_FIELD}"] = port
    if node_id not in await listener_effects.placements(session):
        return await _placement_dialog(
            request, session, node_id, values=typed, errors={"node_id": "Choose a node."}
        )
    return await _submit_transport(request, session, node_id, typed)


@router.post("/nodes/{node_id}/transports", response_class=HTMLResponse)
async def enable_transport(
    node_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Enable a transport, taking its parameters from the submitted form.

    The console asks with htmx and gets the console's answer — the dialog closes, a
    toast names what was enabled, the tables refresh. Until M9.6 this route also
    answered the pre-redesign page's plain browser POST with a 303; that page is gone
    and so is the redirect, and with it the BARE field names that form submitted.

    The form is read as a flat mapping and handed to the transport's own validator
    untouched. That is what makes a NEW protocol appear in this panel with no change
    here: this function does not know any protocol's field names, and the ``params``
    it forwards are whatever that transport declared it needs.

    EVERY BOX IS NAMED ``<transport>-<field>``. The dialog renders a group of boxes per
    transport and hides all but the chosen one — a hidden input is still submitted, so
    with every group naming its boxes plainly a second transport's ``port`` would arrive
    under the same name and the last one would win. Until M9.6 a bare name was accepted
    as a fallback, because the pre-redesign page built only the chosen transport's boxes
    in JavaScript and named them plainly; that page is gone, and a bare name is now one
    this form cannot read like any other.
    """
    form = await request.form()
    typed = {key: str(value).strip() for key, value in form.multi_items()}
    return await _submit_transport(request, session, node_id, typed)


async def _submit_transport(
    request: Request, session: AsyncSession, node_id: str, typed: dict[str, str],
) -> Response:
    transport_name = typed.get("transport_name", "")

    if not transport_name:
        return await _refuse_the_form(
            request, session, node_id, typed, {"transport_name": NO_TRANSPORT_CHOSEN}
        )

    # A transport this panel has stopped offering — M20. Answered here rather than left
    # to the service, and the difference is what the operator reads: this dialog renders
    # no group for a retired transport, so the submission below would be measured against
    # an empty set of boxes and refused for missing every field of a form nothing drew.
    # The sentence is the registry's own, and the name is the operator's own submission,
    # so no protocol is named in this module.
    #
    # THE OPERATION REFUSES TOO, since M20's acceptance — ``nodes.enable_transport``
    # raises ``TransportRetired`` with this same sentence, so a submission that named only
    # the transport would be answered identically two screens down. This one stays because
    # it answers BEFORE the per-box reading below runs on a form that drew no boxes, and
    # because the operator must not be told about parameters when the fact they need is
    # about the protocol.
    retired = transports.retired_transports()
    if transport_name in retired:
        return await _refuse_the_form(
            request,
            session,
            node_id,
            typed,
            failure=transports.NO_LONGER_OFFERED.format(
                name=transport_name, reason=retired[transport_name]
            ),
        )

    # Which boxes this transport declares it needs, and — wider — every field it lets an
    # operator answer at all. Both are empty for a transport this image cannot deliver or
    # does not ship, and EVERY CHECK BELOW IS SKIPPED for one: with nothing declared,
    # a name-by-name complaint would be a complaint about every name submitted, and it
    # would arrive INSTEAD of the answer the operator needs, which is that there is no
    # such transport here (or that nothing could receive it). The service refuses those
    # two by name and says so far better than a guess here would, so the submission is
    # carried straight to it.
    offerable = transport_name in transports.offerable_transports()
    boxes = transports.operator_tuning(transport_name) if offerable else ()
    declared = transports.supplied_params(transport_name) if offerable else frozenset()

    # The pool box, for exactly the transports that declare each person needs an address
    # of their own — M17, and asked of the transport's own declaration rather than of its
    # name. ``None`` for every other transport, which is what makes every check below
    # skip it: the box is not rendered for them, so a submission naming it is a name this
    # form cannot read, like any other.
    pool_spec = addresses.spec_for(transport_name) if offerable else None
    pool_field = f"{transport_name}-{addresses.POOL_BOX}"

    def supplied(field: str) -> str:
        return typed.get(f"{transport_name}-{field}", "")

    # A name this form cannot read. THE GROUP PREFIX IS PART OF THE NAME, which is what
    # changed in M9.6: a bare ``port`` was looked up as a fallback while the pre-redesign
    # page still built its boxes that way, and now that the page is gone it is a name
    # like any other this form does not have. Not merely dropped — ``supplied`` would
    # return "" for it and the operator would be told a box they filled was left empty.
    #
    # Another GROUP's boxes are skipped rather than refused: the dialog renders one group
    # per transport and a hidden input is still submitted, so those arrive on every
    # submission and are the markup's doing rather than the operator's.
    #
    # Not asked at all when the transport is not offerable, per the note above: there is
    # no declared set to measure a name against, so every name would be unreadable and
    # this complaint would displace the service's own — which is the one the operator
    # needs.
    def its_own_box(field: str) -> bool:
        # ``declared`` is every field the TRANSPORT lets an operator supply; the pool box
        # is neither a field of the transport nor something it validates, so it is
        # admitted here explicitly and only for a transport that declares it needs one.
        # Written as an addition rather than by widening ``declared`` because that set is
        # also what ``parse_form`` reads, and the pool size must not reach the
        # transport's model — which forbids what it did not declare.
        readable = declared | ({addresses.POOL_BOX} if pool_spec else frozenset())
        return (
            field.startswith(f"{transport_name}-")
            and field.removeprefix(f"{transport_name}-") in readable
        )

    def another_group(field: str) -> bool:
        return any(
            field.startswith(f"{other}-")
            for other in transports.offerable_transports()
            if other != transport_name
        )

    unreadable = sorted(
        field
        for field in typed
        if field != "transport_name"
        and not its_own_box(field)
        and not another_group(field)
    ) if offerable else []
    if unreadable:
        return await _refuse_the_form(
            request,
            session,
            node_id,
            typed,
            failure=NOT_ITS_PARAMETER.format(names=", ".join(unreadable)),
        )

    # The pool box is in this list when the transport declares one, so an empty one is
    # refused UNDER ITSELF rather than as a sentence above the form — the same treatment
    # every other box on this dialog gets, and the same sentence: nothing defaults it,
    # because a default pool size would be a number this project chose for somebody
    # else's node.
    #
    # ``box.required`` SINCE M23, and without it the widening one module over would have
    # turned a fix into a wall. ``operator_tuning`` now draws a box for every field an
    # operator may supply rather than only the required ones, so this list holds boxes
    # the transport itself defaults — and leaving one empty is the answer the form is
    # offering, not an omission. The flag is the transport's own declaration read through
    # ``TuningField``: nothing here knows which field it is looking at.
    empty = [box.name for box in boxes if box.required and not supplied(box.name)]
    if pool_spec and not supplied(addresses.POOL_BOX):
        empty.append(addresses.POOL_BOX)
    if empty:
        return await _refuse_the_form(
            request,
            session,
            node_id,
            typed,
            {f"{transport_name}-{name}": NO_DEFAULT for name in empty},
        )

    # A value longer than any parameter this image ships takes — refused HERE, before the
    # transport's own validator sees it, because that one quotes what it rejected and the
    # quote is the defect (``VALUE_TOO_LONG``). Over the boxes this dialog actually drew,
    # which is what an operator can type into; anything else that reaches the validator is
    # bounded on the way back out, in ``relay.refused_fields``.
    over_long = [box.name for box in boxes if len(supplied(box.name)) > VALUE_MAX_LENGTH]
    if pool_spec and len(supplied(addresses.POOL_BOX)) > VALUE_MAX_LENGTH:
        over_long.append(addresses.POOL_BOX)
    if over_long:
        return await _refuse_the_form(
            request,
            session,
            node_id,
            typed,
            {f"{transport_name}-{name}": VALUE_TOO_LONG for name in over_long},
        )

    pool_size = None
    if pool_spec:
        try:
            pool_size = int(supplied(addresses.POOL_BOX))
        except ValueError:
            # Refused here rather than passed on, because the service's parameter is a
            # count and a form gives it text. The sentence says what the box takes and
            # quotes nothing back: what arrived is not a number, and echoing it would put
            # unvalidated text in the markup for no gain.
            return await _refuse_the_form(
                request,
                session,
                node_id,
                typed,
                {pool_field: POOL_NOT_A_NUMBER},
            )

    # Reading the form is shared with the rotation form below: a field the transport
    # declared as a sequence becomes a list whether or not the operator typed a comma.
    #
    # EVERY FIELD THE TRANSPORT DECLARES, not only the ones this dialog renders a box
    # for, and the difference is a value an operator can lose. The dialog draws a box per
    # REQUIRED field; a transport also has fields it defaults, and a submission may
    # answer one — it must reach the model rather than be dropped in silence. For the
    # shipped Reality transport
    # the discarded field would have been its decoy port, silently replaced by the value
    # every other node uses, which is the one substitution CLAUDE.md names outright: a
    # fleet that borrows one handshake is a fleet that can be enumerated.
    #
    # What the lookup DOES skip is another group's boxes. The console renders a group per
    # transport and a hidden input is still submitted, so a second transport's ``port``
    # arrives too — it is named ``<other>-port``, which is never a name looked up here.
    # Anything ELSE this form cannot read was refused above rather than skipped, so the
    # only thing dropped in silence is markup the dialog itself produced.
    #
    # Key material is not in ``supplied_params`` at all, so no submission can name one —
    # asserted, not asserted-in-a-comment: see
    # ``test_no_submission_can_name_a_value_the_control_plane_mints`` and
    # ``test_no_form_may_supply_what_a_transport_declares_as_material``.
    params = transports.parse_form(
        transport_name, ((field, supplied(field)) for field in sorted(declared))
    )

    try:
        node_transport = await nodes.enable_and_grant(
            session,
            node_id=node_id,
            transport_name=transport_name,
            params=params,
            pool_size=pool_size,
        )
    except ParamsRefused as exc:
        # The transport refused what it was given, field by field, and this dialog has a
        # box for each of them — so each complaint goes under the box it is about, the
        # same treatment the hop dialog gives one. Which of them may be PRINTED is not
        # decided here: ``_refused_parameters`` allows a sentence only under a box, and
        # the service has already struck every minted value out of every sentence
        # (``relay.refused_fields``). Both matter on this path, because enabling is the
        # moment material is minted and the mapping that was validated held it.
        if not _is_htmx(request):
            raise
        # The pool box is in the allowed set for the transports that have one, so a
        # refusal about the SIZE lands under the number it is about. Without it the
        # sentence would be withheld as a complaint with no box — which is the right
        # default for a name this form does not render, and wrong for the one it does.
        return await _refuse_enable(
            request,
            session,
            node_id,
            values=typed,
            **_on_its_boxes(
                exc,
                transport_name,
                {box.name for box in boxes}
                | ({addresses.POOL_BOX} if pool_spec else set()),
            ),
        )
    except DomainError as exc:
        # Everything else is about the request rather than about one value: a transport
        # this image does not ship, one no client could receive, a listening port this
        # node already uses. Stated once, above the form.
        if not _is_htmx(request):
            raise
        return await _refuse_enable(
            request,
            session,
            node_id,
            values=typed,
            failure=wording.for_the_page(exc.message),
        )

    # NO SECOND FAN-OUT HERE, and its absence is the point — M17. This route used to
    # grant every active user again, in a second transaction, after the enable had
    # committed. ``nodes.enable_and_grant`` above does that INSIDE the transaction it
    # commits, which is what makes a pool with no room a refusal that changed nothing;
    # a second pass afterwards could still raise ``Conflict`` — outside this route's
    # try/except, so htmx would get a bare 409 envelope it does not swap — for an
    # operation that had already succeeded. ``api/routes.py`` has no such loop either.
    node = await nodes.get_node(session, node_id)
    return _mutation(
        request,
        # UI-PATTERNS §8: an action with a delayed real-world effect says so. Nothing is
        # on the host until it is applied — the row exists, the material is minted, and
        # the node is serving none of it yet.
        toast=(
            f"{node_transport.transport_name} enabled on {node.name} — apply the node "
            "to push it"
        ),
        keeping=node.name,
        # Three collections move: this node's chips, the material that was just minted,
        # and every active user's coverage count. Comma-separated in one HX-Trigger, the
        # shape M9.2 established for a mutation touching more than one.
        events="nodes-changed, keys-changed, users-changed",
    )


async def _refuse_the_form(
    request: Request,
    session: AsyncSession,
    node_id: str,
    typed: dict,
    errors: dict | None = None,
    *,
    failure: str | None = None,
) -> Response:
    """A submission this panel refused before the service saw it.

    The dialog back at 422, with the message under the control it is about when there is
    one and above the form when the complaint is about a name that has no box.

    FOR EVERY CALLER, since M23's eighth round — ``_refuse_node``'s docstring carries the
    finding, and this is the other half of the one split it names. It took a ``plainly``
    argument beside ``errors``: the same complaints with the group prefix stripped off
    each box name, composed only so the 400 envelope this used to raise could say
    something a caller with no form could read. There is no such envelope on this route
    now, so there is nothing for a second wording to be for, and a sentence that exists
    in two versions is a sentence that ends up disagreeing with itself.
    """
    return await _refuse_enable(
        request, session, node_id, values=typed, errors=errors, failure=failure
    )


def _mutation(
    request: Request,
    *,
    dialog: str | None = None,
    toast: str | None = None,
    banner: str | None = None,
    banner_label: str | None = None,
    notice: str | None = None,
    events: str | None = None,
    context: dict | None = None,
    keeping: str | None = None,
    status_code: int = status.HTTP_200_OK,
) -> Response:
    """The one answer shape every console mutation gives.

    Something for the dialog slot (a new dialog, or ``None`` — which closes the open
    one), plus at most one out-of-band toast, banner or notice, plus the events that tell
    the screen's tables to refresh themselves. Routed through one function so
    "every mutation emits a toast naming its object" (UI-PATTERNS §8) is checkable by
    reading the call sites rather than every template.

    Every sentence passes through ``wording.for_the_page``: they are composed in
    ``services/`` for any caller, and where they send an operator is the console's to
    say. ``keeping`` is the operator's own text inside the sentence — a nickname —
    which is handed back exactly as they typed it.

    ``banner_label`` is the word above the banner and defaults to ``failed`` — the only
    other value this console has a use for is ``refused``, for an answer where nothing
    was attempted and nothing changed. It is a caller's choice rather than something the
    template works out because only the caller knows which of the two it is holding: the
    same element carries a node whose apply failed and a node that was never dialled.

    ``notice`` is the third thing that can hold the banner slot — M22.3, and the one use
    for it today is a probe that found nothing wrong. It is a persistent answer that is
    not a failure, and it goes through the same slot so it clears the same way and is
    scrolled into view by the same observer. See ``panel/notice.html`` for why an answer
    to a question is not a toast, and ``probe_node`` for the argument that a probe is not
    a mutation.
    """
    response = TEMPLATES.TemplateResponse(
        request,
        "panel/mutation_result.html",
        {
            "dialog": dialog,
            "toast": wording.for_the_page(toast, keeping=keeping) if toast else None,
            "banner": wording.for_the_page(banner, keeping=keeping) if banner else None,
            "banner_label": banner_label,
            "notice": wording.for_the_page(notice, keeping=keeping) if notice else None,
            **(context or {}),
        },
        status_code=status_code,
    )
    if events:
        response.headers["HX-Trigger"] = events
    return response


@router.post("/users", response_class=HTMLResponse)
async def create_user(
    request: Request,
    nicknames: str = Form(""),
    nickname: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    """Create one or more users, hand back their links, and start reaching their nodes.

    M8.5's behaviour is still in the return values: on success the response REPLACES the
    add-user dialog with the dialog that hands the links over, so the operator never has
    to go looking for what they just created. ``users-created`` routes the console to
    Users, and the screen it lands on renders its table fresh.

    SINCE M32 IT ALSO REACHES THE NODES, and not inside this request. The users are
    created and committed here and the dialog comes back at once with one row per node
    they were given, the first of which asks ``reach_node`` to apply it as soon as it is
    on screen; each answer brings the next node's row with it. Rejected: applying every
    node inside this request — one apply is 20–40 s and an add touching two nodes would
    hold a single request for over a minute behind no progress at all, where a closed tab
    or an impatient second press would leave the operator unable to tell what landed.
    One node per request is the length of the Nodes screen's own apply, which already
    crosses the same proxy and the same browser, and it is what lets each row say its own
    result and carry its own retry.

    ``nicknames`` is the dialog's box, one per line. ``nickname`` is the single field the
    dialog had before M32, still accepted so a request built against it keeps working; the
    two are read as one list.

    A refusal comes back as the same dialog with the message under the box, at 422.
    Field-level and not a toast: a toast is gone in 2200ms and would leave the operator
    staring at a form that will not submit.
    """
    typed = "\n".join(part for part in (nickname, nicknames) if part.strip())
    wanted = [line.strip() for line in typed.splitlines() if line.strip()]
    try:
        created = await users.create_users(session, nicknames=wanted)
    except DomainError as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "panel/add_user_dialog.html",
            # Through the boundary like every other sentence a service composes, even
            # though M29 left the two vocabularies saying the same word: the refusal's
            # directions still cross it. No ``keeping`` here — a service quotes the
            # nickname (``{value!r}``), and quoted text is data it never rewrites.
            #
            # THE POOLS ARE ASKED ABOUT AGAIN HERE, after the service — M17.2, and it is
            # required rather than tidy. A refusal from ``grant_on`` rolls the session
            # back, so this dialog has to be composed from what the database says
            # AFTERWARDS; ``_add_user_form`` does that in fresh queries and reads no
            # object this route was holding. It is also the one refusal whose honest
            # answer is "there is no room at all", which renders the dialog with no form
            # rather than with a message under the nickname.
            await _add_user_form(
                request, session, nickname=typed, error=wording.for_the_page(exc.message)
            ),
            # 422 rather than 200, and htmx is configured in static/app.js to swap
            # this one status: an invalid form is not a success, and saying so is
            # what keeps the failure banner from firing on it as well.
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    names = [user.nickname for user in created.users]
    base = request.app.state.settings.public_base_url
    return _mutation(
        request,
        dialog="panel/added_dialog.html",
        toast=(f"{names[0]} added" if len(names) == 1 else f"{len(names)} users added"),
        keeping=names[0] if len(names) == 1 else None,
        # Only ``users-created``. It routes the console to Users (see the listener
        # on #main in pages/console.html), and the screen it lands on renders the
        # table fresh — so also firing ``users-changed`` would start a second
        # refresh of a table that is about to be replaced under it.
        events="users-created",
        context={
            "added": [
                {"user": user, "handed": await console.links_for(session, base, user)}
                for user in created.users
            ],
            "user_ids": [user.id for user in created.users],
            "pending": await _pending_rows(session, created.node_ids),
            # What the links do right now, BEFORE any node is reached: the rows below it
            # replace it with a fresh reading after every node they apply.
            "works": await console.where_their_link_works(
                session, [user.id for user in created.users]
            ),
        },
    )


async def _pending_rows(session: AsyncSession, node_ids: list[str]) -> list[dict]:
    """The nodes an add will reach, as the rows the dialog draws before reaching them."""
    named = {
        node.id: node.name
        for node in await nodes.list_nodes(session)
        if node.id in set(node_ids)
    }
    return [{"id": node_id, "name": named.get(node_id, node_id)} for node_id in node_ids]


@router.post("/reach", response_class=HTMLResponse)
async def reach_node(
    request: Request,
    node: list[str] = Form(default_factory=list),
    user: list[str] = Form(default_factory=list),
    session: AsyncSession = Depends(session_dependency),
):
    """Apply ONE node through the fan-out, and answer with its row — M32.

    Pressed three ways, all with the same meaning: by the add dialog for each node its new
    users were given (``node`` carries the ones still to do, first is applied now), by a
    row's retry, and by the "Apply <node>" button in the not-pushed block inside the link
    dialog. Always ``onboarding.reach``, so always ``only_if_serving``: nothing on this
    path puts a node into service — that is the Nodes screen's apply, and a node not
    serving is reported here and left alone.

    The answer is the node's result row, then — when ``node`` named more — the next
    node's pending row, which asks for itself the moment it is swapped in; so the dialog
    reaches its nodes one after another with each result on screen as it lands. When
    ``user`` is given (the add dialog), the line saying where their link works is
    re-measured and swapped out of band after every node.

    The row's sentence is composed from the failure's KIND only, after the node's NAME the
    row already shows (``onboarding.why_not_reached_after_its_name``): a failure's own
    message can carry an upstream checker's output, which is known to quote the node's
    private key. The Nodes screen's
    apply is where the full reason is read, and every sentence ends there.
    """
    if not node:
        return HTMLResponse("")
    this, rest = node[0], node[1:]
    outcome = await onboarding.reach(session, [this])
    name = outcome.names.get(this, this)
    kind = outcome.why_failed.get(this)
    response = TEMPLATES.TemplateResponse(
        request,
        "panel/reach_step.html",
        {
            "row": {
                "id": this,
                "name": name,
                "ok": this in outcome.nodes_updated,
                "why": (
                    wording.for_the_page(onboarding.why_not_reached_after_its_name(kind))
                    if kind
                    else None
                ),
                "retry": kind in onboarding.RETRYABLE,
            },
            "pending": await _pending_rows(session, rest),
            "user_ids": user,
            "works": (
                await console.where_their_link_works(session, user) if user else None
            ),
        },
    )
    # The screens behind the dialog re-read themselves: a node that took its
    # configuration leaves the not-pushed block, and its row's config cell changes.
    response.headers["HX-Trigger"] = "nodes-changed"
    return response


@router.get("/users/{user_id}/subscription", response_class=HTMLResponse)
async def user_subscription(
    user_id: str, request: Request, session: AsyncSession = Depends(session_dependency),
    link_id: str | None = None,
):
    """Show the URL or URLs to send this user, in its own dialog.

    On demand rather than as a column in the users table: the table is the page the
    operator leaves open, and a live bearer credential should not sit on screen — or
    in a screenshot — the whole time. UI-PATTERNS §9 gives the URL its own dialog with
    a copy button for exactly this reason.
    """
    user = await users.get_user(session, user_id)
    if link_id:
        return await _link_result(request, session, user_id, link_id)
    return TEMPLATES.TemplateResponse(
        request,
        "panel/subscription_dialog.html",
        {
            "user": user,
            "link_label": None,
            "handed": await console.links_for(
                session, request.app.state.settings.public_base_url, user, link_id
            ),
            # Read fresh here, like everything else in this dialog: a link shown an hour
            # after the user was added is a link to a fleet that has moved since, and the
            # question "does every serving host hold what we would give it" has to be
            # answered now rather than remembered from the exchange that created them.
            # The same block the screens draw (M32), with its buttons answering inside
            # this dialog rather than closing it — see ``panel/not_pushed.html``.
            "not_pushed": console.not_pushed(
                await console.nodes_missing_what_they_would_be_given(session)
            ),
            "in_dialog": True,
        },
    )


async def _user_links_dialog(
    request, session, user_id, *, toast=None, warning=None, error=None,
    error_field=None, values=None, changed=False, created=False,
):
    user = await users.get_user(session, user_id)
    issued = await links.list_links(session, user_id)
    context = {
        **await access_dialogs.profile(session, user),
        "issued": issued, "created": created,
        "active_count": sum(link.is_active for link in issued),
        "csrf_token": _limit_form_token(request),
        "default_limit": await links.default_limit(session),
        "warning": wording.for_the_page(warning) if warning else None,
        "error": wording.for_the_page(error) if error else None,
        "error_field": error_field, "values": values or {},
    }
    if changed or error:
        return _mutation(
            request, dialog="panel/user_links_dialog.html", context=context,
            toast=toast, banner=warning,
            events=("users-created" if created else _ACCESS_EVENTS) if changed else None,
            status_code=422 if error else 200,
        )
    return TEMPLATES.TemplateResponse(request, "panel/user_links_dialog.html", context)


@router.get("/users/{user_id}/links", response_class=HTMLResponse)
async def user_links_dialog(
    user_id: str, request: Request, session: AsyncSession = Depends(session_dependency),
):
    return await _user_links_dialog(request, session, user_id)


@router.post("/users/{user_id}/links", response_class=HTMLResponse)
async def add_user_link(
    user_id: str, request: Request, label: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    try:
        link, reached = await links.create_link(session, user_id, label=label, unique_label=True)
    except DomainError as exc:
        await session.rollback()
        return await _user_links_dialog(
            request, session, user_id, error=exc.message,
            error_field="label", values={"label": label},
        )
    message = f"{link.label} added for {link.user.nickname}"
    if reached.nodes_failed:
        message += "; " + "; ".join(reached.clauses())
    elif not reached.nodes_updated:
        message += "; no serving node is available to this user, so its configuration is empty"
    return await _user_links_dialog(
        request, session, user_id, changed=True,
        toast=message if reached.complete else None,
        warning=message if reached.nodes_failed else None,
    )


def _limit_form_token(request: Request) -> str:
    if "limit_form_token" not in request.session:
        request.session["limit_form_token"] = secrets.token_urlsafe(32)
    return request.session["limit_form_token"]


def _verify_limit_form(request: Request, csrf_token: str = Form("")) -> None:
    expected = request.session.get("limit_form_token")
    if not expected or not csrf_token.isascii() or not secrets.compare_digest(expected, csrf_token):
        raise HTTPException(status_code=403, detail="Reopen the link limit form and try again.")


_ACCESS_EVENTS = "users-changed, keys-changed, nodes-changed"


def _submitted_scope(form) -> access.UserScope:
    return access.UserScope(
        all_public="allPublic" in form,
        public_ids=form.getlist("public_ids"), private_ids=form.getlist("private_ids"),
    )


@router.post("/users/new", response_class=HTMLResponse, dependencies=[Depends(_verify_limit_form)])
async def save_scoped_user(
    request: Request, session: AsyncSession = Depends(session_dependency),
):
    form = await request.form()
    submitted = str(form.get("name", ""))
    name = submitted.strip()
    scope = _submitted_scope(form)
    checking_name = True
    try:
        await access_dialogs.check_name(session, name)
        checking_name = False
        outcome = await onboarding.add_users(session, nicknames=[name], scope=scope)
    except DomainError as exc:
        await session.rollback()
        context = await _add_user_form(
            request, session, nickname=submitted, scope=scope,
            error=wording.for_the_page(exc.message),
        )
        context["name_error"] = checking_name
        return TEMPLATES.TemplateResponse(
            request, "panel/add_user_dialog.html", context, status_code=422
        )
    warning = await access_dialogs.pending_warning(session, list(outcome.nodes_failed))
    return await _user_links_dialog(
        request, session, outcome.users[0].id, changed=True, created=True,
        toast=None if warning else f"User saved · {name}", warning=warning,
    )


@router.get("/users/{user_id}/access", response_class=HTMLResponse)
async def user_access_dialog(
    request: Request, user_id: str, session: AsyncSession = Depends(session_dependency),
):
    user = await users.get_user(session, user_id)
    return TEMPLATES.TemplateResponse(request, "panel/add_user_dialog.html", {
        **await access_dialogs.profile(session, user), "csrf_token": _limit_form_token(request),
    })


@router.post("/users/{user_id}/access", response_class=HTMLResponse,
             dependencies=[Depends(_verify_limit_form)])
async def save_user_access(
    request: Request, user_id: str, session: AsyncSession = Depends(session_dependency),
):
    scope = _submitted_scope(await request.form())
    try:
        results = await access.update_user_scope(session, user_id, scope)
    except DomainError as exc:
        user = await users.get_user(session, user_id)
        return TEMPLATES.TemplateResponse(request, "panel/add_user_dialog.html", {
            **await access_dialogs.profile(session, user), "csrf_token": _limit_form_token(request),
            "scope": scope, "error": wording.for_the_page(exc.message),
        }, status_code=422)
    failed = [n for n, err in results.items() if err]
    warning = await access_dialogs.pending_warning(session, failed)
    return await _user_links_dialog(
        request, session, user_id, changed=True,
        toast=None if warning else "Node access updated", warning=warning,
    )


async def _link_form(request, session, user_id, link_id=None, *, error=None, form=None):
    user = await users.get_user(session, user_id)
    selected = await links.get_link(session, user_id, link_id) if link_id else None
    if not user.is_active or (selected and not selected.is_active):
        return await _user_links_dialog(
            request, session, user_id, error="This user or link is no longer active."
        )
    context = await access_dialogs.profile(session, user, selected)
    if form is not None:
        context.update(inherit=form.get("scope") == "public", picked=form.getlist("node"))
    at_limit = False
    if not selected:
        limit = user.effective_link_limit
        if limit is None:
            error = error or "the default link limit is unavailable"
        else:
            issued = await links.list_links(session, user_id)
            at_limit = sum(link.is_active for link in issued) >= limit
    return TEMPLATES.TemplateResponse(request, "panel/link_scope_dialog.html", {
        **context, "csrf_token": _limit_form_token(request),
        "at_limit": at_limit,
        "error": wording.for_the_page(error) if error else None,
    }, status_code=422 if error else 200)


@router.get("/users/{user_id}/links/new", response_class=HTMLResponse)
async def new_link_dialog(
    request: Request, user_id: str, session: AsyncSession = Depends(session_dependency),
):
    return await _link_form(request, session, user_id)


@router.get("/users/{user_id}/links/{link_id}/access", response_class=HTMLResponse)
async def edit_link_dialog(
    request: Request, user_id: str, link_id: str,
    session: AsyncSession = Depends(session_dependency),
):
    return await _link_form(request, session, user_id, link_id)


@router.post("/users/{user_id}/links/new", response_class=HTMLResponse,
             dependencies=[Depends(_verify_limit_form)])
async def create_scoped_link(
    request: Request, user_id: str, session: AsyncSession = Depends(session_dependency),
):
    return await _save_link_scope(request, session, user_id)


@router.post("/users/{user_id}/links/{link_id}/access", response_class=HTMLResponse,
             dependencies=[Depends(_verify_limit_form)])
async def save_link_access(
    request: Request, user_id: str, link_id: str,
    session: AsyncSession = Depends(session_dependency),
):
    return await _save_link_scope(request, session, user_id, link_id)


async def _save_link_scope(request, session, user_id, link_id=None):
    form = await request.form()
    try:
        if form.getlist("scope") == ["pick"]:
            node_ids = form.getlist("node")
        elif form.getlist("scope") == ["public"] and "node" not in form:
            node_ids = None
        else:
            raise DomainError("Choose how this link gets node access.")
        if link_id:
            results = await access.update_link_scope(session, user_id, link_id, node_ids=node_ids)
            failed = [n for n, err in results.items() if err]
            message = "Link access updated"
        else:
            link, reached = await links.create_link(
                session, user_id, label=None, node_ids=node_ids
            )
            link_id = link.id
            failed = list(reached.nodes_failed)
            message = "Link created"
    except DomainError as exc:
        await session.rollback()
        return await _link_form(request, session, user_id, link_id, error=exc.message, form=form)
    return await _link_result(
        request, session, user_id, link_id, toast=message,
        warning=await access_dialogs.pending_warning(session, failed),
    )


async def _link_result(request, session, user_id, link_id, *, toast=None, warning=None):
    selected = await links.get_link(session, user_id, link_id)
    if not selected.is_active:
        return await _user_links_dialog(
            request, session, user_id, error="This link is no longer active."
        )
    context = {
        **await access_dialogs.profile(session, selected.user, selected),
        "handed": await console.links_for(
            session, request.app.state.settings.public_base_url, selected.user, link_id
        ),
        "not_pushed": console.not_pushed(
            await console.nodes_missing_what_they_would_be_given(session)
        ),
        "in_dialog": True, "warning": warning,
    }
    template = "panel/link_result_dialog.html"
    if toast:
        return _mutation(
            request, dialog=template, context=context, events=_ACCESS_EVENTS,
            toast=None if warning else toast, banner=warning,
        )
    return TEMPLATES.TemplateResponse(request, template, context)


@router.post("/users/{user_id}/link-limit", response_class=HTMLResponse,
             dependencies=[Depends(_verify_limit_form)])
async def set_user_link_limit(
    user_id: str, request: Request, link_limit: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    try:
        limit = _parse_link_limit(link_limit) if link_limit.strip() else None
        await links.set_limit(session, user_id, limit)
    except DomainError as exc:
        await session.rollback()
        return await _user_links_dialog(
            request, session, user_id, error=exc.message,
            error_field="link_limit", values={"link_limit": link_limit},
        )
    if not request.headers.get("HX-Request"):
        return RedirectResponse("/panel/users", status_code=303)
    user = await users.get_user(session, user_id)
    return await _user_links_dialog(
        request, session, user_id, toast=f"link limit saved for {user.nickname}", changed=True,
    )


@router.get("/users/{user_id}/links/{link_id}/revoke", response_class=HTMLResponse)
async def revoke_link_dialog(
    user_id: str, link_id: str, request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    return TEMPLATES.TemplateResponse(request, "panel/revoke_link_dialog.html", {
        "user": await users.get_user(session, user_id),
        "link": await links.get_link(session, user_id, link_id),
    })


@router.post("/users/{user_id}/links/{link_id}/revoke", response_class=HTMLResponse)
async def revoke_link(
    user_id: str, link_id: str, request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    link = await links.get_link(session, user_id, link_id)
    label = link.label
    outcome = await links.revoke_link(session, user_id, link_id)
    return await _user_links_dialog(
        request, session, user_id, changed=True,
        toast=f"{label} revoked" if outcome.confirmed else None,
        warning=None if outcome.confirmed else outcome.summary(),
    )


@router.get("/users/{user_id}/revoke", response_class=HTMLResponse)
async def revoke_user_dialog(
    user_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    """The confirmation. UI-PATTERNS §3: destructive actions confirm in a dialog."""
    return TEMPLATES.TemplateResponse(
        request,
        "panel/revoke_dialog.html",
        {"user": await users.get_user(session, user_id)},
    )


@router.post("/users/{user_id}/revoke", response_class=HTMLResponse)
async def revoke_user(
    user_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Revoke everywhere, and report the honest outcome — including partial success.

    The nickname is read BEFORE the revocation so the message names the person even
    if the revocation path detaches the row.

    A complete revocation gets a toast. An incomplete one gets a BANNER instead, and
    the difference is deliberate: a revocation that could not reach every node leaves
    somebody still connected, and a message that removes itself after 2200ms is the
    wrong carrier for that. The banner stays until the next successful action.

    ``confirmed`` AND NOT ``complete`` DECIDES WHICH — M23, found by pressing the button
    twice on the real hosts. The first press failed honestly on a node it could not
    update; the second answered *"kolya revoked — link is dead"*, because the credential
    rows were gone by then and a fan-out with nothing to push cannot fail. Pressing again
    after a failure is the natural gesture of an operator cutting somebody off in a hurry,
    and this is the one sentence in the console that must never be the reassuring one by
    accident. The second press is a banner now, carrying the service's own account of
    what a press that changed nothing can and cannot tell them.
    """
    user = await users.get_user(session, user_id)
    nickname = user.nickname
    outcome = await revocation.revoke_user(session, user_id=user_id)
    return _mutation(
        request,
        toast=f"{nickname} revoked — all links are dead" if outcome.confirmed else None,
        banner=None if outcome.confirmed else outcome.summary(),
        events="users-changed",
        keeping=nickname,
    )


# --- Audit log (M10.4) -------------------------------------------------------

@router.get("/audit", response_class=HTMLResponse)
async def audit_screen(request: Request, session: AsyncSession = Depends(session_dependency)):
    """Show operator changes with their UTC timestamps, newest first."""
    entries = await console.trail_entries(session)
    return _screen(
        request,
        screen="panel/screens/audit.html",
        current="audit",
        title="Audit log",
        subtitle="what you changed, and when — never who connected to what",
        context={
            "entries": wording.the_trail(entries),
            # The screen's three standing sentences — the lead, the empty state and
            # the footnote — composed in ``services/console.py`` like every other piece
            # of console prose, so the tests assert a constant rather than a copy of the
            # words. The last one is derived from this process's own retention setting
            # and sweep interval, so it cannot go false the day either moves.
            "records": console.TRAIL_WHAT_IT_HOLDS,
            "nothing_yet": console.TRAIL_NOTHING_YET,
            "window": console.trail_window(
                request.app.state.settings, shown=len(entries)
            ),
        },
    )


# --- Settings (M10.2) --------------------------------------------------------

def _parse_link_limit(value: str) -> int:
    digits = value.strip()
    if not digits.isascii() or not digits.isdecimal() or len(digits.lstrip("0")) > 10:
        raise DomainError("the link limit must be a whole number from 1 to 2147483647")
    return int(digits.lstrip("0") or "0")


@router.post("/settings/link-limit", response_class=HTMLResponse,
             dependencies=[Depends(_verify_limit_form)])
async def save_default_link_limit(
    request: Request, link_limit: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    error = None
    try:
        await links.set_default_limit(session, _parse_link_limit(link_limit))
    except DomainError as exc:
        await session.rollback()
        error = exc.message
    if not error and not request.headers.get("HX-Request"):
        return RedirectResponse("/panel/settings", status_code=303)
    return TEMPLATES.TemplateResponse(request, "panel/default_link_limit.html", {
        "csrf_token": _limit_form_token(request),
        "default_limit": await links.default_limit(session), "error": error, "saved": not error,
    }, status_code=422 if error else 200)


@router.get("/settings", response_class=HTMLResponse)
async def settings_screen(
    request: Request, session: AsyncSession = Depends(session_dependency)
) -> Response:
    """Show the stored link default alongside the running process configuration."""
    settings = request.app.state.settings
    return _screen(
        request,
        screen="panel/screens/settings.html",
        current="settings",
        title="Settings",
        subtitle=(
            "what this control plane is running with, and where each value is changed"
        ),
        context={
            "configuration": console.settings_rows(settings),
            "csrf_token": _limit_form_token(request),
            "default_limit": await links.default_limit(session),
            "admins": console.admin_rows(settings),
            # The screen's three standing sentences, handed over rather than written
            # in the template, for the reason every other console sentence lives in
            # ``services/console.py``: they are the panel's claims about what it can
            # and cannot do with a value, and a test asserts them against the constant
            # rather than against a copy of the words.
            "read_at_boot": console.SETTINGS_READ_AT_BOOT,
            "secrets_withheld": console.SETTINGS_SECRETS_WITHHELD,
            "one_operator": console.ONE_OPERATOR,
        },
    )


# --- routing: which sites leave an entry from its own address (M34) --------------------
#
# One screen and one node dialog. The screen shows the LISTS — sources, versions, the
# owner's entries, a held update's diff — and never their use: nothing on it, and nothing
# any route below reads, counts what a user reached.


async def _routing_context(request: Request, session: AsyncSession) -> dict:
    """What the Routing screen and its refresh draw, read once so the two agree."""
    settings = request.app.state.settings
    view = await routing.screen(session, settings)
    drift = {}
    for entry in view.switched_on:
        drift[entry.id] = await console.drift_of(session, await nodes.get_node(session, entry.id))
    return {
        "routing": view,
        "drift": drift,
        "in_sync": console.IN_SYNC,
        "schedule": routing_refresh.schedule_line(settings),
        "last_run": await routing_refresh.last_run_on(session),
        "fetching": request.app.state.routing_fetch.running,
        "owner_lists": [
            (OwnerList.ALWAYS, routing.LIST_NAMES[OwnerList.ALWAYS], view.always),
            (OwnerList.NEVER, routing.LIST_NAMES[OwnerList.NEVER], view.never),
        ],
    }


@router.get("/routing", response_class=HTMLResponse)
async def routing_screen(request: Request, session: AsyncSession = Depends(session_dependency)):
    """Routing — the lists that decide which sites an entry opens from its own address."""
    return _screen(
        request,
        screen="panel/screens/routing.html",
        current="routing",
        title="Routing",
        subtitle=(
            "which sites an entry opens from its own Russian address instead of through "
            "the hop, and the lists that say so"
        ),
        context=await _routing_context(request, session),
    )


@router.get("/routing/body", response_class=HTMLResponse)
async def routing_body(request: Request, session: AsyncSession = Depends(session_dependency)):
    """The screen's content on its own, for the refresh after a change or during a fetch."""
    return TEMPLATES.TemplateResponse(
        request, "panel/routing_body.html", await _routing_context(request, session)
    )


@router.post("/routing/fetch", response_class=HTMLResponse)
async def routing_fetch(request: Request):
    """Start fetching every source that is on, BESIDE this request rather than in it.

    A fetch can take a list host's whole timeout per source, and a page that waits for
    it is a page an operator reloads mid-run. The answer comes back at once; the screen
    polls while the run is going and redraws from the rows it writes. Nothing is applied:
    a fetch changes the lists, and "apply" is a separate press.
    """
    started = request.app.state.routing_fetch.start(
        request.app.state.database, request.app.state.settings
    )
    return _mutation(
        request,
        toast=(
            "fetching the routing lists — this screen updates when it is done"
            if started
            else "a fetch is already running"
        ),
        events="routing-changed",
    )


@router.post("/routing/apply", response_class=HTMLResponse)
async def routing_apply(request: Request, session: AsyncSession = Depends(session_dependency)):
    """Apply every entry with the switch on whose config differs from what it holds.

    What the nightly run does after its fetch, pressed by hand. Each apply restarts that
    entry's proxy, which drops anyone connected through it for a second or two.
    """
    applied = await routing_refresh.apply_changed(session)
    if not applied:
        return _mutation(
            request,
            notice="every entry with direct sites on already holds what the lists say",
            events="routing-changed, nodes-changed",
        )
    failed = [a for a in applied if a.failure]
    if failed:
        return _mutation(
            request,
            banner="; ".join(f"{a.node} was not updated: {a.failure}" for a in failed),
            events="routing-changed, nodes-changed",
        )
    return _mutation(
        request,
        toast="applied " + ", ".join(a.node for a in applied),
        events="routing-changed, nodes-changed",
    )


@router.get("/routing/sources/new", response_class=HTMLResponse)
async def routing_source_dialog(request: Request):
    return TEMPLATES.TemplateResponse(
        request, "panel/routing_source_dialog.html", {"values": {"enabled": True}, "error": None}
    )


@router.post("/routing/sources", response_class=HTMLResponse)
async def routing_add_source(
    request: Request,
    name: str = Form(""),
    url: str = Form(""),
    enabled: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    """Add a source by name and https address. Nothing is fetched until "fetch now"."""
    values = {"name": name.strip(), "url": url.strip(), "enabled": bool(enabled)}
    try:
        source = await routing.add_source(
            session, name=values["name"], url=values["url"], enabled=values["enabled"]
        )
    except DomainError as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "panel/routing_source_dialog.html",
            {"values": values, "error": wording.for_the_page(exc.message)},
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return _mutation(
        request,
        toast=f"source {source.name} added — press fetch now to read it",
        keeping=source.name,
        events="routing-changed",
    )


@router.post("/routing/suggestions", response_class=HTMLResponse)
async def routing_add_suggestion(
    request: Request,
    name: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    try:
        source = await routing.add_suggested(
            session, name=name, settings=request.app.state.settings
        )
    except DomainError as exc:
        return _mutation(request, banner=exc.message, banner_label="refused")
    return _mutation(
        request,
        toast=f"source {source.name} added — press fetch now to read it",
        keeping=source.name,
        events="routing-changed",
    )


@router.post("/routing/sources/{source_id}/switch", response_class=HTMLResponse)
async def routing_switch_source(
    source_id: str,
    request: Request,
    enabled: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    source = await routing.switch_source(session, source_id, enabled=enabled == "on")
    return _mutation(
        request,
        toast=f"source {source.name} switched {'on' if source.enabled else 'off'} — "
        "apply the entries to carry it",
        keeping=source.name,
        events="routing-changed",
    )


@router.get("/routing/sources/{source_id}/remove", response_class=HTMLResponse)
async def routing_remove_dialog(
    source_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    return TEMPLATES.TemplateResponse(
        request,
        "panel/routing_remove_dialog.html",
        {"source": await routing.get_source(session, source_id)},
    )


@router.post("/routing/sources/{source_id}/remove", response_class=HTMLResponse)
async def routing_remove_source(
    source_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    name = await routing.remove_source(session, source_id)
    return _mutation(
        request,
        toast=f"source {name} removed — apply the entries to carry it",
        keeping=name,
        events="routing-changed",
    )


@router.post("/routing/updates/{version_id}/approve", response_class=HTMLResponse)
async def routing_approve(
    version_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Put a held update into force. Entries carry it at their next apply."""
    try:
        source = await routing.approve(session, version_id)
    except DomainError as exc:
        return _mutation(request, banner=exc.message, banner_label="refused",
                         events="routing-changed")
    return _mutation(
        request,
        toast=f"the held update to {source.name} is in force — apply the entries to carry it",
        keeping=source.name,
        events="routing-changed",
    )


@router.post("/routing/updates/{version_id}/reject", response_class=HTMLResponse)
async def routing_reject(
    version_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Refuse a held update: the version in force stays, and this one is not asked again."""
    try:
        source = await routing.reject(session, version_id)
    except DomainError as exc:
        return _mutation(request, banner=exc.message, banner_label="refused",
                         events="routing-changed")
    return _mutation(
        request,
        toast=f"the held update to {source.name} was rejected — the list in force stays",
        keeping=source.name,
        events="routing-changed",
    )


@router.get("/routing/entries/new", response_class=HTMLResponse)
async def routing_entry_dialog(request: Request):
    return TEMPLATES.TemplateResponse(
        request, "panel/routing_entry_dialog.html", {"values": {}, "error": None}
    )


@router.post("/routing/entries", response_class=HTMLResponse)
async def routing_add_entry(
    request: Request,
    which: str = Form(""),
    value: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    """Add a destination to *always direct* or *never direct*; a refusal stays in the dialog."""
    values = {"which": which, "value": value.strip()}
    try:
        chosen = OwnerList(which)
        entry = await routing.add_owner_entry(session, which=chosen, value=value)
    except (ValueError, DomainError) as exc:
        message = exc.message if isinstance(exc, DomainError) else "choose one of the two lists."
        return TEMPLATES.TemplateResponse(
            request,
            "panel/routing_entry_dialog.html",
            {"values": values, "error": wording.for_the_page(message)},
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return _mutation(
        request,
        toast=f"{entry.value} added to {routing.LIST_NAMES[chosen]} — apply the entries "
        "to carry it",
        events="routing-changed",
    )


@router.get("/routing/entries/{entry_id}/edit", response_class=HTMLResponse)
async def routing_edit_dialog(
    entry_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    entry = await routing.owner_entry(session, entry_id)
    return TEMPLATES.TemplateResponse(
        request, "panel/routing_entry_dialog.html",
        {"entry": entry, "values": {"which": entry.list, "value": entry.value}},
    )


@router.post("/routing/entries/{entry_id}/edit", response_class=HTMLResponse)
async def routing_edit_entry(
    entry_id: str, request: Request, which: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    entry = await routing.owner_entry(session, entry_id)
    try:
        await routing.move_owner_entry(session, entry_id, OwnerList(which))
    except (ValueError, Conflict) as exc:
        message = exc.message if isinstance(exc, Conflict) else "choose one of the two lists."
        return TEMPLATES.TemplateResponse(
            request, "panel/routing_entry_dialog.html",
            {"entry": entry, "values": {"which": which, "value": entry.value},
             "error": wording.for_the_page(message)},
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return _mutation(
        request, toast=f"{entry.value} on {routing.LIST_NAMES[entry.list]} — apply entries",
        events="routing-changed",
    )


@router.post("/routing/entries/{entry_id}/remove", response_class=HTMLResponse)
async def routing_remove_entry(
    entry_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    entry = await routing.remove_owner_entry(session, entry_id)
    return _mutation(
        request,
        toast=f"{entry.value} removed from {routing.LIST_NAMES[entry.list]} — apply the "
        "entries to carry it",
        events="routing-changed",
    )


@router.post("/routing/lookup", response_class=HTMLResponse)
async def routing_lookup(
    request: Request,
    destination: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    """Where an entry with the switch on would send one destination. Answers; records nothing.

    Not logged, not audited and not stored: a lookup is a question about the lists, and a
    record of the destinations an owner asked about would be the start of the record this
    feature must never keep.
    """
    return TEMPLATES.TemplateResponse(
        request,
        "panel/routing_lookup.html",
        {"verdict": await routing.where(session, destination)},
    )


async def _owner_dialog_context(session, node, *, error: str | None) -> dict:
    people = await console.owner_choices(session)
    return {
        "apply_hosts": await console.owner_apply_hosts(session, node.id),
        "additional": await console.additional_recipients(session, node),
        "node": node,
        "users": [user for user in people if user.revoked_at is None],
        "revoked_owner": next(
            (u for u in people if u.id == node.owner_user_id and u.revoked_at is not None), None
        ),
        "error": error,
    }


@router.get("/nodes/{node_id}/owner", response_class=HTMLResponse)
async def node_owner_dialog(
    node_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    """Who receives a node: everyone, or one user."""
    node = await console.owner_dialog_node(session, node_id)
    return TEMPLATES.TemplateResponse(
        request,
        "panel/node_owner_dialog.html",
        await _owner_dialog_context(session, node, error=None),
    )


@router.post("/nodes/{node_id}/owner", response_class=HTMLResponse)
async def set_node_owner(
    node_id: str,
    request: Request,
    session: AsyncSession = Depends(session_dependency),
):
    """Give a node to one user or back to everyone; a refusal stays in the dialog."""
    try:
        choices = (await request.form()).getlist("owner")
        if len(choices) != 1 or not isinstance(choices[0], str) or not choices[0].strip():
            raise DomainError("Choose everyone or one active user.")
        node = await nodes.set_owner(
            session, node_id=node_id, owner_user_id=None if choices[0] == "everyone" else choices[0]
        )
    except DomainError as exc:
        # The service may have deleted and granted before refusing; none of it stands.
        await session.rollback()
        node = await console.owner_dialog_node(session, node_id)
        return TEMPLATES.TemplateResponse(
            request,
            "panel/node_owner_dialog.html",
            await _owner_dialog_context(
                session, node, error=wording.for_the_page(exc.message)
            ),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    hosts = await console.owner_apply_hosts(session, node_id)
    return _mutation(
        request,
        toast=f"{node.name} is now {'private' if node.owner_user_id else 'public'}"
        + (f" — apply {' and '.join(hosts)} to update credentials" if hosts else ""),
        keeping=node.name,
        events="nodes-changed",
    )


@router.get("/nodes/{node_id}/direct", response_class=HTMLResponse)
async def node_direct_dialog(
    node_id: str, request: Request, session: AsyncSession = Depends(session_dependency)
):
    """A node's direct-sites switch, with its entry-side resolver."""
    node = await nodes.get_node(session, node_id)
    return TEMPLATES.TemplateResponse(
        request,
        "panel/node_direct_dialog.html",
        await _direct_dialog_context(session, node, values={}, error=None),
    )


async def _direct_dialog_context(session, node, *, values: dict, error: str | None) -> dict:
    lists = await routing.lists_in_force(session)
    return {
        "node": node,
        "has_hop": await relay.has_routing_hop(session, node.id),
        "size": lists.size(),
        "sources_on": [name for name, _ in lists.sources],
        "values": values,
        "error": error,
    }


@router.post("/nodes/{node_id}/direct", response_class=HTMLResponse)
async def set_node_direct(
    node_id: str,
    request: Request,
    on: str = Form(""),
    resolver: str = Form(""),
    session: AsyncSession = Depends(session_dependency),
):
    """Switch a node's direct sites on or off. Changes the record; the next apply carries it."""
    node = await nodes.get_node(session, node_id)
    has_hop = await relay.has_routing_hop(session, node.id)
    try:
        node = await routing.set_direct_routing(
            session, node_id=node_id, on=bool(on), resolver=resolver, has_hop=has_hop
        )
    except DomainError as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "panel/node_direct_dialog.html",
            await _direct_dialog_context(
                session,
                node,
                values={"on": bool(on), "resolver": resolver.strip()},
                error=wording.for_the_page(exc.message),
            ),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return _mutation(
        request,
        toast=f"direct sites switched {'on' if node.direct_routing else 'off'} for "
        f"{node.name} — apply it to carry the change",
        keeping=node.name,
        events="nodes-changed routing-changed",
    )
