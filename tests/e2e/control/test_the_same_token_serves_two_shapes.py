"""Two representations, one token, one route — backlog item 27.

WHAT: the delivery endpoint's second shape (``?format=client-config-file``) and the
      four properties it must not break.
WHY:  the charter calls "how does a protocol with no URI form reach a phone in one
      link" the largest open question of phase 1, and says it is a product decision.
      The owner made it on 2026-08-09: option (b), per-client config files behind the
      SAME token. "Same token" is the whole constraint — a second token or a second
      route would mean thirty users re-importing something, which is precisely what
      this product promises never to require, and every rule that protects the token in
      the path is written for one route.
HOW:  driven exactly as a user's client drives it: anonymous GETs against
      ``/sub/{token}``, with and without the parameter. The operator's setup goes
      through the panel, since that is where an owner does it.

Boundary: real control + postgres + caddy. No node, no tunnel: what is proven is which
bytes the endpoint hands over and what it refuses to say. Whether a client accepts the
file is the owner's field check, and whether the upstream tool parses it is
tests/edge/test_upstream_validation.py.
"""

import base64
import io
import re
import uuid
import zipfile
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from tests.control._panel_dom import dom, one

OPERATOR = {"username": "owner", "password": "e2e-operator-password"}

# The console asks with htmx, and since M9.6 nothing here answers a header-less POST
# with a redirect to a page: the pre-redesign panel those two branches existed for is
# gone.
HTMX = {"HX-Request": "true"}
CONFIG_FILE_FORMAT = "client-config-file"

# Distinct per scenario. NOT used to identify this run's own entries, though — see
# ``mine_in``: a port is fixed in the source, so it identifies the scenario and not the
# RUN, and two runs against one stack would both match.
REALITY_PORT = 8471
AWG_PORT_SHAPES = 51931
AWG_PORT_UNTOUCHED = 51932

# How many users a user-facing row of this transport may hand an address to — M17. The
# stand is WARM: every scenario in this directory adds users to one control plane and
# none are removed, so a pool is measured against a fleet that only grows. Low thousands
# against a /20 tunnel for that reason — the number is a ceiling on people, not a
# resource, and a pool that only just fitted would turn this file red on the day an
# unrelated scenario adds a user.
POOL_SIZE = 2000


@pytest.fixture
def unique() -> str:
    return uuid.uuid4().hex[:8]


@pytest.fixture
async def operator(client):
    response = await client.post("/panel/login", data=OPERATOR)
    assert response.status_code == 303, response.text
    return client


def awg_params(port: int, address: str, peer: str) -> dict[str, str]:
    """A config-file transport's operator-supplied parameters, as form fields.

    Values are arbitrary but fixed, and the tunnel networks are RFC 1918 — the
    transport's own model enforces private ranges, not this file.
    """
    return {
        "port": str(port),
        "tunnel_address": address,
        "peer_tunnel_address": peer,
        # M17's box, which the enable form renders for exactly the transports that give
        # every user their own address. It is named for its group like every other box on
        # that form, so the caller's own ``f"{chosen}-{key}"`` mapping carries it without
        # knowing it is not a parameter of the transport.
        "pool_size": str(POOL_SIZE),
        "mtu": "1280",
        "junk_packet_count": "4",
        "junk_packet_min_size": "40",
        "junk_packet_max_size": "80",
        "init_packet_magic_header": "1020327352",
        "response_packet_magic_header": "2060487442",
        "underload_packet_magic_header": "3679305607",
        "transport_packet_magic_header": "1436947798",
    }


async def node_with(operator, *, name: str, address: str, country: str, transport: dict) -> str:
    """A serving node running one transport, created and switched on from the panel.

    200 is the success assertion on all three: every one of these refuses at 422 with its
    dialog re-rendered, so a refusal cannot be read as a success. The enable form names
    every box for its transport's GROUP — the dialog renders one group per transport and
    hides all but the chosen one, and a hidden input is still submitted — so the prefix is
    added here rather than written into each caller's parameter mapping.
    """
    created = await operator.post(
        "/panel/nodes",
        data={"name": name, "address": address, "location_label": country},
        headers=HTMX,
    )
    assert created.status_code == 200, created.text
    node_id = next(
        node["id"] for node in (await operator.get("/api/nodes")).json() if node["name"] == name
    )

    chosen = transport["transport_name"]
    enabled = await operator.post(
        f"/panel/nodes/{node_id}/transports",
        data={
            key if key == "transport_name" else f"{chosen}-{key}": value
            for key, value in transport.items()
        },
        headers=HTMX,
    )
    assert enabled.status_code == 200, enabled.text

    state = await operator.post(
        f"/panel/nodes/{node_id}/state", data={"state": "active"}, headers=HTMX
    )
    assert state.status_code == 200, state.text
    return node_id


async def user_token(operator, nickname: str) -> str:
    user_id = (
        await operator.post("/api/users", json={"nickname": nickname})
    ).json()["id"]
    url = (await operator.get(f"/api/users/{user_id}/subscription")).json()["url"]
    return url.rsplit("/", 1)[-1]


def address_in(config: str) -> str | None:
    """The tunnel address a config file configures its interface with, or ``None``.

    Whatever it says, rather than a pattern: the shape is one assertion and comparing two
    users' addresses is another, and a helper that matched only the expected shape would
    make the second one green by returning ``None`` twice.
    """
    found = re.search(r"Address\s*=\s*(\S+)", config)
    return found.group(1) if found else None


def files_in(archive: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        return {name: bundle.read(name).decode() for name in bundle.namelist()}


def mine_in(archive: bytes, unique: str) -> dict[str, str]:
    """Only the files this run's own fleet produced.

    Matched on the FILENAME, because that is the one part of a config file carrying
    anything the scenario chose: the transport derives it from the node's operator-given
    name. Hence the node names below start with ``unique`` — the name is slugged and
    truncated to fit an interface name, so a marker at the end would be cut off.

    Necessary because the stack outlives one run unless it is torn down with its
    volumes, and every active user is granted every serving node — including the ones
    an earlier run left behind.
    """
    return {name: body for name, body in files_in(archive).items() if unique in name}


# --- S1: one token, two shapes, chosen explicitly ----------------------------

async def test_the_same_token_serves_both_shapes_and_the_caller_chooses(
    operator, client, unique: str
) -> None:
    """S1. Two forms of one subscription, selected by the request and nothing else.

    The negative half is the one worth stating: the shape must NOT depend on who is
    asking. A response that varies by User-Agent is one nobody can reproduce — the
    user describing a problem and the operator looking at it would be discussing
    different documents. So the same token is fetched twice with two different
    User-Agents and the bytes are required to be identical.
    """
    await node_with(
        operator,
        name=f"{unique}-two",
        address="192.0.2.81",
        country=f"Shapeland-{unique}",
        transport={
            "transport_name": "amneziawg",
            **awg_params(AWG_PORT_SHAPES, "10.81.0.1/20", "10.81.0.2/20"),
        },
    )
    token = await user_token(operator, f"twoshapes-{unique}")

    document = await client.get(f"/sub/{token}")
    assert document.status_code == 200, document.text
    assert document.headers["content-type"].startswith("text/plain")
    # Still base64 of URIs, and still decodable — the default shape did not become the
    # new one just because the new one exists.
    base64.b64decode(document.text)

    archive = await client.get(f"/sub/{token}", params={"format": CONFIG_FILE_FORMAT})
    assert archive.status_code == 200, archive.text
    assert archive.headers["content-type"] == "application/zip"
    assert "hashi-configs.zip" in archive.headers["content-disposition"]
    # The token must not be in the filename a browser saves or in a downloads list.
    assert token not in archive.headers["content-disposition"]

    mine = mine_in(archive.content, unique)
    assert len(mine) == 1, mine
    assert f":{AWG_PORT_SHAPES}" in next(iter(mine.values()))
    body = next(iter(mine.values()))
    assert "[Interface]" in body and "[Peer]" in body
    # AN address out of this transport's pool, written with the prefix the operator typed
    # — M17, where this used to name the one address every user shared.
    ours = address_in(body)
    assert ours and re.fullmatch(r"10\.81\.\d+\.\d+/20", ours), body

    # AND NOT THE SAME ONE TWICE, which is the half the pattern above cannot see: the
    # pre-M17 fallback put the row's single ``peer_tunnel_address`` into every user's
    # file, and that value satisfies the pattern too. So a second user is added on the
    # same row and the two files are compared — remove the allocator and both read
    # 10.81.0.2/20, which is this assertion and not the one above turning red.
    also_theirs = await client.get(
        f"/sub/{await user_token(operator, f'twoshapes-{unique}-b')}",
        params={"format": CONFIG_FILE_FORMAT},
    )
    assert also_theirs.status_code == 200, also_theirs.text
    theirs = mine_in(also_theirs.content, unique)
    assert len(theirs) == 1, theirs
    assert address_in(next(iter(theirs.values()))) != ours, (
        "two users on one row were handed one address"
    )

    # The credential-protecting headers are on BOTH shapes. A second shape that lost
    # no-store would be a bearer-credential body sitting in someone else's cache, and
    # nothing would fail.
    for response in (document, archive):
        assert response.headers["cache-control"] == "no-store, max-age=0"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"

    # Same token, different caller, same bytes.
    as_a_browser = await client.get(
        f"/sub/{token}",
        params={"format": CONFIG_FILE_FORMAT},
        headers={"User-Agent": "Mozilla/5.0"},
    )
    as_a_client = await client.get(
        f"/sub/{token}",
        params={"format": CONFIG_FILE_FORMAT},
        headers={"User-Agent": "AmneziaWG/1.0"},
    )
    assert as_a_browser.content == as_a_client.content, (
        "the response depends on who asked, so nobody can reproduce a user's report"
    )
    # And it is byte-stable between refreshes: an archive stamped with the build clock
    # would differ on every fetch, which hides a real change in noise.
    assert as_a_browser.content == archive.content


# --- S2: the link a user already holds does not change ---------------------

async def test_a_user_on_uri_transports_only_sees_no_change_at_all(
    operator, client, unique: str
) -> None:
    """S2. Adding a second shape to the fleet does not touch the first one's bytes.

    Captured before and compared after, on the same token, with the config-file
    transport switched on in between. Not "the response still parses" — the same bytes,
    because the promise is that a user never re-imports anything and never notices an
    operator's change.
    """
    country = f"Unchanged-{unique}"
    await node_with(
        operator,
        name=f"{unique}-uri",
        address="192.0.2.82",
        country=country,
        transport={
            "transport_name": "vless-reality",
            "port": str(REALITY_PORT),
            "decoy_host": "www.example.com",
            "decoy_port": "443",
            "server_names": "www.example.com",
        },
    )
    token = await user_token(operator, f"uri-only-{unique}")
    before = (await client.get(f"/sub/{token}")).text

    # A config-file transport arrives in the fleet, on its own node, and this user is
    # granted it like every active user.
    await node_with(
        operator,
        name=f"{unique}-fil",
        address="192.0.2.83",
        country=country,
        transport={
            "transport_name": "amneziawg",
            **awg_params(AWG_PORT_UNTOUCHED, "10.82.0.1/20", "10.82.0.2/20"),
        },
    )

    after = await client.get(f"/sub/{token}")
    assert after.status_code == 200
    assert after.text == before, (
        "the v1 subscription changed when a config-file transport was enabled — the "
        "user's client would re-read a document it had no reason to re-read"
    )
    # And what they DO now have is reachable, in the other shape only.
    archive = await client.get(f"/sub/{token}", params={"format": CONFIG_FILE_FORMAT})
    assert any(
        f":{AWG_PORT_UNTOUCHED}" in body for body in mine_in(archive.content, unique).values()
    ), "the user was granted a config-file transport and cannot fetch it"


# --- S4: an unknown token is a 404, identically in both shapes ---------------

async def test_an_unknown_token_is_the_same_404_in_both_shapes(client) -> None:
    """S4. Which formats a token supports must not be probeable either.

    A 200-with-an-empty-archive for a nonexistent token, or a different status per
    shape, would let a stranger learn that a token exists — the same thing the
    404-not-403 rule exists to prevent, arriving through the new parameter.
    """
    nonsense = "e2e-not-a-real-token-" + uuid.uuid4().hex

    plain = await client.get(f"/sub/{nonsense}")
    archived = await client.get(f"/sub/{nonsense}", params={"format": CONFIG_FILE_FORMAT})

    assert plain.status_code == 404
    assert archived.status_code == 404
    assert plain.content == archived.content == b""
    # Nothing in either answer describes what was wrong with the token.
    for response in (plain, archived):
        assert "token" not in response.text.lower()


async def test_a_format_nobody_ships_is_refused_without_revealing_anything(
    operator, client, unique: str
) -> None:
    """An unknown ``format`` is about the parameter, never about the token.

    Refused before any lookup, so the answer is identical for a live token and a dead
    one — otherwise the new parameter would become an oracle for token existence.
    """
    token = await user_token(operator, f"badformat-{unique}")
    nonsense = "e2e-not-a-real-token-" + uuid.uuid4().hex

    live = await client.get(f"/sub/{token}", params={"format": "carrier-pigeon"})
    dead = await client.get(f"/sub/{nonsense}", params={"format": "carrier-pigeon"})

    assert live.status_code == dead.status_code == 422
    assert token not in live.text, "a 422 echoed the subscription token"


class DownloadPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.downloads = []
        self.passive = True

    def handle_starttag(self, tag, attrs):
        safe_attrs = {
            "html": {"lang"}, "meta": {"name", "content", "charset"},
            "a": {"href", "download"},
        }
        if tag not in {"html", "head", "meta", "title", "body", "main", "h1", "h2", "p", "a"}:
            self.passive = False
        if any(name not in safe_attrs.get(tag, set()) for name, _ in attrs):
            self.passive = False
        if tag == "a":
            fields = dict(attrs)
            self.downloads.append((fields.get("href"), "download" in fields))


@pytest.mark.parametrize("_rules", [None], ids=["RR-1 RR-2 RR-3 RR-4 RR-5 RR-6"])
async def test_rr_1_to_rr_6_browser_download_and_app_refresh(operator, client, unique, _rules):
    """RR-1 RR-2 RR-3 RR-4 RR-5 RR-6: exercise HTML, JSON and legacy delivery."""
    await node_with(
        operator, name=f"{unique}-json", address="192.0.2.84", country=f"JSON-{unique}",
        transport={
            "transport_name": "vless-reality", "port": str(REALITY_PORT),
            "decoy_host": "www.example.com", "decoy_port": "443",
            "server_names": "www.example.com",
        },
    )
    user = await operator.post("/api/users", json={"nickname": f"browser-{unique}"})
    user_id = user.json()["id"]
    issued = await operator.get(f"/api/users/{user_id}/subscription")
    token = issued.json()["url"].rsplit("/", 1)[-1]
    path = f"/sub/{token}"
    browser = {"accept": "text/html", "sec-fetch-mode": "navigate", "sec-fetch-dest": "document"}

    async def fetch(target, headers):
        try:
            response = await client.get(target, headers=headers)
        except httpx.RequestError:
            pytest.fail("stand delivery request failed", pytrace=False)
        if "set-cookie" in response.headers:
            pytest.fail("delivery response set a cookie", pytrace=False)
        return response

    async def set_bypass(state):
        assert (await operator.post("/panel/login", data=OPERATOR)).status_code == 303
        screen = dom((await operator.get("/panel/transports")).text)
        row = one(screen, f".//tr[td='{unique}-json']")
        form = one(row, ".//form[@hx-post]")
        csrf = one(form, ".//input[@name='csrf_token']").get("value")
        assert one(form, ".//input[@name='state']").get("value") == state
        changed = await operator.post(
            form.attrib["hx-post"], data={"csrf_token": csrf, "state": state}, headers=HTMX,
        )
        assert changed.status_code == 200
        client.cookies.clear()

    client.cookies.clear()
    initial = await fetch(path, browser)
    off = DownloadPage()
    off.feed(initial.text)
    if (
        not off.passive or len(off.downloads) != 3
        or off.downloads[0] != ("?format=v1-uri-list", True)
        or off.downloads[2] != ("?format=v2box-plain", True)
        or "v2box-rules" in initial.text or "With rules" in initial.text
        or "Direct traffic" in initial.text
    ):
        pytest.fail("expected only the ordinary and plain choices by default", pytrace=False)
    before = await fetch(path, {})
    plain_json = await fetch(path + "?format=v2box-plain", {})
    rules_path = path + "?format=v2box-rules"
    await set_bypass("on")
    try:
        page = await fetch(path, browser)
        selected = await fetch(rules_path, browser)
        refreshed = await fetch(rules_path, {})
    finally:
        await set_bypass("off")

    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "no-store" in page.headers["cache-control"].split(", ")
    parsed = DownloadPage()
    parsed.feed(page.text)
    if not parsed.passive or len(parsed.downloads) != 5:
        pytest.fail("expected passive markup and both V2Box choices", pytrace=False)
    if parsed.downloads[:3] != off.downloads or "Direct traffic exposes" not in page.text:
        pytest.fail("opt-in changed plain choices or omitted the warning", pytrace=False)
    if (await fetch(path, browser)).content != initial.content:
        pytest.fail("disabling bypass did not restore the plain page", pytrace=False)
    if selected.content != refreshed.content or not any(
        unique in item["remarks"] for item in selected.json()
    ):
        pytest.fail("explicit rules refresh lost the selected listener", pytrace=False)
    outside_links = page.text
    for index, variant in enumerate(("v2box-plain", "v2box-rules")):
        query = "?format=" + variant
        install, download = parsed.downloads[1 + index * 2:3 + index * 2]
        outside_links = outside_links.replace(install[0], "", 1)
        nested = urlsplit(install[0])
        if (
            install[1] or download != (query, True)
            or (nested.scheme, nested.netloc) != ("v2box", "install-sub")
            or parse_qs(nested.query) != {"url": [issued.json()["url"] + query]}
        ):
            pytest.fail("unexpected subscription target", pytrace=False)
        response = await fetch(path + query, browser)
        assert response.headers["content-type"].startswith("application/json")
        assert "no-store" in response.headers["cache-control"]
        assert response.headers["referrer-policy"] == "no-referrer"
        configs = response.json()
        if not isinstance(configs, list) or not any(
            unique in item["remarks"] and "routing" not in item
            and item["outbounds"][0]["protocol"] == "vless" for item in configs
        ):
            pytest.fail("expected the new listener as a plain Xray profile", pytrace=False)
        if response.content != (await fetch(path + query, {})).content:
            pytest.fail("refresh changed the selected JSON", pytrace=False)

    if token in outside_links:
        pytest.fail("unexpected bearer credential outside the import links", pytrace=False)
    if (await fetch(rules_path, {})).content != plain_json.content:
        pytest.fail("disabled rules URL did not refresh as plain JSON", pytrace=False)
    plain = await fetch(path + parsed.downloads[0][0], browser)
    assert plain.status_code == 200
    assert plain.headers["content-type"].startswith("text/plain")
    if plain.content != before.content:
        pytest.fail("bypass changed the ordinary list", pytrace=False)
    for headers in ({}, {"accept": "text/html"}, {**browser, "accept": "*/*"}):
        app = await fetch(path, headers)
        assert app.status_code == 200
        assert app.headers["content-type"].startswith("text/plain")
        if app.content != plain.content:
            pytest.fail("legacy list bytes changed", pytrace=False)

    archive = await fetch(path + "?format=" + CONFIG_FILE_FORMAT, browser)
    assert archive.status_code == 200
    assert archive.headers["content-type"] == "application/zip"
    assert zipfile.is_zipfile(io.BytesIO(archive.content))

    await operator.post("/panel/login", data=OPERATOR)
    revoked = await operator.post(f"/api/users/{user_id}/revoke")
    assert revoked.status_code == 200
    client.cookies.clear()
    for target in (path, f"/sub/{uuid.uuid4().hex}"):
        for suffix in (
            "", "?format=v1-uri-list", "?format=" + CONFIG_FILE_FORMAT,
            "?format=v2box-plain", "?format=v2box-rules",
        ):
            denied = await fetch(target + suffix, browser)
            if denied.status_code != 404 or denied.content:
                pytest.fail("expected an empty denial", pytrace=False)
