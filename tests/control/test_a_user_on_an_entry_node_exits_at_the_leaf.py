"""What the control plane pushes to an entry node that has a hop — M3.

WHAT: that a user-facing transport on a node with a hop is rendered to leave through
      that hop, and that a node without one is rendered to leave by its own route.
WHY:  this is the charter's core claim and the failure it hides is invisible. Before M3
      the entry's config had one hardcoded outbound and the node dialled the internet
      itself: the user connects, pages load, the panel shows two active nodes and a
      live hop, and the exit is in Russia. Nothing logs it, and nothing may. Since M16
      the same holds for where a user's destination NAMES are looked up, which
      ``sendThrough`` alone never reached.

      The edge zone proves a renderer given the policy obeys it. This file proves the
      other half, which is where M14's own bug lived: that the policy and the address
      actually REACH the renderer from the database. A correct mapping whose argument
      never arrives is exactly the shape of that failure — everything right, nothing
      connected.
HOW:  real Postgres, real encryption, real rendering, through the same API an operator
      uses. No node is contacted: the claim is about the text that WOULD be pushed.

      Whether a user's traffic then emerges at the leaf's address is a field
      observation on two real hosts with a real client. Nothing here stands in for it —
      and decision 3 says so explicitly, because the success and the failure differ only
      in where packets come out.
"""

import json

import pytest

from control.app.errors import NodeOperationFailed
from control.app.models import NodeState
from control.app.services import apply, nodes, relay
from edge.egress import NOT_THE_INTERNET, Egress

from .conftest import confirm_panel_hop

HOP_TRANSPORT = "amneziawg"
USER_TRANSPORT = "vless-reality"

ENTRY_TUNNEL = "10.44.0.1/24"
ENTRY_EXIT_ADDRESS = "10.44.0.1"
LEAF_TUNNEL = "10.44.0.2/24"

# The resolver an entry node's record names — M16. RFC 5737 documentation address.
RESOLVER = "192.0.2.53"

# The two outbounds a proxy's config carries, named once so the assertions below read as
# sentences. ``direct`` is this node's own route; ``refused`` opens nothing at all.
BY_THE_NODES_OWN_ROUTE = "direct"
REFUSED = "refused"


@pytest.fixture
def hop_params() -> dict[str, object]:
    """The operator-supplied half of one hop end. Key material is minted, never typed."""
    return {
        "port": 51820,
        "mtu": 1280,
        "junk_packet_count": 4,
        "junk_packet_min_size": 40,
        "junk_packet_max_size": 80,
        "init_packet_magic_header": 1020327352,
        "response_packet_magic_header": 2060487442,
        "underload_packet_magic_header": 3679305607,
        "transport_packet_magic_header": 1436947798,
    }


async def entry_node_serving_users(
    client, session, reality_params, *, resolver: str | None = RESOLVER,
    transport: str = USER_TRANSPORT
) -> str:
    """A Russian entry node with a user-facing transport and no hop yet.

    Given a resolver unless a test says otherwise — M16: a node that dials a hop does not
    render without one, and every test here but the one about that refusal is about a
    node registered the way the product asks.
    """
    created = await client.post(
        "/api/nodes",
        json={
            "name": "entry-ru",
            "address": "192.0.2.20",
            "location_label": "Russia",
            "resolver": resolver,
        },
    )
    node_id = created.json()["id"]
    enabled = await client.post(
        f"/api/nodes/{node_id}/transports",
        json={"transport_name": transport, "params": reality_params},
    )
    assert enabled.status_code == 201, enabled.text
    await nodes.set_node_state(session, node_id=node_id, state=NodeState.ACTIVE)
    return node_id


async def hop_to_a_leaf(client, hop_params, entry_id: str) -> str:
    """A foreign leaf, and the hop the entry dials it over."""
    created = await client.post(
        "/api/nodes",
        json={"name": "leaf-nl", "address": "192.0.2.10", "location_label": "Netherlands"},
    )
    leaf_id = created.json()["id"]
    established = await client.post(
        "/api/hops",
        json={
            "entry_node_id": entry_id,
            "leaf_node_id": leaf_id,
            "transport_name": HOP_TRANSPORT,
            "entry_params": {
                **hop_params,
                "tunnel_address": ENTRY_TUNNEL,
                "peer_tunnel_address": LEAF_TUNNEL,
            },
            "leaf_params": {
                **hop_params,
                "tunnel_address": LEAF_TUNNEL,
                "peer_tunnel_address": ENTRY_TUNNEL,
            },
        },
    )
    assert established.status_code == 201, established.text
    return leaf_id


async def user_config(session, node_id: str) -> dict:
    """The user-facing config that would be pushed to one node, parsed."""
    node = await nodes.get_node(session, node_id)
    return json.loads((await apply.render_for_node(session, node))[USER_TRANSPORT])


# --- the claim ----------------------------------------------------------------

async def test_a_user_on_an_entry_node_leaves_through_the_hop(
    client, session, reality_params, hop_params
) -> None:
    """Every outbound in the pushed config is bound to the hop's near address.

    Asserted over ALL outbounds rather than "the hop outbound is there": a config that
    grew a direct outbound beside it would satisfy the weaker claim and is precisely the
    invisible failure — the user exits in Russia and every screen stays green.
    """
    entry_id = await entry_node_serving_users(client, session, reality_params)
    await hop_to_a_leaf(client, hop_params, entry_id)

    config = await user_config(session, entry_id)

    assert config["outbounds"]
    for outbound in config["outbounds"]:
        assert outbound.get("sendThrough") == ENTRY_EXIT_ADDRESS, outbound


async def test_a_node_with_no_hop_still_exits_directly(
    client, session, reality_params
) -> None:
    """M3's second "done when". Every leaf, and every single-box deployment, is this.

    Registered with no resolver on purpose: a node without a hop needs none (M16), because
    its lookups and its exit already leave by the same route — so it carries no ``dns``
    object at all, and is not refused for the missing value.

    "Directly" is asserted as three facts and not as an absence, which is what M23's tenth
    round changed here. It used to read ``"routing" not in config``, and that was a true
    statement of the bytes standing in for a claim about the exit — which the bytes stopped
    making the moment such a node had anything to refuse. A proxy on a leaf now carries a
    routing section, and a user on it may reach the internet and NOT the entry at the far
    end of that node's hop, its provider's LAN or its metadata service. So: the rule that
    carries a user is the LAST one, it names an outbound that binds no source address,
    and the only rule read before it is the refusal. Nothing below it means nothing else
    can decide; no ``sendThrough`` means the node's own route; and both together are what
    "exits directly" is.
    """
    entry_id = await entry_node_serving_users(
        client, session, reality_params, resolver=None
    )

    config = await user_config(session, entry_id)

    outbounds = {outbound["tag"]: outbound for outbound in config["outbounds"]}
    assert outbounds[BY_THE_NODES_OWN_ROUTE]["protocol"] == "freedom"
    assert outbounds[REFUSED]["protocol"] == "blackhole"
    for outbound in config["outbounds"]:
        assert "sendThrough" not in outbound, outbound

    rules = config["routing"]["rules"]
    assert [rule["outboundTag"] for rule in rules] == [REFUSED, BY_THE_NODES_OWN_ROUTE]
    assert tuple(rules[0]["ip"]) == NOT_THE_INTERNET
    assert "ip" not in rules[1], rules[1]
    assert "dns" not in config


async def test_a_hop_end_that_is_switched_off_is_still_the_way_out(
    client, session, reality_params, hop_params
) -> None:
    """Decision 3, guarding the query rather than a workflow.

    ``exit_through_hop`` deliberately reads the row's EXISTENCE and not ``enabled``. A hop
    end that is off is a tunnel that is not running — which is "the hop is down" — and the
    user's config must still point into it and give them no exit. Had the query filtered
    on ``enabled``, this node would get its direct outbound back and every user on it
    would exit in Russia with nothing saying so.

    The flag is set on the row rather than through the API on purpose: the API refuses to
    switch a hop end off at all (``nodes.set_transport_enabled``), so this state is only
    reachable by editing the database. It is guarded anyway, because the refusal is a
    different decision from this one and either could be revisited alone.
    """
    entry_id = await entry_node_serving_users(client, session, reality_params)
    await hop_to_a_leaf(client, hop_params, entry_id)

    end = (await relay.hop_ends(session, entry_id))[0]
    end.enabled = False
    await session.flush()

    config = await user_config(session, entry_id)

    for outbound in config["outbounds"]:
        assert outbound.get("sendThrough") == ENTRY_EXIT_ADDRESS, outbound


async def test_the_entry_learns_an_address_and_never_what_carries_the_hop(
    client, session, reality_params, hop_params
) -> None:
    """M3.2. The user-facing config must not name the transport the hop runs on.

    The rule this milestone was most likely to break — and the whole reason the policy
    travels as an address. A protocol name here would mean a new hop transport is surgery
    on another transport's template.
    """
    entry_id = await entry_node_serving_users(client, session, reality_params)
    await hop_to_a_leaf(client, hop_params, entry_id)

    node = await nodes.get_node(session, entry_id)
    rendered = await apply.render_for_node(session, node)

    assert HOP_TRANSPORT not in rendered[USER_TRANSPORT]


# --- M16: the lookup takes the same way out -------------------------------------

async def test_a_users_lookups_go_through_the_hop_to_the_nodes_own_resolver(
    client, session, reality_params, hop_params
) -> None:
    """The resolver on the node's record reaches the pushed config, and the lookup is
    routed out of the same address as the traffic.

    The edge zone proves a renderer given a resolver uses it. This proves the value gets
    there from the database — M14's bug had exactly this shape: a correct renderer whose
    argument never arrived.
    """
    entry_id = await entry_node_serving_users(client, session, reality_params)
    await hop_to_a_leaf(client, hop_params, entry_id)

    config = await user_config(session, entry_id)

    assert config["dns"]["servers"] == [RESOLVER]
    outbounds = {outbound["tag"]: outbound for outbound in config["outbounds"]}
    carriers = [
        rule["outboundTag"]
        for rule in config["routing"]["rules"]
        if config["dns"]["tag"] in rule["inboundTag"]
    ]
    assert carriers, "the resolver's own queries are routed by default, not into the hop"
    for carrier in carriers:
        assert outbounds[carrier]["sendThrough"] == ENTRY_EXIT_ADDRESS
        assert outbounds[carrier]["settings"]["domainStrategy"] == "UseIPv4"


async def test_an_entry_with_a_hop_and_no_resolver_is_refused_rather_than_resolved_at_home(
    client, session, reality_params, hop_params
) -> None:
    """Decision 3, applied to the lookup, through the path an apply takes.

    The alternative is the M16 bug itself: a config the daemon accepts, an exit abroad,
    and every name a user visits resolved on the near side of the hop. Refused as a
    node operation, with the sentence the operator reads.
    """
    entry_id = await entry_node_serving_users(
        client, session, reality_params, resolver=None
    )
    await hop_to_a_leaf(client, hop_params, entry_id)
    node = await nodes.get_node(session, entry_id)

    with pytest.raises(NodeOperationFailed) as refusal:
        await apply.render_for_node(session, node)

    assert "names no resolver" in str(refusal.value), refusal.value


async def test_the_resolver_is_kept_on_the_record_it_was_given_to(client) -> None:
    """Node-record data, like every other address, and handed back by the API as such."""
    created = await client.post(
        "/api/nodes",
        json={
            "name": "entry-ru",
            "address": "192.0.2.20",
            "location_label": "Russia",
            "resolver": RESOLVER,
        },
    )

    assert created.status_code == 201, created.text
    assert created.json()["resolver"] == RESOLVER
    fetched = await client.get(f"/api/nodes/{created.json()['id']}")
    assert fetched.json()["resolver"] == RESOLVER


@pytest.mark.parametrize("resolver", ["localhost", "dns.example.com", "127.0.0.53"])
async def test_a_resolver_that_could_never_carry_a_lookup_is_refused_at_registration(
    client, resolver: str
) -> None:
    """Refused while the operator is still at the form: a value ``edge`` would refuse
    surfaces otherwise at the first apply after a hop — on another screen, maybe weeks
    later, after users have been given the node."""
    refused = await client.post(
        "/api/nodes",
        json={
            "name": "entry-ru",
            "address": "192.0.2.20",
            "location_label": "Russia",
            "resolver": resolver,
        },
    )

    assert refused.status_code == 400, refused.text
    assert "resolver" in refused.text
    assert (await client.get("/api/nodes")).json() == []


# --- the policy the rendering comes from --------------------------------------

def test_a_user_facing_row_on_a_node_with_a_hop_exits_through_it() -> None:
    """The table's third answer, stated as the property it exists for.

    Keyed on the purpose the row already carries AND on whether the node has a way out of
    its own, because the same user-facing row means "exit here" on a leaf and "exit
    through the hop" on an entry — and getting that wrong in the second direction is
    silent.
    """
    from control.app.models import NodeTransport, TransportPurpose

    users = NodeTransport(purpose=TransportPurpose.USERS)
    assert nodes.egress_for(users, ENTRY_EXIT_ADDRESS) is Egress.HOP
    assert nodes.egress_for(users, None) is Egress.LOCAL
    assert nodes.egress_for(NodeTransport(purpose="something-later"), ENTRY_EXIT_ADDRESS) is (
        Egress.NONE
    )


@pytest.mark.parametrize(("transport", "survivor"), [
    (USER_TRANSPORT, None), ("vless-xhttp", None),
    (USER_TRANSPORT, "entry"), (USER_TRANSPORT, "leaf"),
])
@pytest.mark.parametrize("_rule", [None], ids=["PN-13"])
async def test_pn_5_pn_6_pn_7_pn_8_owner_route_survives_reload(
    client, session, settings, reality_params, hop_params, accepting_nodes, transport, monkeypatch,
    survivor, _rule
):
    """PN-13, PN-5, PN-6, PN-7, PN-8: dedicated grants and source isolation survive reload."""
    from unittest.mock import AsyncMock

    from sqlalchemy import delete, select

    from control.app.models import Credential, NodeTransport
    from control.app.services import health_checks, probe_credentials, subscriptions, users

    from .conftest import GENERATED_SSH_KEY

    entry_id = await entry_node_serving_users(client, session, reality_params, transport=transport)
    await nodes.set_ssh_key(session, node_id=entry_id, ssh_private_key=GENERATED_SSH_KEY)
    shared_id = await hop_to_a_leaf(client, hop_params, entry_id)
    owner = (await client.post("/api/users", json={"nickname": "owner"})).json()["id"]
    other = (await client.post("/api/users", json={"nickname": "other"})).json()["id"]
    far = (await client.post("/api/nodes", json={
        "name": "private", "address": "192.0.2.77", "location_label": "Private",
    })).json()["id"]
    await nodes.set_owner(session, node_id=far, owner_user_id=owner)
    near_addr, far_addr = "10.45.0.1/24", "10.45.0.2/24"
    params = {**hop_params, "port": hop_params["port"] + 1}
    request = {
        "entry_node_id": entry_id, "leaf_node_id": far, "dedicated": True,
        "transport_name": HOP_TRANSPORT,
        "entry_params": {**params, "tunnel_address": near_addr, "peer_tunnel_address": far_addr},
        "leaf_params": {**params, "tunnel_address": far_addr, "peer_tunnel_address": near_addr},
    }
    created = await client.post("/api/hops", json=request)
    assert created.status_code == 201
    near_id = created.json()["entry"]["id"]
    session.expire_all()
    listener = await session.scalar(select(NodeTransport).where(
        NodeTransport.bound_hop_id == near_id))
    listener_id = listener.id
    listener_name = listener.config_name
    held = select(Credential.user_id).where(Credential.node_transport_id == listener_id)
    assert set(await session.scalars(held)) == {owner}
    await nodes.set_node_state(session, node_id=far, state=NodeState.ACTIVE)
    await probe_credentials.ensure_for_node(session, entry_id)
    assert await probe_credentials.find(session, listener_id)
    await session.commit()
    for _ in range(2):
        await apply.apply_node(session, node_id=entry_id)
        session.expire_all()
        entry = await nodes.get_node(session, entry_id)
        rendered = await apply.render_for_node(session, entry)
        for name, source in ((transport, ENTRY_EXIT_ADDRESS), (listener_name, "10.45.0.1")):
            outbounds = json.loads(rendered[name])["outbounds"]
            assert {item.get("sendThrough") for item in outbounds} == {source}
        assert await health_checks._expected_exit(session, entry) == (
            await nodes.get_node(session, shared_id)).address
    probes = await health_checks._rows(session, entry, settings=settings, want_tunnels=True)
    assert {row.config_name: row.expected_exit for row in probes}[listener_name] == "192.0.2.77"
    for person, expected in ((owner, 2), (other, 1)):
        entries = await subscriptions.entries_for(session, await users.get_user(session, person))
        assert len(entries) == expected
        assert any("via" in route.display_label for route in entries) == (person == owner)
        from urllib.parse import parse_qs, urlsplit

        fields = [parse_qs(urlsplit(route.entry).query) for route in entries]
        assert {f["hashi_node"][0] for f in fields} == (
            {"leaf-nl", "private"} if person == owner else {"leaf-nl"}
        )
        assert all(f["hashi_via"] == ["entry-ru"] and f["hashi_transport"] == [transport]
                   for f in fields)
    shared = next(end for end in await relay.hop_ends(session, entry_id) if not end.dedicated)
    shared.enabled = False
    await session.flush()
    disabled = await health_checks._rows(session, entry, settings=settings, want_tunnels=True)
    expected = {row.config_name: row.expected_exit for row in disabled}
    assert expected[transport] == entry.address
    assert expected[listener_name] == "192.0.2.77"
    await session.rollback()

    from control.app.errors import DomainError

    with pytest.raises(DomainError, match="remain public"):
        await nodes.set_owner(session, node_id=entry_id, owner_user_id=other)
    await session.rollback()
    assert set(await session.scalars(held)) == {owner}
    for end_id in (near_id, created.json()["leaf"]["id"]):
        end = await session.get(NodeTransport, end_id)
        end.enabled = False
        await session.flush()
        subscriber = await users.get_user(session, owner)
        assert len(await subscriptions.entries_for(session, subscriber)) == 1
        bound = await session.get(NodeTransport, listener_id)
        assert await relay.eligible_far_node(session, bound) is None
        await session.rollback()
    await nodes.set_owner(session, node_id=far, owner_user_id=None)
    assert set(await session.scalars(held)) == {owner, other}
    async def has_snapshot(session, node, owner_id):
        return node.id == entry_id

    with monkeypatch.context() as delivery:
        delivery.setattr(apply, "prepare_owner_delivery", has_snapshot)
        withdrawal = AsyncMock(side_effect=NodeOperationFailed("delivery unavailable"))
        delivery.setattr(apply, "withdraw_route_delivery", withdrawal)
        with pytest.raises(NodeOperationFailed):
            await nodes.set_owner(session, node_id=far, owner_user_id=other)
        await session.rollback()
        assert (await nodes.get_node(session, entry_id)).owner_delivery_pending
        assert (await nodes.get_node(session, far)).owner_user_id is None
        assert set(await session.scalars(held)) == {owner, other}
        withdrawal.side_effect = None
        publication = AsyncMock()
        delivery.setattr(apply, "publish_owner_delivery", publication)
        await nodes.set_owner(session, node_id=far, owner_user_id=other)
        assert withdrawal.await_count == 2
        publication.assert_awaited_once()
        assert not (await nodes.get_node(session, entry_id)).owner_delivery_pending
    assert set(await session.scalars(held)) == {other}
    delete_id = near_id
    if survivor:
        leaf_id = created.json()["leaf"]["id"]
        delete_id, lost = (near_id, leaf_id) if survivor == "entry" else (leaf_id, near_id)
        await session.execute(delete(NodeTransport).where(NodeTransport.id == lost))
        await session.commit()
        session.expire_all()
        remaining = await session.get(NodeTransport, delete_id)
        assert remaining.dedicated and remaining.peer_node_transport_id is None
        assert set(await session.scalars(held)) == ({other} if survivor == "entry" else set())
        entries = await subscriptions.entries_for(session, await users.get_user(session, other))
        assert not any("via" in route.display_label for route in entries)
        if survivor == "leaf":
            assert await session.get(NodeTransport, listener_id) is None
            response = await client.delete(f"/api/hops/{delete_id}")
            assert response.status_code == 200 and response.json()["needs_apply"] == [far]
            assert (await client.delete(f"/api/hops/{delete_id}")).status_code == 404
            return
        confirmation = await client.get(f"/panel/hops/{near_id}/dissolve")
        assert confirmation.status_code == 200 and "Only the entry end remains" in confirmation.text
        assert f"dedicated listener {listener_name} on entry-ru" in confirmation.text
        from control.app.services import links

        added = await client.post("/api/users", json={"nickname": "ordinary"})
        assert added.status_code == 201
        ordinary = added.json()["id"]
        await links.set_limit(session, other, 2)
        issued = await client.post(f"/api/users/{other}/links", json={"label": "second"})
        assert issued.status_code == 201
        for person, link_id in ((ordinary, None), (other, issued.json()["id"])):
            routes = await subscriptions.entries_for(
                session, await users.get_user(session, person), subscription_id=link_id
            )
            assert len(routes) == 1 and "via" not in routes[0].display_label
        assert list(await session.scalars(held)) == [other]
        table = await client.get("/panel/users/table")
        assert table.status_code == 200
        for nickname in ("ordinary", "other"):
            table_row = table.text.split(f">{nickname}</td>", 1)[1].split("</tr>", 1)[0]
            coverage = table_row.split('class="mono nowrap">')[-1].split("</td>", 1)[0]
            assert coverage.strip() == "1 / 1"
        with pytest.raises(DomainError):
            await apply.render_for_node(session, await nodes.get_node(session, entry_id))
        with pytest.raises(DomainError):
            await relay.exit_through_hop(session, await nodes.get_node(session, entry_id),
                                         await session.get(NodeTransport, listener_id))
    with monkeypatch.context() as delivery:
        delivery.setattr(apply, "prepare_owner_delivery", has_snapshot)
        delivery.setattr(apply, "withdraw_route_delivery", AsyncMock())
        publish = AsyncMock(side_effect=NodeOperationFailed("delivery unavailable"))
        delivery.setattr(apply, "publish_owner_delivery", publish)
        failed = await client.delete(f"/api/hops/{near_id}")
        assert failed.status_code == 502
        assert not list(await session.scalars(held))
        publish.side_effect = None
        response = await client.delete(f"/api/hops/{near_id}")
        assert publish.await_count == 2
        assert response.json()["needs_apply"] == ([entry_id] if survivor else [entry_id, far])
        assert (await client.delete(f"/api/hops/{delete_id}")).status_code == 404
    assert response.status_code == 200
    session.expire_all()
    assert await session.get(NodeTransport, listener_id) is None
    assert not list(await session.scalars(held))
    assert await relay.exit_through_hop(session, await nodes.get_node(session, entry_id)) == (
        ENTRY_EXIT_ADDRESS)


async def test_pn_5_pn_8_two_private_hops_need_unambiguous_listener_placement(
    client, session, app, reality_params, hop_params
):
    """PN-5, PN-8: an ambiguous template writes nothing; each selected route has its own exit."""
    import asyncio

    from sqlalchemy import select, text
    from sqlalchemy.ext.asyncio import AsyncSession

    from control.app.models import Credential, NodeTransport

    entry_id = await entry_node_serving_users(client, session, reality_params)
    chosen = await client.post(f"/api/nodes/{entry_id}/transports", json={
        "transport_name": "vless-xhttp", "params": {**reality_params, "port": 8444},
    })
    assert chosen.status_code == 201
    template_id = chosen.json()["id"]
    near_ids = []
    for number in (1, 2):
        user = (await client.post("/api/users", json={"nickname": f"user-{number}"})).json()["id"]
        far = (await client.post("/api/nodes", json={
            "name": f"exit-{number}", "address": f"192.0.2.{number}", "location_label": "Private",
        })).json()["id"]
        await nodes.set_owner(session, node_id=far, owner_user_id=user)
        near_address, far_address = (f"10.45.{number}.{host}/24" for host in (1, 2))
        params = {**hop_params, "port": hop_params["port"] + number}
        body = {
            "entry_node_id": entry_id, "leaf_node_id": far, "dedicated": True,
            "transport_name": HOP_TRANSPORT,
            "entry_params": {**params, "tunnel_address": near_address,
                             "peer_tunnel_address": far_address},
            "leaf_params": {**params, "tunnel_address": far_address,
                            "peer_tunnel_address": near_address},
        }
        ambiguous = await client.post("/api/hops", json=body)
        assert 400 <= ambiguous.status_code < 500
        created = await client.post("/api/hops", json={**body, "template_id": template_id})
        assert created.status_code == 201
        near_ids.append(created.json()["entry"]["id"])
        session.expire_all()
        listener = await session.scalar(select(NodeTransport).where(
            NodeTransport.bound_hop_id == created.json()["entry"]["id"]))
        assert set(await session.scalars(select(Credential.user_id).where(
            Credential.node_transport_id == listener.id))) == {user}
        entry = await nodes.get_node(session, entry_id)
        assert await relay.exit_through_hop(session, entry, listener) == near_address.split("/")[0]
        assert await relay.exit_through_hop(session, entry) is None
        routes = await relay.routes_for_entry(session, entry)
        assert len({route.table for route in routes.values()}) == number

    await nodes.lock_grant_population(session)
    async with AsyncSession(app.state.database.engine, expire_on_commit=False) as second:
        pid = await second.scalar(text("select pg_backend_pid()"))
        removal = asyncio.create_task(relay.dissolve_hop(second, node_transport_id=near_ids[1]))
        try:
            async with asyncio.timeout(10):
                while not await session.scalar(
                    text("select pg_backend_pid() = ANY(pg_blocking_pids(:pid))"), {"pid": pid}
                ):
                    await asyncio.sleep(0.01)
                assert entry_id in await relay.dissolve_hop(session, node_transport_id=near_ids[0])
                assert entry_id in await removal
        finally:
            removal.cancel()
            await asyncio.gather(removal, return_exceptions=True)


async def test_pn_9_pn_10_panel_dedicated_route(
    anonymous, client, session, reality_params, hop_params, accepting_nodes,
):
    """PN-9, PN-10: inspect, publish, reassign and remove the route from the panel."""
    from base64 import b64decode
    from urllib.parse import unquote, urlsplit

    from sqlalchemy import select

    from control.app.models import AuditAction, AuditEntry, Credential, NodeTransport
    from control.app.services import users

    from .conftest import GENERATED_SSH_KEY
    from .test_a_private_node_reaches_only_its_user import HX, _node, _user
    from .test_what_a_user_gets_from_a_delivery_host_that_is_behind import the_token

    entry = await entry_node_serving_users(client, session, reality_params)
    await nodes.set_ssh_key(session, node_id=entry, ssh_private_key=GENERATED_SSH_KEY)
    await hop_to_a_leaf(client, hop_params, entry)
    far = await _node(client, reality_params, name="private")
    await nodes.set_node_state(session, node_id=far, state=NodeState.ACTIVE)
    owner = await _user(client, "everyone")
    other = await _user(client, "other")
    endpoint = f"/panel/nodes/{far}/owner"
    assert (await client.post(endpoint, data={"owner": owner}, headers=HX)).status_code == 200
    dialog = await client.get("/panel/hops/new")
    assert 'name="listener_port"' in dialog.text and "private (private)" in dialog.text
    template = (await nodes.user_facing_on(session, entry))[0]
    form = dict(entry_node_id=entry, leaf_node_id=far, transport_name=HOP_TRANSPORT,
                dedicated="yes", template_id=template.id, listener_port="4444")
    for side, address, peer in (("entry", "10.45.0.1/24", "10.45.0.2/24"),
                                ("leaf", "10.45.0.2/24", "10.45.0.1/24")):
        params = dict(hop_params, port=51822, tunnel_address=address, peer_tunnel_address=peer)
        form.update({f"{side}-{key}": str(value) for key, value in params.items()})
    denied = await anonymous.post("/panel/hops", data=form)
    assert denied.status_code == 303 and denied.headers["location"] == "/panel/login"
    assert (await confirm_panel_hop(client, form)).status_code == 200
    listener = await session.scalar(select(NodeTransport).where(
        NodeTransport.node_id == entry, NodeTransport.bound_hop_id.is_not(None)))
    hop = listener.bound_hop_id
    assert listener.applied_at is None and listener.params["port"] == 4444
    sibling = await _node(client, reality_params, name="second", address="192.0.2.72")
    chosen = await client.post(f"/panel/nodes/{sibling}/owner", data={"owner": owner}, headers=HX)
    assert chosen.status_code == 200
    second_form = {**form, "leaf_node_id": sibling, "listener_port": "4445"}
    for side, address, peer in (("entry", "10.46.0.1/24", "10.46.0.2/24"),
                                ("leaf", "10.46.0.2/24", "10.46.0.1/24")):
        second_form.update({f"{side}-port": "51821", f"{side}-tunnel_address": address,
                            f"{side}-peer_tunnel_address": peer})
    assert (await confirm_panel_hop(client, second_form)).status_code == 200
    direct = (await nodes.user_facing_on(session, far))[0]
    held = select(Credential.user_id, Credential.node_transport_id).where(
        Credential.node_transport_id.in_([direct.id, listener.id]))
    roles = select(AuditEntry.second_label).where(
        AuditEntry.action == AuditAction.NODE_ASSIGNED_TO_USER, AuditEntry.first_label == "private")
    assert "everyone" in set(await session.scalars(roles))
    table = (await client.get("/panel/nodes/table")).text
    assert "private direct — configured — pending apply" in table
    assert "private via entry-ru — configured — pending apply" in table
    await apply.apply_node(session, node_id=far)
    table = (await client.get("/panel/nodes/table")).text
    assert "private direct — applied" in table
    assert "private via entry-ru — configured — pending apply" in table
    await apply.apply_node(session, node_id=entry)
    assert "private via entry-ru — applied" in (await client.get("/panel/nodes/table")).text
    tokens = {person: await the_token(session, person) for person in (owner, other)}
    for state in (NodeState.DRAFT, NodeState.ACTIVE, NodeState.DEGRADED, NodeState.ACTIVE):
        await nodes.set_node_state(session, node_id=far, state=state)
        serving = state in NodeState.serving()
        refreshed = await client.get("/sub/" + tokens[owner])
        assert refreshed.status_code == 200
        labels = {unquote(urlsplit(uri).fragment).split(" · ")[-1]
                  for uri in b64decode(refreshed.content).decode().splitlines()}
        assert ("private" in labels) == serving
        assert ("private via entry-ru" in labels) == serving
        assert "entry-ru" in labels
        table = (await client.get("/panel/nodes/table")).text
        assert ("private direct — unavailable" in table) == (not serving)
        assert ("private via entry-ru — unavailable" in table) == (not serving)
        assert (owner, listener.id) in set(await session.execute(held))
    for choice, expected in (("everyone", {owner, other}), (owner, {owner}), (other, {other})):
        saved = await client.post(endpoint, data={"owner": choice}, headers=HX)
        assert saved.status_code == 200
        assert set(await session.execute(held)) == {
            (user, row) for user in expected for row in (direct.id, listener.id)
        }
        table = (await client.get("/panel/nodes/table")).text
        if choice == "everyone":
            assert "private direct — configured — pending apply" in table
            assert "private via entry-ru — configured — pending apply" in table
        for person, token in tokens.items():
            refreshed = await client.get("/sub/" + token)
            assert refreshed.status_code == 200
            labels = {unquote(urlsplit(uri).fragment).split(" · ")[-1]
                      for uri in b64decode(refreshed.content).decode().splitlines()}
            assert ("private" in labels) == (person in expected)
            assert ("private via entry-ru" in labels) == (person in expected)
            assert "entry-ru" in labels
        assert await relay.exit_through_hop(session, await nodes.get_node(session, entry)) == (
            ENTRY_EXIT_ADDRESS)

    await users.revoke(session, user_id=other)
    assert "private via entry-ru — unavailable" in (await client.get("/panel/nodes/table")).text
    saved = await client.post(endpoint, data={"owner": "everyone"}, headers=HX)
    assert saved.status_code == 200
    await nodes.set_node_state(session, node_id=far, state=NodeState.RETIRED)
    table = (await client.get("/panel/nodes/table")).text
    assert "private direct — unavailable" in table and "private via entry-ru — unavailable" in table
    refreshed = await client.get("/sub/" + tokens[owner])
    assert refreshed.status_code == 200
    labels = {unquote(urlsplit(uri).fragment).split(" · ")[-1]
              for uri in b64decode(refreshed.content).decode().splitlines()}
    assert "entry-ru" in labels and not {"private", "private via entry-ru"} & labels
    assert await relay.eligible_far_node(session, listener) is None
    newcomer = await _user(client, "newcomer")
    assert not any(user == newcomer for user, _ in await session.execute(held))
    removal = f"/panel/hops/{hop}/dissolve"
    assert "Remove the dedicated listener" in (await client.get(removal)).text
    assert (await client.post(removal, headers=HX)).status_code == 200
    table = (await client.get("/panel/nodes/table")).text
    assert "private via entry-ru" not in table
    assert "second via entry-ru — unavailable" in table
    await nodes.set_node_state(session, node_id=sibling, state=NodeState.ACTIVE)
    assert "second via entry-ru — configured — pending apply" in (
        await client.get("/panel/nodes/table")).text
    second_listener = await session.scalar(select(NodeTransport).where(
        NodeTransport.node_id == entry, NodeTransport.bound_hop_id.is_not(None)))
    near = await session.get(NodeTransport, second_listener.bound_hop_id)
    leaf_id = near.peer_node_transport_id
    near.enabled = False
    await session.commit()
    assert "second via entry-ru — unavailable" in (await client.get("/panel/nodes/table")).text
    near.enabled = True
    await session.commit()
    await nodes.set_node_state(session, node_id=entry, state=NodeState.RETIRED)
    assert await relay.eligible_far_node(session, second_listener) is None
    assert "second via entry-ru — unavailable" in (await client.get("/panel/nodes/table")).text
    await session.delete(near)
    await session.commit()
    table = (await client.get("/panel/nodes/table")).text
    assert "Through entry unavailable — missing peer" in table
    assert f"/panel/hops/{leaf_id}/dissolve" in (await client.get("/panel/hops/table")).text
    confirmation = (await client.get(f"/panel/hops/{leaf_id}/dissolve")).text
    assert "Only the leaf end remains" in confirmation and "apply second" in confirmation
    endpoint = f"/panel/nodes/{sibling}/owner"
    assert "Apply second to update credentials" in (await client.get(endpoint)).text
    saved = await client.post(endpoint, data={"owner": "everyone"}, headers=HX)
    assert saved.status_code == 200 and "apply second to update credentials" in saved.text
    reassigned = await client.post(endpoint, data={"owner": owner}, headers=HX)
    assert reassigned.status_code == 200 and "apply second to update credentials" in reassigned.text


@pytest.mark.parametrize("carrier", [HOP_TRANSPORT, "vless-xhttp"])
async def test_pn_3_pn_5_independent_links_on_a_shared_private_route(
    client, session, reality_params, hop_params, monkeypatch, carrier,
):
    """PN-3, PN-5: private grants and link picks govern all three render paths."""
    from sqlalchemy import select

    from control.app.models import Credential, NodeTransport, PendingWithdrawal
    from control.app.services import access, console, delivery, links, subscriptions, users

    async def unconfirmed(session, node_ids):
        # No host contact. A successful return without clearing the markers
        # models an apply that could not measure the running services.
        return dict.fromkeys(node_ids)

    monkeypatch.setattr(apply, "apply_nodes", unconfirmed)
    entry = await entry_node_serving_users(client, session, reality_params)
    owner = await users.create_user(session, nickname="primary")
    leaf = await nodes.create_node(
        session, name="private", address="192.0.2.77", location_label="Private"
    )
    leaf_id = leaf.id
    await nodes.set_owner(session, node_id=leaf_id, owner_user_id=owner.id)
    guest = await users.create_user(
        session, nickname="guest", scope=access.UserScope(private_ids=[leaf_id])
    )
    guest_id = guest.id
    inherited = (await links.list_links(session, guest_id))[0].id
    narrow, _ = await links.create_link(session, guest_id, label="entry", node_ids=[entry])
    narrow_id = narrow.id
    await nodes.set_node_state(session, node_id=leaf_id, state=NodeState.ACTIVE)
    direct = await nodes.enable_and_grant(
        session, node_id=leaf_id, transport_name=USER_TRANSPORT, params=reality_params
    )
    near, far = "10.45.0.1/24", "10.45.0.2/24"
    tcp = carrier != HOP_TRANSPORT
    await relay.establish_hop(
        session, entry_node_id=entry, leaf_node_id=leaf_id, transport_name=carrier,
        dedicated=True,
        entry_params={} if tcp else {
            **hop_params, "tunnel_address": near, "peer_tunnel_address": far,
        },
        leaf_params={**reality_params, "port": 8444} if tcp else {
            **hop_params, "tunnel_address": far, "peer_tunnel_address": near,
        },
    )
    listener = await session.scalar(select(NodeTransport).where(
        NodeTransport.bound_hop_id.is_not(None)
    ))
    direct_id, listener_id = direct.id, listener.id
    bound_name = listener.config_name
    held = select(Credential.subscription_id, Credential.subject).where(
        Credential.node_transport_id.in_([direct_id, listener_id])
    )
    pairs = (await session.execute(held)).all()
    assert len(pairs) == len({subject for _, subject in pairs}) == 4
    primary = (await links.list_links(session, owner.id))[0].id
    assert {link for link, _ in pairs} == {inherited, primary}
    assert len(await subscriptions.entries_for(session, guest, subscription_id=inherited)) == 3
    assert len(await subscriptions.entries_for(session, guest, subscription_id=narrow_id)) == 1

    async def bound_subjects():
        configs = await apply.render_for_node(session, await nodes.get_node(session, entry))
        return {peer["id"] for inbound in json.loads(configs[bound_name])["inbounds"]
                for peer in inbound["settings"].get("clients", [])}

    assert len(await bound_subjects()) == 2
    # Deliberately leave stale identities, as a second line of defence at render time.
    await access.set_user_scope(session, guest_id, all_public=True)
    assert len(await bound_subjects()) == 1
    assert len(await subscriptions.entries_for(session, guest, subscription_id=inherited)) == 1
    assert len(await delivery.artifacts_for_node(session, leaf, [direct])) == 2
    guest_row = next(row for row in await console.user_rows(session) if row.id == guest_id)
    assert guest_row.transports_served == guest_row.transports_serving == 1
    await session.rollback()

    outcome = await access.update_user_scope(session, guest_id, access.UserScope())
    assert set(outcome) == {leaf_id, entry}
    assert all(failure.why == apply.NotUpdated.UNCONFIRMED for failure in outcome.values())
    assert len((await session.execute(held)).all()) == 2
    assert set(await session.scalars(select(PendingWithdrawal.node_id).where(
        PendingWithdrawal.subscription_id == inherited
    ))) == {leaf_id, entry}
    await nodes.set_node_state(session, node_id=leaf_id, state=NodeState.RETIRED)
    assert not (await session.execute(held)).all()
    assert not await bound_subjects()


async def test_ht_11_reviewing_a_tcp_route_keeps_the_existing_awg_exit(
    client, session, reality_params, hop_params,
):
    """HT-11: a separate TCP review leaves both serving AmneziaWG ends and grants intact."""
    from hashlib import sha256

    from control.app.services import users

    entry = await entry_node_serving_users(client, session, reality_params)
    leaf = await hop_to_a_leaf(client, hop_params, entry)
    await nodes.set_node_state(session, node_id=leaf, state=NodeState.ACTIVE)
    owner = await users.create_user(session, nickname="primary")
    draft = await nodes.create_node(
        session, name="candidate", address="192.0.2.77", location_label="Test",
        owner_user_id=owner.id,
    )

    async def current():
        session.expire_all()
        (near, far), = await relay.list_hops(session)
        assert near.enabled and far.enabled and relay.paired(near, far)
        assert near.node.state == far.node.state == NodeState.ACTIVE
        assert near.transport_name == HOP_TRANSPORT and not near.dedicated
        assert (near.node_id, far.node_id) == (entry, leaf)
        assert await relay.exit_through_hop(session, near.node) == ENTRY_EXIT_ADDRESS
        configs = await apply.render_for_node(session, near.node)
        assert json.loads(configs[USER_TRANSPORT])["inbounds"][0]["settings"]["clients"]
        # Compare both configurations without printing key material on failure.
        pair = [configs, await apply.render_for_node(session, far.node)]
        return near.id, far.id, sha256(json.dumps(pair, sort_keys=True).encode()).digest()

    candidate = draft.id
    before = await current()
    review = await client.post("/panel/hops", data={
        "entry_node_id": entry, "leaf_node_id": candidate, "dedicated": "yes",
        "transport_name": "vless-xhttp", "vless-xhttp-leaf-port": "8444",
        "vless-xhttp-leaf-decoy_host": "www.example.com",
        "vless-xhttp-leaf-decoy_port": "443",
        "vless-xhttp-leaf-server_names": "www.example.com",
    })
    assert review.status_code == 200 and 'name="confirmation"' in review.text
    assert "candidate" in review.text and "TCP 8444" in review.text
    assert "outbound only" in review.text and "dedicated" in review.text
    assert await current() == before
    assert not await relay.hop_ends(session, candidate)


@pytest.mark.parametrize("shared_tcp", [True, False])
async def test_ht_1_ht_7_ht_8_pn_5_mixed_hops_bind_and_render(
    client, session, reality_params, hop_params, shared_tcp
):
    """HT-1, HT-7, HT-8, PN-5: a dedicated listener binds alongside a different shared transport."""
    from sqlalchemy import select

    from control.app.models import NodeTransport

    entry = await entry_node_serving_users(client, session, reality_params)
    user = (await client.post("/api/users", json={"nickname": "owner"})).json()["id"]
    for dedicated in (False, True):
        index = 1 + int(dedicated)
        leaf = (await client.post("/api/nodes", json={
            "name": f"exit-{index}", "address": f"192.0.2.{index}", "location_label": "fixture",
        })).json()["id"]
        if dedicated:
            await nodes.set_owner(session, node_id=leaf, owner_user_id=user)
        if shared_tcp != dedicated:
            params = dict(transport_name="vless-xhttp", entry_params={}, leaf_params=reality_params)
        else:
            params = dict(transport_name=HOP_TRANSPORT,
                          entry_params=dict(hop_params, tunnel_address=ENTRY_TUNNEL,
                                            peer_tunnel_address=LEAF_TUNNEL),
                          leaf_params=dict(hop_params, tunnel_address=LEAF_TUNNEL,
                                           peer_tunnel_address=ENTRY_TUNNEL))
        response = await client.post("/api/hops", json={
            "entry_node_id": entry, "leaf_node_id": leaf, "dedicated": dedicated, **params,
        })
        assert response.status_code == 201
    near = response.json()["entry"]["id"]
    listener = (await session.scalars(select(NodeTransport).where(
        NodeTransport.node_id == entry, NodeTransport.bound_hop_id == near))).one()
    assert listener.dedicated
    configs = await apply.render_for_node(session, await nodes.get_node(session, entry))
    hop = json.loads(configs[listener.config_name])["outbounds"][0]
    assert hop["protocol"] == ("freedom" if shared_tcp else "vless")
    placed = await nodes.get_node(session, entry)
    ends = await relay.hop_ends(session, entry)
    tcp_end = next(end for end in ends if end.hop_machine_id)
    tcp_peer = await relay.peer_of(session, tcp_end)
    leaf_configs = await apply.render_for_node(session, tcp_peer.node)
    assert tcp_peer.config_name in leaf_configs
    assert leaf_configs == await apply.render_for_node(session, tcp_peer.node)
    tcp_peer.enabled = False
    closed = await apply.render_for_node(session, placed)
    for row in await nodes.user_facing_on(session, entry):
        outbound = json.loads(closed[row.config_name])["outbounds"][0]
        if row.dedicated != shared_tcp:
            assert outbound == {"tag": "hop", "protocol": "blackhole"}
        else:
            assert outbound["protocol"] == "freedom" and outbound["sendThrough"]
    if tcp_end.dedicated:
        tcp_peer.enabled = True
        ordinary = next(row for row in await nodes.user_facing_on(session, entry)
                        if not row.dedicated)
        tcp_peer.peer_node_transport_id = None
        for missing in (False, True):
            if missing:
                await session.delete(tcp_peer)
            await session.flush()
            reapplied = await apply.render_for_node(session, placed)
            private = json.loads(reapplied[listener.config_name])
            assert private["outbounds"][0] == {"tag": "hop", "protocol": "blackhole"}
            assert private["inbounds"][0]["settings"]["clients"] == []
            assert reapplied[ordinary.config_name] == configs[ordinary.config_name]
