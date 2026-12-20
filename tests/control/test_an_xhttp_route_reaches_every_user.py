"""The XHTTP route is enabled from the panel and reaches every user's link — M45.2.

WHAT: the control plane's half of ``vless-xhttp``: the enable dialog offers it with
      exactly the boxes an operator types (and none for what is minted), a submission
      of that dialog places it on the port typed, mints its Reality keys, short id and
      path, and every user's existing subscription URL then carries one XHTTP entry —
      users who existed before the enable and users added after it alike.
WHY:  the charter's fourth criterion says a new transport costs `control` nothing, and
      M45 depends on that being true rather than assumed: the owner enables XHTTP on the
      entry, applies, and every link must carry the route without anyone re-importing.
      These tests are the arithmetic: no line of `control` names the transport, and
      the route still arrives.
HOW:  the pure half (what the dialog asks) needs no database. The rest is the zone's
      ordinary harness — a real Postgres, the operator's own HTTP client, the node set
      ``active`` directly because applying needs SSH to a real host. Nothing here proves
      a tunnel carries traffic; ``tests/e2e/edge/`` does that on the stand.
"""

import base64
from html import escape
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select, text

from control.app.models import NodeState, NodeTransport
from control.app.services import transports as transports_service

NAME = "vless-xhttp"

HTMX = {"HX-Request": "true"}

# What the owner types for the entry: the port the route sits on, the node's own TLS
# server behind it as the decoy, and the names that server answers. Reserved example
# names and a loopback decoy (RFC 2606 / RFC 5735); never a real host.
TYPED = {
    "port": "443",
    "decoy_host": "127.0.0.1",
    "decoy_port": "8443",
    "server_names": "sub.example.com, panel.example.com",
}

# Everything ``vless-xhttp`` mints for itself, by the names its declaration gives them.
MINTED = {"private_key", "public_key", "short_id", "xhttp_path_secret"}


def entries_of(body: str) -> list[str]:
    return [line for line in base64.b64decode(body).decode().splitlines() if line]


def query_of(entry: str) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(urlsplit(entry).query).items()}


# --- what the dialog asks (no database) --------------------------------------


def test_the_transport_is_offered_to_the_enable_dialog() -> None:
    assert NAME in transports_service.offerable_transports()


def test_the_operator_types_the_decoy_and_the_port_and_nothing_minted() -> None:
    """The required boxes are the placement and the decoy; keys and path are never asked."""
    assert transports_service.operator_params(NAME) == sorted(
        ["decoy_host", "decoy_port", "port", "server_names"]
    )
    # ``subject`` is the per-user client id, minted per credential rather than per node.
    assert transports_service.key_material_names(NAME) == MINTED | {"subject"}
    assert not MINTED & transports_service.supplied_params(NAME)


def test_the_dialog_reads_server_names_as_a_list() -> None:
    """One name or several, the box becomes the sequence the transport's model wants."""
    form = [(field, value) for field, value in TYPED.items()]
    parsed = transports_service.parse_form(NAME, form)
    assert parsed["server_names"] == ["sub.example.com", "panel.example.com"]
    single = transports_service.parse_form(NAME, [("server_names", "sub.example.com")])
    assert single["server_names"] == ["sub.example.com"]


# --- the dialog's submission reaches every link (database) -------------------


async def a_node(client, name="entry-xe") -> str:
    created = await client.post(
        "/api/nodes",
        json={"name": name, "address": "192.0.2.45", "location_label": "Testland"},
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def a_users_link(client, nickname: str) -> str:
    user = await client.post("/api/users", json={"nickname": nickname})
    assert user.status_code < 300, user.text
    issued = await client.get(f"/api/users/{user.json()['id']}/subscription")
    assert issued.status_code == 200, issued.text
    return issued.json()["url"].rsplit("/", 1)[-1]


async def enable_from_the_dialog(client, node_id: str, name: str = "entry-xe") -> None:
    submitted = await client.post(
        f"/panel/nodes/{node_id}/transports",
        data={"transport_name": NAME, **{f"{NAME}-{k}": v for k, v in TYPED.items()}},
        headers=HTMX,
    )
    assert submitted.status_code == 200, submitted.text
    assert f"enabled on {escape(name)}" in submitted.text, submitted.text


async def test_the_dialog_places_it_and_mints_its_material(client, session) -> None:
    """The row carries the typed port and decoy; the minted values exist and are not typed."""
    node_id = await a_node(client)
    await enable_from_the_dialog(client, node_id)

    session.expire_all()
    row = (
        await session.execute(
            select(NodeTransport).where(
                NodeTransport.node_id == node_id, NodeTransport.transport_name == NAME
            )
        )
    ).scalars().unique().one()
    assert int(row.params["port"]) == 443
    assert row.params["decoy_host"] == "127.0.0.1"
    assert int(row.params["decoy_port"]) == 8443
    # The public halves travel in plain parameters; the private key and the path are
    # encrypted at rest, so neither may appear in the plain column.
    assert row.params["public_key"] and row.params["short_id"]
    assert "private_key" not in row.params
    assert "xhttp_path_secret" not in row.params
    raw = (
        await session.execute(
            text("SELECT secrets FROM node_transports WHERE id = :id"), {"id": row.id}
        )
    ).scalar_one()
    assert raw.startswith("gAAAAA"), "the minted secrets are not encrypted at rest"
    assert "xhttp_path_secret" not in raw


@pytest.mark.parametrize("name", ["entry-xe", "entry & /?#"], ids=["original", "PN-13 escaped"])
async def test_every_users_link_carries_the_route(client, session, name) -> None:
    """PN-13: earlier and later users retain their XHTTP parameters and direct route label.

    Same URL as before the enable — nothing re-issued — which is the owner's scenario:
    enable on the entry, apply, and every link already has the route.
    """
    before = await a_users_link(client, "before-xe")
    node_id = await a_node(client, name)
    await enable_from_the_dialog(client, node_id, name)
    from control.app.services import nodes

    await nodes.set_node_state(session, node_id=node_id, state=NodeState.ACTIVE)
    after = await a_users_link(client, "after-xe")

    subjects = set()
    for token in (before, after):
        delivered = await client.get(f"/sub/{token}")
        assert delivered.status_code == 200, delivered.text
        entries = entries_of(delivered.text)
        assert len(entries) == 1, entries
        entry = entries[0]
        assert entry.startswith("vless://")
        assert "@192.0.2.45:443?" in entry, entry
        query = query_of(entry)
        fields = parse_qs(urlsplit(entry).query, keep_blank_values=True)
        assert fields["hashi_node"] == [name]
        assert fields["hashi_via"] == [""]
        assert fields["hashi_transport"] == [NAME]
        assert query["type"] == "xhttp"
        assert query["security"] == "reality"
        assert query["sni"] == "sub.example.com"
        assert query["path"].startswith("/") and len(query["path"]) > 8
        assert "flow" not in query
        # The fragment is control's half of the contract: the node's name and country.
        assert "Testland" in urlsplit(entry).fragment
        subjects.add(urlsplit(entry).username)

    assert len(subjects) == 2, "two users were handed the same client id"

