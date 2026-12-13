"""A node given to one user reaches that user and nobody else.

WHAT: ``nodes.set_owner`` through the panel, then the fan-outs that grant on a node: an
      apply putting it into service, a user added later, and switching it back.
WHY:  the owner wants a node for one person — absent from every other subscription and
      refusing every other connection. Both follow from who holds a credential, so that
      is what is asserted, plus the one topology it must never take: a hop's far end.
HOW:  the shared ``accepting_nodes`` harness, so this proves the control plane's own
      bookkeeping after a push the host accepted — never that a tunnel carries.
"""

from control.app.services import nodes, subscriptions, users

from .conftest import GENERATED_SSH_KEY

NODE_ADDRESS = "192.0.2.71"
HX = {"HX-Request": "true"}


async def _node(client, reality_params, *, name: str) -> str:
    created = await client.post(
        "/api/nodes",
        json={
            "name": name, "address": NODE_ADDRESS, "location_label": "Testland",
            "ssh_host": NODE_ADDRESS, "ssh_private_key": GENERATED_SSH_KEY,
        },
    )
    assert created.status_code == 201, created.text
    node_id = created.json()["id"]
    enabled = await client.post(
        f"/api/nodes/{node_id}/transports",
        json={"transport_name": "vless-reality", "params": reality_params},
    )
    assert enabled.status_code == 201, enabled.text
    return node_id


async def _user(client, nickname: str) -> str:
    created = await client.post("/api/users", json={"nickname": nickname})
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def _entries(session, user_id: str) -> int:
    session.expire_all()
    return len(await subscriptions.entries_for(session, await users.get_user(session, user_id)))


async def test_a_private_node_is_in_its_users_link_and_nobody_elses(
    client, session, reality_params, accepting_nodes
) -> None:
    anna = await _user(client, "anna")
    boris = await _user(client, "boris")
    node_id = await _node(client, reality_params, name="private")

    given = await client.post(f"/panel/nodes/{node_id}/owner", data={"owner": anna}, headers=HX)
    assert given.status_code == 200, given.text
    applied = await client.post(f"/panel/nodes/{node_id}/apply", headers=HX)
    assert applied.status_code == 200, applied.text

    assert await _entries(session, anna) == 1
    assert await _entries(session, boris) == 0

    # A user added after it is serving is not handed it either.
    carl = await _user(client, "carl")
    assert await _entries(session, carl) == 0

    screen = await client.get("/panel/nodes")
    assert "only anna receives this node" in screen.text


async def test_making_a_serving_node_private_takes_it_from_everyone_else_and_back(
    client, session, reality_params, accepting_nodes
) -> None:
    anna = await _user(client, "anna")
    boris = await _user(client, "boris")
    node_id = await _node(client, reality_params, name="shared")
    await client.post(f"/panel/nodes/{node_id}/apply", headers=HX)
    assert await _entries(session, boris) == 1

    await client.post(f"/panel/nodes/{node_id}/owner", data={"owner": anna}, headers=HX)
    assert await _entries(session, anna) == 1
    assert await _entries(session, boris) == 0

    await client.post(f"/panel/nodes/{node_id}/owner", data={"owner": ""}, headers=HX)
    assert await _entries(session, boris) == 1


async def test_a_private_node_is_never_a_hops_far_end(
    client, session, reality_params, accepting_nodes
) -> None:
    anna = await _user(client, "anna")
    node_id = await _node(client, reality_params, name="private")
    await client.post(f"/panel/nodes/{node_id}/owner", data={"owner": anna}, headers=HX)
    entry = await client.post(
        "/api/nodes", json={"name": "entry", "address": "192.0.2.72", "location_label": "RU"}
    )
    from control.app.errors import DomainError
    from control.app.services import relay

    try:
        await relay.establish_hop(
            session, entry_node_id=entry.json()["id"], leaf_node_id=node_id,
            transport_name="wireguard", entry_params={}, leaf_params={},
        )
    except DomainError as exc:
        assert "cannot be a hop's far end" in exc.message
    else:
        raise AssertionError("a private node was made the far end of a hop")
    assert (await nodes.get_node(session, node_id)).owner_user_id == anna
