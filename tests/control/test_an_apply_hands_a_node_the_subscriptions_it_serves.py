"""What an apply places on a host so a user can refresh against it — M27.2.

WHAT: the artifacts ``apply.apply_node`` hands a node: which subscriptions are in them,
      what is NOT in them, what they are named, and what happens to the ones a later
      apply no longer renders.
WHY:  M27. The refresh endpoint lives wherever the control plane lives, so a user
      inside Russia loses it at exactly the moment a node is blocked. What moves to the
      node is the rendered result, pushed on apply over the channel that already
      exists — and the whole question the milestone turns on is what a seized host then
      holds. Two answers are asserted here rather than argued: no other node's address,
      and no user's token.
HOW:  the shared ``accepting_nodes`` harness with one more double over it, so this file
      can read what was handed to the host. Nothing here proves a file reached a disk,
      and nothing here proves anything serves it — nothing does yet.

      ONE TEST DELIBERATELY DOES NOT TAKE THAT HARNESS: the refusal path now opens a
      real ``NodeConnection``, and what is asserted there is that a record the SSH layer
      cannot build a session from still comes back as the refusal rather than as an
      internal error. A double would be standing in for exactly the code under test.
"""

import base64
import io
import zipfile

import pytest
from sqlalchemy import select, update

from control.app.models import Node, NodeTransport, Subscription
from control.app.services import apply, delivery, nodes
from control.app.services import transports as transports_service
from edge.bootstrap import delivery as node_delivery
from edge.bootstrap.delivery import ARTIFACT_NAME
from edge.bootstrap.ssh import NodeUnreachable
from edge.registry import SubscriptionFormat, discover

from .conftest import GENERATED_SSH_KEY, pinned

# RFC 5737 documentation addresses, as everywhere in this zone. Never dialled — the
# connection is replaced — but a node record has to name something, and these two have
# to differ because the narrowing is asserted by looking for one of them.
#
# NAMES rather than the RFC 5737 addresses these were, and since M27.6 that is the
# subject rather than a fixture detail: a host registered by address serves no delivery,
# so it is handed no material either. Reserved for documentation, and never resolved.
FIRST_ADDRESS = "first.example.test"
SECOND_ADDRESS = "second.example.test"

# Every transport this image both OFFERS and serialises into the v1 URI list. The
# declaration, never a name: a transport added later is exercised here by arriving, and
# one that only produces a file is covered by the archive assertions below.
URI_TRANSPORTS = sorted(
    name
    for name, meta in discover().items()
    if SubscriptionFormat.V1_URI_LIST in meta.subscription_formats
    and name in transports_service.offerable_transports()
)

# The operator half of such a transport's parameters, filtered per transport against its
# own model so one literal serves every member.
URI_PARAMS: dict[str, object] = {
    "port": 8443,
    "decoy_host": "www.example.com",
    "decoy_port": 443,
    "server_names": ["www.example.com"],
    "server_name": "front.example.com",
    "certificate_path": "/etc/hashi/certs/fullchain.pem",
    "certificate_key_path": "/etc/hashi/certs/privkey.pem",
}

pytestmark = pytest.mark.skipif(
    not URI_TRANSPORTS,
    reason="this image offers no transport that serialises into the v1 URI list",
)


@pytest.fixture(params=URI_TRANSPORTS)
def uri_transport(request) -> str:
    return request.param


class Handed:
    """Every artifact the most recent apply handed a host.

    Replaced per apply rather than appended to, because the real placement replaces the
    host's whole delivery directory: a list that grew across applies would let a test
    see material that is no longer on the node.
    """

    def __init__(self) -> None:
        self.artifacts: list[node_delivery.Artifact] = []
        self.pushes = 0
        # And the other call an apply can make — M27.4. A host that is not a delivery
        # host is not pushed an empty set, it is stripped: the two are different states
        # on the host and have to be different facts here.
        self.removals = 0


@pytest.fixture
def handed(accepting_nodes, monkeypatch) -> Handed:
    """The accepting node, watched — layered over the shared harness, not replacing it.

    ``pinned`` still runs, comparing this double against the one already installed,
    which is itself pinned to the real function.
    """
    watched = Handed()
    accepting = node_delivery.place_delivery
    stripping = node_delivery.remove_delivery

    async def place_delivery(connection, *, artifacts) -> None:
        watched.artifacts = list(artifacts)
        watched.pushes += 1
        await accepting(connection, artifacts=artifacts)

    async def remove_delivery(connection) -> bool:
        watched.removals += 1
        return await stripping(connection)

    pinned(monkeypatch, node_delivery, "place_delivery", place_delivery)
    pinned(monkeypatch, node_delivery, "remove_delivery", remove_delivery)
    return watched


def params_for(transport_name: str, **overrides) -> dict[str, object]:
    """The operator-supplied half, minus knobs this transport does not declare."""
    from edge.registry import profile  # noqa: PLC0415

    declared = set(profile(transport_name).params_model.model_fields)
    supplied = {**URI_PARAMS, **overrides}
    return {key: value for key, value in supplied.items() if key in declared}


async def a_reachable_node(client, *, name: str, address: str) -> str:
    created = await client.post(
        "/api/nodes",
        json={
            "name": name,
            "address": address,
            "location_label": "Testland",
            "ssh_host": address,
            "ssh_private_key": GENERATED_SSH_KEY,
        },
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def enable(client, node_id: str, transport_name: str):
    return await client.post(
        f"/api/nodes/{node_id}/transports",
        json={"transport_name": transport_name, "params": params_for(transport_name)},
    )


async def add_user(client, nickname: str) -> str:
    created = await client.post("/api/users", json={"nickname": nickname})
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def a_served_node(client, transport_name: str, *, name: str, address: str) -> str:
    """A node in service, carrying one user-facing transport."""
    node_id = await a_reachable_node(client, name=name, address=address)
    assert (await enable(client, node_id, transport_name)).status_code == 201
    assert (await client.post(f"/api/nodes/{node_id}/apply")).status_code == 200
    return node_id


def documents(handed: Handed) -> dict[str, str]:
    """The v1 documents that were pushed, decoded, by the name they were placed under."""
    return {
        artifact.name: base64.b64decode(artifact.content).decode()
        for artifact in handed.artifacts
        if artifact.shape is SubscriptionFormat.V1_URI_LIST
    }


def archives(handed: Handed) -> dict[str, list[str]]:
    """The archives that were pushed, as their entry names, by artifact name."""
    return {
        artifact.name: zipfile.ZipFile(io.BytesIO(artifact.content)).namelist()
        for artifact in handed.artifacts
        if artifact.shape is SubscriptionFormat.CLIENT_CONFIG_FILE
    }


async def the_token(session, user_id: str) -> str:
    found = await session.execute(
        select(Subscription).where(Subscription.user_id == user_id)
    )
    live = [row for row in found.scalars().unique() if row.is_active]
    assert live, "the user has no live subscription, so there is nothing to push for them"
    return live[0].token


# --- what is handed over -----------------------------------------------------------


async def test_an_apply_hands_the_host_both_shapes_of_its_own_users_subscription(
    client, session, uri_transport: str, handed: Handed
) -> None:
    """The step itself: the material a user would fetch is on the node after an apply."""
    boris = await add_user(client, "boris")
    node_id = await a_served_node(client, uri_transport, name="entry", address=FIRST_ADDRESS)

    session.expire_all()
    token = await the_token(session, boris)
    name = delivery.artifact_name(node_id, token)

    assert set(documents(handed)) == {name}, handed.artifacts
    assert set(archives(handed)) == {name}, (
        "only one of the two shapes was pushed, so a refresh against this host answers "
        "one of them with nothing"
    )
    assert FIRST_ADDRESS in documents(handed)[name], (
        "the document pushed to the host does not name the host, so a user refreshing "
        "against it gets a subscription that reaches nothing"
    )


async def test_the_pushed_document_names_no_other_node(
    client, session, uri_transport: str, handed: Handed
) -> None:
    """The narrowing, asserted on the bytes — ``docs/decisions.md``, 2026-09-26.

    A subscription names every node a user may use, and pushing it whole would put the
    fleet's leaf addresses on the machine the arrangement this milestone is for treats
    as the expendable one.
    """
    await add_user(client, "boris")
    entry = await a_served_node(client, uri_transport, name="entry", address=FIRST_ADDRESS)
    await a_served_node(client, uri_transport, name="leaf", address=SECOND_ADDRESS)

    # The second node's apply granted the user material on it too, so re-applying the
    # first is the moment a whole subscription would carry both addresses.
    assert (await client.post(f"/api/nodes/{entry}/apply")).status_code == 200

    pushed = "\n".join(documents(handed).values())
    assert FIRST_ADDRESS in pushed, pushed
    assert SECOND_ADDRESS not in pushed, (
        "the artifact pushed to one host names another node — a seized delivery host "
        "now yields the address of a node its users were never told about"
    )


async def test_what_is_pushed_is_named_by_a_digest_and_never_by_the_token(
    client, session, uri_transport: str, handed: Handed
) -> None:
    """The store decision, asserted where it can be checked: no token reaches a node.

    A seized delivery host must not yield the live bearer credential of every user it
    serves — those tokens also open the un-narrowed document on the control plane, they
    have no expiry, and the URL is the only artefact a user holds.
    """
    boris = await add_user(client, "boris")
    await a_served_node(client, uri_transport, name="entry", address=FIRST_ADDRESS)

    session.expire_all()
    token = await the_token(session, boris)

    for artifact in handed.artifacts:
        assert token not in artifact.name, (
            "a user's token is the name of a file on the node: seizing the host hands "
            "over every live subscription URL"
        )
        assert token.encode() not in artifact.content, (
            "a user's token is inside the material placed on the node"
        )
    assert handed.artifacts, "nothing was pushed, so this proves nothing"


async def test_the_material_on_a_host_names_nobody(
    client, session, uri_transport: str, handed: Handed
) -> None:
    """Who a host serves is not something the host is told in words.

    The labels in a subscription are the node's own — a country and a display name —
    and the nickname an operator types is theirs, not the fleet's.
    """
    await add_user(client, "a-nickname-nothing-else-would-produce")
    await a_served_node(client, uri_transport, name="entry", address=FIRST_ADDRESS)

    for artifact in handed.artifacts:
        assert b"a-nickname-nothing-else-would-produce" not in artifact.content, (
            "a user's nickname is in the material on the node"
        )


# --- and what stops being handed over ------------------------------------------------


async def test_a_user_who_stops_being_served_here_is_gone_from_the_next_push(
    client, session, uri_transport: str, handed: Handed
) -> None:
    """The stop case, at the one scale an apply can close it.

    ``docs/decisions.md`` (2026-09-13) records that an apply never removes what an
    earlier one wrote. It is not true of this directory, and this is why: an artifact
    is a rendered subscription, and one left behind after its holder was revoked is a
    document that keeps being served to whoever can still fetch it.
    """
    boris = await add_user(client, "boris")
    kolya = await add_user(client, "kolya")
    node_id = await a_served_node(client, uri_transport, name="entry", address=FIRST_ADDRESS)

    session.expire_all()
    gone = delivery.artifact_name(node_id, await the_token(session, boris))
    stays = delivery.artifact_name(node_id, await the_token(session, kolya))
    assert {gone, stays} <= set(documents(handed)), handed.artifacts

    # Revocation, which re-pushes every node the user was on — so the removal is
    # reached the way an operator reaches it rather than by applying by hand.
    revoked = await client.post(f"/api/users/{boris}/revoke")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["complete"] is True, revoked.json()

    assert node_id
    assert set(documents(handed)) == {stays}, (
        "a revoked user's rendered subscription is still on the host after an apply "
        "that no longer renders it"
    )


async def test_a_node_carrying_nobody_is_pushed_an_empty_set(
    client, session, uri_transport: str, handed: Handed
) -> None:
    """A host with no users still gets a push, and the push is empty.

    That is what makes the directory a replacement rather than an accumulation: the
    empty set is the only way a host that stopped carrying anybody stops holding their
    material.
    """
    node_id = await a_served_node(client, uri_transport, name="entry", address=FIRST_ADDRESS)

    assert handed.pushes == 1, "the apply did not reach the delivery push at all"
    assert handed.artifacts == [], (
        f"a node with no users was handed material anyway: {handed.artifacts}"
    )
    assert node_id


# --- the seam itself -----------------------------------------------------------------


async def test_material_is_never_rendered_over_another_nodes_rows(
    client, session, uri_transport: str, handed: Handed
) -> None:
    """The narrowing held at the seam, not assumed of the caller.

    Rows from another node would put that node's address into this host's artifact, and
    nothing downstream could see it.
    """
    await add_user(client, "boris")
    entry = await a_served_node(client, uri_transport, name="entry", address=FIRST_ADDRESS)
    second = await a_served_node(client, uri_transport, name="leaf", address=SECOND_ADDRESS)

    session.expire_all()
    listed = await session.execute(
        select(NodeTransport).where(NodeTransport.node_id == second)
    )
    theirs = list(listed.scalars().unique())
    mine = await nodes.get_node(session, entry)

    with pytest.raises(ValueError):
        await delivery.artifacts_for_node(session, mine, theirs)


def test_a_derived_name_is_one_this_node_package_will_place() -> None:
    """The two zones' halves of one name, pinned against each other.

    ``control`` derives it and ``edge`` decides what a name may be. A derivation that
    outgrew that rule would be refused on the node, per artifact, on every apply.
    """
    name = delivery.artifact_name("node-1", "a" * 43)
    assert ARTIFACT_NAME.match(name), name
    assert delivery.artifact_name("node-1", "a" * 43) == name, "the same token named two files"
    assert delivery.artifact_name("node-1", "b" * 43) != name


def test_one_subscription_is_a_different_name_on_every_host() -> None:
    """M27.3's decision, asserted where it is derived.

    The listener a delivery host runs serves the file its path names and hashes nothing,
    so the name IS the credential that fetches the artifact. Without the node's own id
    in the derivation, the names on a seized host would fetch the same users' artifacts
    from every other delivery host — which is the cross-host narrowing this milestone is
    for. See ``docs/decisions.md``, 2026-09-26.
    """
    token = "a" * 43
    assert delivery.artifact_name("node-1", token) != delivery.artifact_name("node-2", token)


async def test_a_node_with_nothing_enabled_is_refused_and_stripped(
    client, session, uri_transport: str, handed: Handed
) -> None:
    """The stop case, CLOSED — M27.4, and this test used to pin it open.

    Withdraw a node's only transport and press apply: ``apply_node`` still answers
    "nothing to apply" and still pushes nothing, and it now reaches the host for one
    thing before it does — the delivery material an earlier apply left there, which is
    its ex-users' rendered subscriptions and the client halves in them, on a host this
    control plane will never push to again.

    What is unchanged is everything else about the refusal: 409, no state written, and a
    node still running whatever it was last given.
    """
    await add_user(client, "boris")
    node_id = await a_served_node(client, uri_transport, name="entry", address=FIRST_ADDRESS)
    assert handed.pushes == 1 and handed.artifacts, "the first apply pushed nothing"

    rows = await session.execute(select(NodeTransport).where(NodeTransport.node_id == node_id))
    only = next(iter(rows.scalars().unique()))
    withdrawn = await client.post(
        f"/api/transports/{only.id}/state", json={"enabled": False}
    )
    assert withdrawn.status_code == 200, withdrawn.text

    refused = await client.post(f"/api/nodes/{node_id}/apply")

    assert refused.status_code == 409, refused.text
    said = refused.json()["error"]["message"]
    assert handed.pushes == 1, (
        f"the refused apply pushed material to a host it refuses to configure: {said}"
    )
    assert handed.removals == 1, (
        "the refused apply left the host holding its ex-users' subscriptions, which is "
        f"the state M27.4 closes: {said}"
    )
    # WHICH 409, not merely a 409: a future change refusing this apply for another
    # reason would keep a status assertion green while the path under test stopped
    # being reachable.
    assert apply.DELIVERY_TAKEN_BACK in said, said
    assert apply.NOTHING_CHANGED_ON_THE_NODE not in said, (
        "the refusal tells the operator nothing on the node was changed, in the one "
        f"case where something was: {said}"
    )


async def test_a_refused_apply_on_a_host_holding_nothing_says_what_it_always_said(
    client, session, uri_transport: str, handed: Handed, monkeypatch
) -> None:
    """The common case, and the one M18.1's sentence was written for.

    Almost every host this refusal is read on never held delivery material — every host
    in this product did not, until M27.2 — so the removal finds nothing and the operator
    reads exactly the sentence they read before. A clause that appeared on every refusal
    would be a change to the one screen M18's acceptance walked.
    """

    async def remove_delivery(connection) -> bool:
        handed.removals += 1
        return False

    pinned(monkeypatch, node_delivery, "remove_delivery", remove_delivery)
    await add_user(client, "boris")
    node_id = await a_served_node(client, uri_transport, name="entry", address=FIRST_ADDRESS)
    rows = await session.execute(select(NodeTransport).where(NodeTransport.node_id == node_id))
    only = next(iter(rows.scalars().unique()))
    assert (
        await client.post(f"/api/transports/{only.id}/state", json={"enabled": False})
    ).status_code == 200

    refused = await client.post(f"/api/nodes/{node_id}/apply")

    assert refused.status_code == 409, refused.text
    said = refused.json()["error"]["message"]
    assert handed.removals == 1, "the host was not even asked whether it held any"
    assert apply.NOTHING_CHANGED_ON_THE_NODE in said, said
    assert apply.DELIVERY_TAKEN_BACK not in said, (
        f"the operator is told material was removed from a host that held none: {said}"
    )


async def test_a_refused_apply_that_could_not_reach_the_host_says_so(
    client, session, uri_transport: str, handed: Handed, monkeypatch
) -> None:
    """And the third outcome, which is the one that leaves something behind.

    The refusal itself is unchanged — a node with nothing enabled is not a failed node,
    whatever the host did — but "nothing on the node was changed" is now the whole of
    what this control plane can say about a box it could not dial, and the material it
    went there to take back is still sitting on it.
    """

    async def remove_delivery(connection) -> bool:
        handed.removals += 1
        raise NodeUnreachable("the node did not answer")

    pinned(monkeypatch, node_delivery, "remove_delivery", remove_delivery)
    await add_user(client, "boris")
    node_id = await a_served_node(client, uri_transport, name="entry", address=FIRST_ADDRESS)
    rows = await session.execute(select(NodeTransport).where(NodeTransport.node_id == node_id))
    only = next(iter(rows.scalars().unique()))
    assert (
        await client.post(f"/api/transports/{only.id}/state", json={"enabled": False})
    ).status_code == 200

    refused = await client.post(f"/api/nodes/{node_id}/apply")

    assert refused.status_code == 409, refused.text
    said = refused.json()["error"]["message"]
    assert apply.DELIVERY_MAY_STILL_BE_THERE.strip() in said, said
    assert apply.NOTHING_CHANGED_ON_THE_NODE in said, (
        f"nothing was changed on this host, and the refusal no longer says so: {said}"
    )
    node = await client.get(f"/api/nodes/{node_id}")
    assert node.json()["state"] == "active", (
        "a host that could not be reached to strip delivery material marked the node "
        "degraded — a node with nothing enabled is not a failed node (M18.1)"
    )


def test_every_refusal_carries_the_clause_the_removal_corrects() -> None:
    """The substitution is by text, so this is what keeps it from quietly doing nothing.

    ``_nothing_to_apply`` swaps one named clause for another. A refusal reworded so that
    it no longer contains the first one would go on being returned unchanged — telling an
    operator nothing on the node was changed, on the host this control plane has just
    stripped — and every assertion about the other two outcomes would stay green.
    """
    for refusal in (
        apply.NOTHING_TO_APPLY_YET,
        apply.NOTHING_LEFT_TO_APPLY,
        apply.NOTHING_LEFT_TO_APPLY_UNPUSHED,
    ):
        assert apply.NOTHING_CHANGED_ON_THE_NODE in refusal, refusal


async def test_a_node_nothing_was_ever_pushed_to_is_not_told_material_may_be_there(
    client, handed: Handed, monkeypatch
) -> None:
    """The refusal an operator reads on a node they created a minute ago is unchanged.

    That sentence already says what can be known — a node with no transport row cannot
    say whether anything was ever pushed to this host, because a removed row takes the
    record of its own apply with it — and a hedge about delivery material added to it
    would fire on every first-run apply, which is how a warning stops being read.
    """

    async def remove_delivery(connection) -> bool:
        handed.removals += 1
        raise NodeUnreachable("the node did not answer")

    pinned(monkeypatch, node_delivery, "remove_delivery", remove_delivery)
    node_id = await a_reachable_node(client, name="fresh", address=FIRST_ADDRESS)

    refused = await client.post(f"/api/nodes/{node_id}/apply")

    assert refused.status_code == 409, refused.text
    said = refused.json()["error"]["message"]
    assert handed.removals == 1, "the host was not reached at all, so nothing was taken back"
    assert said == apply.NOTHING_TO_APPLY_YET, said


async def test_a_withdrawn_row_nothing_was_ever_pushed_from_is_still_reached(
    client, session, uri_transport: str, handed: Handed, monkeypatch
) -> None:
    """The third refusal: withdrawn rows, none of which ever reached the host.

    Both properties at once, because they pull in opposite directions. The host IS still
    reached — a row's ``applied_at`` is this control plane's record of its own pushes and
    says nothing about what else is on the box — and the refusal is left exactly as it
    was, because this is one of the two sentences that already tell the operator they
    cannot be told what was pushed here.
    """

    async def remove_delivery(connection) -> bool:
        handed.removals += 1
        raise NodeUnreachable("the node did not answer")

    pinned(monkeypatch, node_delivery, "remove_delivery", remove_delivery)
    node_id = await a_reachable_node(client, name="never-applied", address=FIRST_ADDRESS)
    assert (await enable(client, node_id, uri_transport)).status_code == 201
    rows = await session.execute(select(NodeTransport).where(NodeTransport.node_id == node_id))
    only = next(iter(rows.scalars().unique()))
    assert (
        await client.post(f"/api/transports/{only.id}/state", json={"enabled": False})
    ).status_code == 200

    refused = await client.post(f"/api/nodes/{node_id}/apply")

    assert refused.status_code == 409, refused.text
    said = refused.json()["error"]["message"]
    assert handed.removals == 1, (
        "a host no row of ours was ever applied to was not reached, so material an "
        f"earlier record placed there is never taken back: {said}"
    )
    assert said == apply.NOTHING_LEFT_TO_APPLY_UNPUSHED, said


async def test_a_record_with_no_host_on_it_is_not_dialled_at_all(
    client, handed: Handed
) -> None:
    """The arm above the connection: there is no host on this record to reach.

    ``target_for`` refuses a record with no address, no key, or a key this control plane
    cannot read, and it refuses it before anything is dialled — so the removal cannot be
    attempted and nothing about the host may be claimed either way.
    """
    created = await client.post(
        "/api/nodes",
        json={"name": "no-way-in", "address": FIRST_ADDRESS, "location_label": "Testland"},
    )
    assert created.status_code == 201, created.text

    refused = await client.post(f"/api/nodes/{created.json()['id']}/apply")

    assert refused.status_code == 409, refused.text
    assert handed.removals == 0, "a record with nothing to dial was dialled"
    assert refused.json()["error"]["message"] == apply.NOTHING_TO_APPLY_YET


async def test_a_host_key_that_will_not_import_is_still_a_refusal_and_not_a_500(
    client, session
) -> None:
    """The real ``NodeConnection``, and the one thing this path must never do.

    ``target_for`` checks the PRIVATE key (``nodes.ssh_key_is_usable``) and nothing checks
    the stored HOST key, which ``NodeConnection`` imports before the block that turns a
    failure into ``NodeUnreachable``. On an apply that gets as far as the connection that
    lands in ``apply_node``'s own catch-all; here it would escape the function entirely,
    because this call sits above both of its try blocks — and an apply refused for having
    nothing to apply would be answered as an internal error.
    """
    node_id = await a_reachable_node(client, name="bad-host-key", address=FIRST_ADDRESS)
    await session.execute(
        update(Node).where(Node.id == node_id).values(ssh_host_key="not-a-public-key")
    )
    await session.commit()

    refused = await client.post(f"/api/nodes/{node_id}/apply")

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["message"] == apply.NOTHING_TO_APPLY_YET


@pytest.mark.parametrize("_rules", [None], ids=["RR-1 RR-3 RR-4 RR-7 RR-9 RR-11"])
async def test_v2box_listener_and_scoped_snapshot(
    client, anonymous, session, handed, settings, monkeypatch, _rules,
):
    """RR-1 RR-3 RR-4 RR-7 RR-9 RR-11: opt-in belongs to exactly one listener."""
    import json
    import re
    from urllib.parse import parse_qs, urlsplit

    from control.app.services import links
    from edge.device_routing import Variant

    from .test_listed_sites_leave_from_the_entry import a_source_in_force

    await a_source_in_force(session, settings, monkeypatch)
    monkeypatch.setattr(settings, "routing_device_suffixes", ".EXAMPLE, .РФ")
    user_id = await add_user(client, "subscriber")
    first = await a_served_node(client, "vless-xhttp", name="first", address=FIRST_ADDRESS)
    second = await a_served_node(client, "vless-reality", name="second", address=SECOND_ADDRESS)
    token = await the_token(session, user_id)
    path = f"/sub/{token}"
    browser = {
        "host": "misleading.example", "x-forwarded-host": "wrong.example",
        "x-forwarded-proto": "https", "accept": "text/html",
        "sec-fetch-mode": "navigate", "sec-fetch-dest": "document",
    }

    def check_choices(page, url, *, rules):
        variants = (Variant.PLAIN, Variant.RULES) if rules else (Variant.PLAIN,)
        hrefs = re.findall(r'href="(v2box://install-sub\?[^"]+)"', page)
        targets = [parse_qs(urlsplit(href).query)["url"][0] for href in hrefs]
        if targets != [f"{url}?format={variant.value}" for variant in variants]:
            pytest.fail("unexpected subscription import targets", pytrace=False)
        downloads = re.findall(r'href="\?format=([^"]+)"', page)
        assert downloads == ["v1-uri-list", *variants]
        warning = "Direct traffic exposes your address" in page
        if ("With rules" in page) != rules or warning != rules:
            pytest.fail("unexpected rules choice or direct traffic warning", pytrace=False)

    def by_address(configs):
        return {p["outbounds"][0]["settings"]["vnext"][0]["address"]: p for p in configs}

    async def get(variant):
        response = await anonymous.get(path, params={"format": variant.value}, headers=browser)
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/json"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert "no-store" in response.headers["cache-control"]
        assert "set-cookie" not in response.headers
        return by_address(response.json())

    canonical = settings.public_base_url + path
    check_choices((await anonymous.get(path, headers=browser)).text, canonical, rules=False)
    ordinary = (await anonymous.get(path)).content
    plain = await get(Variant.PLAIN)
    assert set(plain) == {FIRST_ADDRESS, SECOND_ADDRESS}
    assert all("routing" not in p for p in plain.values())
    assert await get(Variant.RULES) == plain

    row_id = await session.scalar(select(NodeTransport.id).where(NodeTransport.node_id == first))
    switch = f"/panel/transports/{row_id}/device-bypass"
    screen = (await client.get("/panel/transports")).text
    assert switch in screen and "visible to the ISP" in screen
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', screen)[1]
    data = {"csrf_token": csrf, "state": "on"}
    assert (await anonymous.post(switch, data=data)).status_code == 303
    assert (await client.post(switch, data={"state": "on"})).status_code == 403
    assert (await client.post(switch, data={**data, "state": "yes"})).status_code == 422
    assert await get(Variant.RULES) == plain
    pushes = handed.pushes
    for _ in range(2):
        changed = await client.post(switch, data=data)
        assert changed.status_code == 200 and "nodes-changed" in changed.headers["hx-trigger"]
    assert handed.pushes == pushes
    check_choices((await anonymous.get(path, headers=browser)).text, canonical, rules=True)
    routed = await get(Variant.RULES)
    assert routed[SECOND_ADDRESS] == plain[SECOND_ADDRESS]
    policy = routed[FIRST_ADDRESS]["routing"]
    assert policy["domainStrategy"] == "IPOnDemand"
    domains = next(rule["domain"] for rule in policy["rules"] if "domain" in rule)
    assert {"domain:site0.example", "domain:example", "domain:xn--p1ai"} <= set(domains)
    assert await get(Variant.PLAIN) == plain
    assert (await anonymous.get(path)).content == ordinary

    # A link restricted to the second host cannot see the first host's opt-in.
    picked, reached = await links.create_link(session, user_id, label="second", node_ids=[second])
    assert reached.nodes_updated == [second]
    scoped = f"/sub/{picked.token}"
    page = await anonymous.get(scoped, headers=browser)
    check_choices(page.text, settings.public_base_url + scoped, rules=False)
    # The second host's new snapshot also stays plain for the wider link.
    other_name = delivery.artifact_name(second, token)
    other = {item.shape: item.content for item in handed.artifacts if item.name == other_name}
    check_choices(
        other[node_delivery.Page.HTML].decode(),
        f"https://{SECOND_ADDRESS}/sub/{other_name}", rules=False,
    )
    assert other[Variant.RULES] == other[Variant.PLAIN]

    assert (await client.post(f"/api/nodes/{first}/apply")).status_code == 200
    name = delivery.artifact_name(first, token)
    assert {item.name for item in handed.artifacts} == {name}
    snapshot = {item.shape: item.content for item in handed.artifacts}
    assert all(token.encode() not in body for body in snapshot.values())
    mirror = f"https://{FIRST_ADDRESS}/sub/{name}"
    check_choices(snapshot[node_delivery.Page.HTML].decode(), mirror, rules=True)
    for variant, expected in ((Variant.PLAIN, plain), (Variant.RULES, routed)):
        assert json.loads(snapshot[variant]) == [expected[FIRST_ADDRESS]]

    monkeypatch.setattr(settings, "routing_device_suffixes", "")
    assert await get(Variant.RULES) == plain
    monkeypatch.setattr(settings, "routing_device_suffixes", "example")
    assert (await client.post(switch, data={**data, "state": "off"})).status_code == 200
    check_choices((await anonymous.get(path, headers=browser)).text, canonical, rules=False)
    assert await get(Variant.RULES) == plain
    assert {item.shape: item.content for item in handed.artifacts} == snapshot
    assert (await client.post(f"/api/nodes/{first}/apply")).status_code == 200
    refreshed = {item.shape: item.content for item in handed.artifacts}
    check_choices(refreshed[node_delivery.Page.HTML].decode(), mirror, rules=False)
    assert refreshed[Variant.RULES] == snapshot[Variant.PLAIN]


@pytest.mark.parametrize("which,network", [
    pytest.param("always", "::ffff:0:0/96", id="RR-11 mapped direct network"),
    pytest.param("never", "::ffff:192.0.2.1/128", id="RR-11 mapped never-direct host"),
])
async def test_mapped_network_keeps_both_hosts_plain(
    client, anonymous, session, handed, settings, monkeypatch, which, network,
):
    """RR-11: an incompatible M34 network disables the whole device split."""
    from control.app.models import OwnerList
    from control.app.services import routing
    from edge.device_routing import Variant

    monkeypatch.setattr(settings, "routing_device_suffixes", "example")
    user_id = await add_user(client, "subscriber")
    node_id = await a_served_node(client, "vless-reality", name="first", address=FIRST_ADDRESS)
    row_id = await session.scalar(select(NodeTransport.id).where(NodeTransport.node_id == node_id))
    await nodes.set_device_bypass(session, row_id, enabled=True)
    path = "/sub/" + await the_token(session, user_id)
    plain = await anonymous.get(path, params={"format": Variant.PLAIN})
    assert len(plain.json()) == 1 and "routing" not in plain.json()[0]
    rules = {"format": Variant.RULES}
    assert "routing" in (await anonymous.get(path, params=rules)).json()[0]

    await routing.add_owner_entry(session, which=OwnerList(which), value=network)
    assert (await anonymous.get(path, params=rules)).content == plain.content
    assert (await client.post(f"/api/nodes/{node_id}/apply")).status_code == 200
    snapshot = {item.shape: item.content for item in handed.artifacts}
    assert snapshot[Variant.RULES] == snapshot[Variant.PLAIN] == plain.content
