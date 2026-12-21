"""A node given to one user reaches that user and nobody else.

WHAT: ``nodes.set_owner`` through the panel, then the fan-outs that grant on a node: an
      apply putting it into service, a user added later, and switching it back.
WHY:  the owner wants a node for one person — absent from every other subscription and
      refusing every other connection. Both follow from who holds a credential, so that
      is what is asserted, plus the one topology it must never take: a hop's far end.
HOW:  the shared ``accepting_nodes`` harness, so this proves the control plane's own
      bookkeeping after a push the host accepted — never that a tunnel carries.
"""

import asyncio
import hashlib
import html
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import asyncssh
import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import NodeOperationFailed
from control.app.models import AuditEntry, Credential, Node, NodeState, PendingWithdrawal, User
from control.app.services import apply, console, delivery, links, nodes, subscriptions, users
from edge.bootstrap import NodeUnreachable
from edge.bootstrap import delivery as host_delivery
from edge.bootstrap.delivery import place_delivery as place_delivery_files
from edge.bootstrap.delivery_site import DELIVERY_LAYER4, DELIVERY_PORT, DELIVERY_SERVICE
from edge.health import listening
from edge.registry import SubscriptionFormat

from .conftest import GENERATED_SSH_KEY
from .test_the_watchs_credential_rides_every_apply_and_reaches_no_user import (
    server_clients,
    the_probe,
)
from .test_what_a_user_gets_from_a_delivery_host_that_is_behind import the_token

NODE_ADDRESS = "192.0.2.71"
HX = {"HX-Request": "true"}


async def _node(client, reality_params, *, name: str, address: str = NODE_ADDRESS) -> str:
    created = await client.post(
        "/api/nodes",
        json={
            "name": name, "address": address, "location_label": "Testland",
            "ssh_host": NODE_ADDRESS, "ssh_private_key": GENERATED_SSH_KEY,
        },
    )
    assert created.status_code == 201
    node_id = created.json()["id"]
    enabled = await client.post(
        f"/api/nodes/{node_id}/transports",
        json={"transport_name": "vless-reality", "params": reality_params},
    )
    assert enabled.status_code == 201
    return node_id


async def _user(client, nickname: str) -> str:
    created = await client.post("/api/users", json={"nickname": nickname})
    assert created.status_code == 201
    return created.json()["id"]


async def _entries(session, user_id: str) -> int:
    session.expire_all()
    return len(await subscriptions.entries_for(session, await users.get_user(session, user_id)))


@pytest.mark.parametrize("_rules", [None], ids=["RR-1"])
async def test_pn_1_pn_3_a_private_node_is_in_its_users_link_and_nobody_elses(
    client, session, reality_params, accepting_nodes, _rules
) -> None:
    """PN-1, PN-3: The panel selection governs existing and newly issued access."""
    anna = await _user(client, "anna")
    boris = await _user(client, "boris")
    node_id = await _node(client, reality_params, name="private")

    dialog = await client.get(f"/panel/nodes/{node_id}/owner")
    assert dialog.status_code == 200
    assert "everyone" in dialog.text and "only anna" in dialog.text
    given = await client.post(f"/panel/nodes/{node_id}/owner", data={"owner": anna}, headers=HX)
    assert given.status_code == 200
    applied = await client.post(f"/panel/nodes/{node_id}/apply", headers=HX)
    assert applied.status_code == 200

    assert await _entries(session, anna) == 1
    assert await _entries(session, boris) == 0
    # RR-1: a browser cannot discover a private listener through either variant.
    for person, count in ((anna, 1), (boris, 0)):
        link = (await client.get(f"/api/users/{person}/subscription")).json()["url"]
        for variant in ("v2box-plain", "v2box-rules"):
            answer = await client.get(link, params={"format": variant})
            assert answer.status_code == 200 and len(answer.json()) == count

    # A user added after it is serving is not handed it either.
    carl = await _user(client, "carl")
    assert await _entries(session, carl) == 0

    await links.set_limit(session, boris, 2)
    extra, _ = await links.create_link(session, boris, label="second")
    other = await users.get_user(session, boris)
    assert not await subscriptions.entries_for(session, other, subscription_id=extra.id)

    screen = await client.get("/panel/nodes")
    assert "only anna receives this node" in screen.text


def test_pn_1_enable_notes_name_the_recipient_for_each_delivery_format() -> None:
    """PN-1: Link and config-file notes describe the selected audience for that node."""
    names = ["vless-reality", "amneziawg"]
    public = console.enabling_notes(names)
    private = console.enabling_notes(names, private=True)
    for name in names:
        assert "Public" in public[name] and "user access and link selection" in public[name]
        assert "owner or additional users" in private[name] and "include this node" in private[name]
    assert "Subscription link on refresh" in public[names[0]]
    assert "config-file link" in public[names[1]]
    assert "Subscription link on refresh" in private[names[0]]
    assert "config-file link" in private[names[1]]


async def test_pn_1_pn_3_panel_reports_only_eligible_transports(
    client, reality_params, accepting_nodes
) -> None:
    """PN-1, PN-3: The add dialog, grant result and coverage agree about private nodes."""
    anna = await _user(client, "anna")
    private = await _node(client, reality_params, name="private")
    assigned = await client.post(f"/panel/nodes/{private}/owner", data={"owner": anna}, headers=HX)
    assert assigned.status_code == 200
    assert (await client.post(f"/api/nodes/{private}/apply")).status_code == 200

    enable = await client.get(f"/panel/nodes/{private}/transports")
    assert "owner or additional users" in html.unescape(enable.text)
    assert "Once serving · Subscription link on refresh" in enable.text
    assert "Once serving · Share the separate config-file link" in enable.text
    assert "every active user" not in enable.text
    form = await client.get("/panel/users/new")
    assert "the serving nodes set to everyone" in form.text
    created = await client.post("/api/users", json={"nickname": "boris"})
    assert created.status_code == 201
    assert created.json()["nodes_updated"] == []
    assert "no node is serving these users" in created.json()["summary"]
    added = await client.post("/panel/users", data={"nicknames": "carl"}, headers=HX)
    assert "No node in service holds a credential for them" in added.text

    def coverage(nickname: str, table: str) -> str:
        row = table.split(f">{nickname}</td>", 1)[1].split("</tr>", 1)[0]
        return row.split('class="mono nowrap">')[-1].split("</td>", 1)[0].strip()

    table = (await client.get("/panel/users/table")).text
    assert coverage("anna", table) == "1 / 1"
    assert coverage("boris", table) == "0 / 0"

    public = await _node(client, reality_params, name="public", address="192.0.2.72")
    assert (await client.post(f"/api/nodes/{public}/apply")).status_code == 200
    table = (await client.get("/panel/users/table")).text
    assert coverage("anna", table) == "2 / 2"
    assert coverage("boris", table) == "1 / 1"


async def test_pn_3_pn_4_making_a_serving_node_private_takes_it_from_everyone_else_and_back(
    client, session, reality_params, accepting_nodes
) -> None:
    """PN-3, PN-4: Existing links lose and regain a serving route on ownership changes."""
    anna = await _user(client, "anna")
    boris = await _user(client, "boris")
    node_id = await _node(client, reality_params, name="shared")
    await client.post(f"/panel/nodes/{node_id}/apply", headers=HX)
    assert await _entries(session, boris) == 1

    await client.post(f"/panel/nodes/{node_id}/owner", data={"owner": anna}, headers=HX)
    assert await _entries(session, anna) == 1
    assert await _entries(session, boris) == 0

    probe_subject = (await the_probe(session)).subject
    assert (await client.post(f"/api/nodes/{node_id}/apply")).status_code == 200
    clients = await server_clients(session, node_id)
    assert probe_subject in clients
    assert len(clients) == 2

    await client.post(f"/panel/nodes/{node_id}/owner", data={"owner": "everyone"}, headers=HX)
    assert await _entries(session, boris) == 1

    await links.set_limit(session, anna, 2)
    extra, _ = await links.create_link(session, anna, label="second")
    extra_id = extra.id
    endpoint = f"/panel/nodes/{node_id}/owner"
    assert (await client.post(endpoint, data={"owner": anna})).status_code == 200
    session.expire_all()
    owner = await users.get_user(session, anna)
    assert len(await subscriptions.entries_for(session, owner, subscription_id=extra_id)) == 1
    assert (await client.post(endpoint, data={"owner": boris})).status_code == 200
    assert await _entries(session, anna) == 0
    owner = await users.get_user(session, anna)
    assert not await subscriptions.entries_for(session, owner, subscription_id=extra_id)
    assert await _entries(session, boris) == 1


async def test_pn_2_a_private_node_is_never_a_hops_far_end(
    client, session, reality_params, accepting_nodes
) -> None:
    """PN-2: A shared hop cannot use a private far end."""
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


async def test_pn_2_missing_owner_is_refused_in_the_dialog(
    client, session, reality_params, accepting_nodes
):
    """PN-2: An unknown recipient leaves the public node unchanged."""
    node_id = await _node(client, reality_params, name="shared")
    response = await client.post(f"/panel/nodes/{node_id}/owner", data={"owner": "missing"})
    assert response.status_code == 422
    assert "revoked or does not exist" in response.text
    assert (await nodes.get_node(session, node_id)).owner_user_id is None

    owner_id = await _user(client, "recipient")
    endpoint = f"/panel/nodes/{node_id}/owner"
    assert (await client.post(endpoint, data={"owner": owner_id})).status_code == 200
    count = select(func.count()).select_from(AuditEntry)
    before = await session.scalar(count)
    assert (await client.post(endpoint, data={"owner": owner_id})).status_code == 200
    assert await session.scalar(count) == before

    table = (await client.get("/panel/nodes")).text
    assert "assigned to recipient — out of service, so nobody receives this node" in table
    assert (await client.post(f"/api/nodes/{node_id}/apply")).status_code == 200
    await users.revoke(session, user_id=owner_id)
    response = await client.post(endpoint, data={"owner": owner_id})
    assert response.status_code == 422
    dialog = (await client.get(endpoint)).text
    table = (await client.get("/panel/nodes")).text
    assert "assigned to recipient (revoked) — nobody receives this node" in table
    assert "only recipient receives this node" not in table
    assert "The assigned user is revoked, so nobody receives this node" in dialog
    assert "selected disabled>only recipient (revoked)" in dialog
    assert 'type="submit" disabled' in dialog
    for data in ({}, {"owner": ""}, {"owner": ["everyone", "missing"]}):
        assert (await client.post(endpoint, data=data)).status_code == 422
        session.expire_all()
        assert (await nodes.get_node(session, node_id)).owner_user_id == owner_id
    assert (await client.post(endpoint, data={"owner": "everyone"})).status_code == 200
    session.expire_all()
    assert (await nodes.get_node(session, node_id)).owner_user_id is None


@pytest.mark.parametrize("publish", [False, True], ids=["private", "public"])
async def test_pn_3_link_issuance_and_ownership_finish_in_user_first_order(
    client, session, app, reality_params, accepting_nodes, publish
):
    """PN-3: Publication and private assignment both wait before locking the serving node."""
    user_id = await _user(client, "recipient")
    other_id = await _user(client, "other")
    node_id = await _node(client, reality_params, name="serving")
    assert (await client.post(f"/api/nodes/{node_id}/apply")).status_code == 200
    if publish:
        await nodes.set_owner(session, node_id=node_id, owner_user_id=other_id)
    await links.set_limit(session, user_id, 2)
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())
    async with AsyncSession(app.state.database.engine, expire_on_commit=False) as assigning:
        pid = await assigning.scalar(text("select pg_backend_pid()"))
        change = asyncio.create_task(nodes.set_owner(
            assigning, node_id=node_id, owner_user_id=None if publish else user_id
        ))
        try:
            async with asyncio.timeout(10):
                while not await session.scalar(
                    text("select pg_backend_pid() = ANY(pg_blocking_pids(:pid))"), {"pid": pid}
                ):
                    await asyncio.sleep(0.01)
                await session.execute(select(Node.id).where(Node.id == node_id)
                                      .with_for_update(read=True, nowait=True))
                link, _ = await links.create_link(session, user_id, label="concurrent")
                await change
        finally:
            change.cancel()
            await asyncio.gather(change, return_exceptions=True)
    assert await session.scalar(select(Credential.id).where(
        Credential.subscription_id == link.id, Credential.user_id == user_id,
    ))
    user = await users.get_user(session, user_id)
    assert len(await subscriptions.entries_for(session, user, subscription_id=link.id)) == 1
    assert await _entries(session, other_id) == int(publish)


@pytest.mark.parametrize("publish", [False, True], ids=["private", "public"])
async def test_pn_3_link_issued_during_ownership_change_observes_committed_owner(
    client, session, app, reality_params, accepting_nodes, monkeypatch, publish
):
    """PN-3: A later grant waits for ownership reconciliation and uses the committed choice."""
    owner_id = await _user(client, "recipient")
    other_id = await _user(client, "other")
    node_id = await _node(client, reality_params, name="serving")
    assert (await client.post(f"/api/nodes/{node_id}/apply")).status_code == 200
    if publish:
        await nodes.set_owner(session, node_id=node_id, owner_user_id=owner_id)
    await links.set_limit(session, other_id, 2)

    locked = asyncio.Event()
    release = asyncio.Event()
    read_node = nodes._node_to_write

    async def pause_assignment(handle, *args):
        node = await read_node(handle, *args)
        if handle is session:
            locked.set()
            await release.wait()
        return node

    monkeypatch.setattr(nodes, "_node_to_write", pause_assignment)
    engine = app.state.database.engine
    async with (
        AsyncSession(engine, expire_on_commit=False, autoflush=False) as issuing,
        engine.connect() as observer,
    ):
        pid = await issuing.scalar(text("select pg_backend_pid()"))
        change = asyncio.create_task(nodes.set_owner(
            session, node_id=node_id, owner_user_id=None if publish else owner_id
        ))
        pending = [change]
        try:
            async with asyncio.timeout(10):
                await locked.wait()
                issue = asyncio.create_task(
                    links.create_link(issuing, other_id, label="concurrent")
                )
                pending.append(issue)
                while not await observer.scalar(
                    text("select cardinality(pg_blocking_pids(:pid))"), {"pid": pid}
                ):
                    await asyncio.sleep(0.01)
                release.set()
                await change
                link, _ = await issue
        finally:
            release.set()
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
    other = await users.get_user(session, other_id)
    entries = await subscriptions.entries_for(session, other, subscription_id=link.id)
    assert len(entries) == int(publish)


@pytest.mark.parametrize("publish", [False, True], ids=["private", "public"])
async def test_pn_3_transition_to_serving_and_ownership_commit(
    client, session, app, reality_params, monkeypatch, publish
):
    """PN-3: Ownership reconciles grants after a concurrent node transition commits."""
    owner_id = await _user(client, "recipient")
    other_id = await _user(client, "other")
    node_id = await _node(client, reality_params, name="draft")
    if publish:
        await nodes.set_owner(session, node_id=node_id, owner_user_id=owner_id)

    flushed = asyncio.Event()
    resume = asyncio.Event()
    grant = users.grant_everywhere

    async def pause_before_grant(handle, user):
        flushed.set()
        await resume.wait()
        return await grant(handle, user)

    monkeypatch.setattr(users, "grant_everywhere", pause_before_grant)
    engine = app.state.database.engine
    async with (
        AsyncSession(engine, expire_on_commit=False, autoflush=False) as assigning,
        engine.connect() as observer,
    ):
        pid = await assigning.scalar(text("select pg_backend_pid()"))
        transition = asyncio.create_task(
            nodes.set_node_state(session, node_id=node_id, state=NodeState.ACTIVE)
        )
        tasks = [transition]
        try:
            async with asyncio.timeout(10):
                await flushed.wait()
                assignment = asyncio.create_task(nodes.set_owner(
                    assigning, node_id=node_id, owner_user_id=None if publish else owner_id
                ))
                tasks.append(assignment)
                while not await observer.scalar(
                    text("select cardinality(pg_blocking_pids(:pid))"), {"pid": pid}
                ):
                    await asyncio.sleep(0.01)
                resume.set()
                await asyncio.gather(*tasks)
        finally:
            resume.set()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    session.expire_all()
    node = await nodes.get_node(session, node_id)
    assert node.state == NodeState.ACTIVE
    assert node.owner_user_id == (None if publish else owner_id)
    assert await _entries(session, owner_id) == 1
    assert await _entries(session, other_id) == int(publish)


class LocalDelivery:
    """Execute delivery-file commands inside a disposable host directory."""

    def __init__(self, root):
        self.root = root
        self.mount = None
        self.learned_host_key = (
            asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().strip()
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def write_file(self, path, content, *, mode):
        local = self.root / Path(path).relative_to(host_delivery.NODE_ROOT)
        if isinstance(content, bytes):
            local.write_bytes(content)
        else:
            local.write_text(content)
        local.chmod(mode)

    async def run(self, command):
        return subprocess.run(
            ["sh", "-ec", command.replace(host_delivery.NODE_ROOT, str(self.root))],
            check=True, capture_output=True, text=True,
        )

    def unmount(self):
        if self.mount is not None:
            os.close(self.mount)
            self.mount = None

    def rebind(self):
        self.unmount()
        self.mount = os.open(self.root / "delivery", os.O_RDONLY | os.O_DIRECTORY)

    def mounted_shapes(self, url):
        name = url.removeprefix("/sub/")
        files = set(os.listdir(self.mount))
        return {shape for shape, suffix in host_delivery.ARTIFACT_EXTENSION.items()
                if name + suffix in files}

    def fetch(self, request):
        name = request.url.path.removeprefix("/sub/")
        shape = request.url.params.get("format", SubscriptionFormat.V1_URI_LIST)
        suffix = host_delivery.ARTIFACT_EXTENSION[shape]
        if self.mount is None:
            return httpx.Response(404)
        try:
            fd = os.open(name + suffix, os.O_RDONLY, dir_fd=self.mount)
        except FileNotFoundError:
            return httpx.Response(404)
        with os.fdopen(fd, "rb") as artifact:
            return httpx.Response(200, content=artifact.read())


@pytest.fixture
def local_delivery_host(tmp_path_factory):
    host = LocalDelivery(tmp_path_factory.mktemp("pn3-host"))
    yield host
    host.unmount()


async def test_pn_3_listener_rebind_sees_the_swapped_directory_on_repeat_publication(
    local_delivery_host, monkeypatch
):
    """PN-3: The same URL resolves through the mounted directory after each snapshot swap."""
    host = local_delivery_host
    folder = host.root / "delivery"
    folder.mkdir()
    host.rebind()
    name = "disposable-fixture"
    request = httpx.Request("GET", "https://entry.example.test/sub/" + name)
    artifact = host_delivery.Artifact(name, SubscriptionFormat.V1_URI_LIST, b"fixture")
    settings = SimpleNamespace(node_settle_interval=0.001, node_settle_timeout=0.1)

    async def restart(connection, services):
        assert list(services) == [DELIVERY_SERVICE]
        assert connection.fetch(request).status_code == 404
        connection.rebind()

    async def running(connection):
        return apply.node_stack.RunningContainers(
            loaded={DELIVERY_SERVICE: "fixture"}, restarting=(), started={DELIVERY_SERVICE: "life"}
        )

    async def bound(connection):
        return {DELIVERY_LAYER4: frozenset({DELIVERY_PORT})}

    monkeypatch.setattr(apply.node_stack, "restart_services", restart)
    monkeypatch.setattr(apply.node_stack, "running_containers", running)
    monkeypatch.setattr(listening, "bound_ports", bound)
    for _ in range(2):
        settled = await apply._publish_and_rebind_delivery(host, [artifact], settings)
        assert DELIVERY_SERVICE in settled.serving
        assert host.fetch(request).content == artifact.content


async def test_pn_3_withdrawal_prunes_only_disallowed_snapshot_files(local_delivery_host):
    """PN-3: Removal preserves permitted bytes and cannot create a newly permitted artifact."""
    host = local_delivery_host
    assert not await delivery.has_published_directory(host)
    keep = hashlib.sha256(b"allowed.txt").hexdigest()
    for dirname in ("delivery", "delivery.incoming", "delivery.replaced"):
        folder = host.root / dirname
        folder.mkdir()
        (folder / "allowed.txt").write_bytes(b"fixture")
        (folder / "withdrawn.zip").touch()
    assert await delivery.has_published_directory(host)
    await delivery.prune_published(host, [keep])
    for folder in host.root.iterdir():
        assert [p.name for p in folder.iterdir()] == ["allowed.txt"]
        assert (folder / "allowed.txt").read_bytes() == b"fixture"


@pytest.mark.parametrize(
    "failure", [None, "offline", "partial", "unbound", "prune"],
    ids=["reachable", "unreachable", "partial-write", "listener-unbound", "partial-prune"],
)
async def test_pn_3_old_delivery_link_after_ownership_save(
    client, session, reality_params, accepting_nodes, monkeypatch, local_delivery_host, failure
):
    """PN-3: Save withdraws old delivery URLs before apply or reports the unconfirmed host."""
    owner = await _user(client, "recipient")
    other = await _user(client, "other")
    host = local_delivery_host
    folder = host.root / "delivery"
    folder.mkdir()

    async def publish(connection, *, artifacts):
        await place_delivery_files(host, artifacts=artifacts)

    restart = apply.node_stack.restart_services

    async def restart_and_bind(connection, services):
        await restart(connection, services)
        if DELIVERY_SERVICE in services:
            host.rebind()

    monkeypatch.setattr(apply.node_stack, "restart_services", restart_and_bind)
    monkeypatch.setattr(host_delivery, "place_delivery", publish)
    node_id = await _node(client, reality_params, name="entry", address="entry.example.test")
    with monkeypatch.context() as first_apply:
        if failure is None:
            async def sockets_unavailable(connection):
                return None

            first_apply.setattr(listening, "bound_ports", sockets_unavailable)
        applied = await client.post(f"/api/nodes/{node_id}/apply")
        assert applied.status_code == 200
        if failure is None:
            assert DELIVERY_SERVICE in applied.json()["serving_unmeasured"]
    other_token = await the_token(session, other)
    owner_token = await the_token(session, owner)
    old_url = "/sub/" + delivery.artifact_name(node_id, other_token)
    kept_url = "/sub/" + delivery.artifact_name(node_id, owner_token)

    def same_bytes(first, second):
        # Keep pytest's assertion diagnostics free of rendered credentials.
        return hashlib.sha256(first.content).digest() == hashlib.sha256(second.content).digest()

    def connect(target):
        if failure == "offline":
            raise NodeUnreachable("fixture offline")
        assert target.host_key in (None, host.learned_host_key)
        return host

    host.placed = {DELIVERY_SERVICE: "fixture"}
    monkeypatch.setattr(apply, "NodeConnection", connect)
    async with httpx.AsyncClient(
        base_url="https://entry.example.test", transport=httpx.MockTransport(host.fetch)
    ) as reader:
        archive = {"format": "client-config-file"}
        all_shapes = set(host_delivery.ARTIFACT_EXTENSION)
        assert host.mounted_shapes(old_url) == host.mounted_shapes(kept_url) == all_shapes
        assert (await reader.get(old_url)).status_code == 200
        assert (await reader.get(old_url, params=archive)).status_code == 200
        endpoint = f"/panel/nodes/{node_id}/owner"
        if failure == "prune":
            run = host.run

            async def fail_after_unlink(command):
                unlink = 'rm -f -- "$file"'
                if unlink in command:
                    session.expire_all()
                    committed = await nodes.get_node(session, node_id)
                    assert committed.owner_user_id is None and committed.owner_delivery_pending
                    command = command.replace(unlink, unlink + "; exit 1")
                return await run(command)

            monkeypatch.setattr(host, "run", fail_after_unlink)
        response = await client.post(endpoint, data={"owner": owner})
        if failure == "prune":
            assert response.status_code == 422
            # The first file unlinked can be any shape in directory order.
            assert len(host.mounted_shapes(old_url)) == len(all_shapes) - 1
            assert host.mounted_shapes(kept_url) == all_shapes
            session.expire_all()
            committed = await nodes.get_node(session, node_id)
            assert committed.owner_user_id is None and committed.owner_delivery_pending
            assert await _entries(session, other) == 1
            table = await client.get("/panel/nodes/table")
            assert table.status_code == 200 and "delivery update pending" in table.text
            assert "save everyone again" in table.text and f'hx-get="{endpoint}"' in table.text
            monkeypatch.setattr(host, "run", run)
            assert (await client.post(endpoint, data={"owner": "everyone"})).status_code == 200
            assert host.mounted_shapes(old_url) == all_shapes
            for params in ({}, archive, {"format": "v2box-plain"}, {"format": "v2box-rules"}):
                restored = await reader.get(old_url, params=params)
                expected = await client.get("/sub/" + other_token, params=params)
                assert restored.status_code == expected.status_code == 200
                assert same_bytes(restored, expected)
            session.expire_all()
            assert not (await nodes.get_node(session, node_id)).owner_delivery_pending
            table = await client.get("/panel/nodes/table")
            assert table.status_code == 200 and "delivery update pending" not in table.text
        elif failure == "offline":
            assert response.status_code == 422
            assert "Previously issued delivery links may still serve" in response.text
            assert (await reader.get(old_url)).status_code == 200
            assert await _entries(session, other) == 1
        else:
            assert response.status_code == 200
            assert (await reader.get(old_url)).status_code == 404
            assert (await reader.get(old_url, params=archive)).status_code == 404
            assert (await reader.get(kept_url)).status_code == 200
            assert not host.mounted_shapes(old_url)
            assert host.mounted_shapes(kept_url) == all_shapes
            write = host.write_file

            attempted = 0

            async def fail_second_artifact(path, content, *, mode):
                nonlocal attempted
                if isinstance(content, bytes):
                    attempted += 1
                    # An independent session can already see the new owner at first write.
                    session.expire_all()
                    assert (await nodes.get_node(session, node_id)).owner_user_id == other
                    if attempted == 2:
                        raise NodeUnreachable("fixture interrupted")
                await write(path, content, mode=mode)

            if failure == "partial":
                monkeypatch.setattr(host, "write_file", fail_second_artifact)
                response = await client.post(endpoint, data={"owner": other})
                assert response.status_code == 422
                assert "Ownership was saved" in response.text
                table = (await client.get("/panel/nodes/table")).text
                assert "delivery update pending" in table
                assert attempted == 2
                assert (await reader.get(kept_url)).status_code == 404
                monkeypatch.setattr(host, "write_file", write)

                stored = await session.scalar(text(
                    "SELECT token FROM subscriptions WHERE user_id = :user"
                ), {"user": other})
                update_token = text("UPDATE subscriptions SET token = :token WHERE user_id = :user")
                await session.execute(update_token, {"user": other, "token": "invalid-fixture"})
                await session.commit()
                try:
                    for path in ("/panel/nodes", "/panel/nodes/table"):
                        screen = await client.get(path)
                        assert screen.status_code == 200
                        assert "delivery update pending" in screen.text
                        assert f'hx-get="{endpoint}"' in screen.text
                    dialog = await client.get(endpoint)
                    assert dialog.status_code == 200
                    assert f'value="{other}" selected' in dialog.text
                    refused = await client.post(endpoint, data={"owner": other})
                    assert refused.status_code == 422
                    assert 'role="alert"' in refused.text
                    assert "save the same selection" in refused.text
                    assert "Ownership was saved" in refused.text
                    assert "stored secret could not be decrypted" in refused.text
                    assert "HASHI_SECRET_KEY" in refused.text
                    session.expire_all()
                    committed = await nodes.get_node(session, node_id)
                    assert committed.owner_user_id == other and committed.owner_delivery_pending

                finally:
                    await session.execute(update_token, {"user": other, "token": stored})
                    await session.commit()

            if failure == "unbound":
                async def unbound(connection):
                    return {DELIVERY_LAYER4: frozenset()}

                async def bound(connection):
                    return {DELIVERY_LAYER4: frozenset({DELIVERY_PORT})}

                monkeypatch.setattr(listening, "bound_ports", unbound)
                response = await client.post(endpoint, data={"owner": other})
                assert response.status_code == 422
                assert "Ownership was saved" in response.text
                session.expire_all()
                assert (await nodes.get_node(session, node_id)).owner_delivery_pending
                assert (await reader.get(kept_url)).status_code == 404
                monkeypatch.setattr(listening, "bound_ports", bound)

            assert (await client.post(endpoint, data={"owner": other})).status_code == 200
            assert (await reader.get(kept_url)).status_code == 404
            assert (await reader.get(kept_url, params=archive)).status_code == 404
            expected = await client.get("/sub/" + other_token)
            restored = await reader.get(old_url)
            assert expected.status_code == restored.status_code == 200
            assert restored.content
            assert same_bytes(restored, expected)
            assert (await reader.get(old_url, params=archive)).status_code == 200

            if failure is None:
                apply_url = f"/api/nodes/{node_id}/apply"

                async def failed_rebind(connection, services):
                    assert list(services) == [DELIVERY_SERVICE]
                    raise NodeUnreachable("fixture failed to remount delivery")

                with monkeypatch.context() as interrupted:
                    interrupted.setattr(apply.node_stack, "restart_services", failed_rebind)
                    assert (await client.post(apply_url)).status_code != 200
                assert (await reader.get(old_url)).status_code == 404
                with monkeypatch.context() as unchecked:
                    unchecked.setattr(listening, "bound_ports", sockets_unavailable)
                    refused = await client.post(apply_url)
                    assert refused.status_code != 200
                    assert "delivery listener binding could not be confirmed" in refused.text
                for _ in range(2):
                    before = len(host.restarted)
                    assert (await client.post(apply_url)).status_code == 200
                    assert host.restarted[before:] == [DELIVERY_SERVICE]
                    for params in ({}, archive):
                        restored = await reader.get(old_url, params=params)
                        expected = await client.get("/sub/" + other_token, params=params)
                        assert restored.status_code == expected.status_code == 200
                        assert same_bytes(restored, expected)
                        assert (await reader.get(kept_url, params=params)).status_code == 404

            assert (await client.post(endpoint, data={"owner": "everyone"})).status_code == 200
            expected_restarts = {None: 6, "unbound": 4}.get(failure, 3)
            assert host.restarted == [DELIVERY_SERVICE] * expected_restarts
            for url, token in ((old_url, other_token), (kept_url, owner_token)):
                expected = await client.get("/sub/" + token)
                restored = await reader.get(url)
                assert expected.status_code == restored.status_code == 200
                assert restored.content
                assert same_bytes(restored, expected)
                archived = await reader.get(url, params=archive)
                expected_archive = await client.get("/sub/" + token, params=archive)
                assert archived.status_code == expected_archive.status_code == 200
                assert same_bytes(archived, expected_archive)
            assert all((path.stat().st_mode & 0o777) == 0o600 for path in folder.iterdir())


async def test_pn_3_ip_node_restriction_needs_no_delivery_connection(
    client, reality_params, accepting_nodes, monkeypatch
):
    """PN-3: An IP-only serving node has never published per-host subscription files."""
    owner = await _user(client, "recipient")
    await _user(client, "other")
    node_id = await _node(client, reality_params, name="direct")
    assert (await client.post(f"/api/nodes/{node_id}/apply")).status_code == 200

    def unexpected(target):
        pytest.fail("ownership tried to open a delivery connection to an IP-only node")

    monkeypatch.setattr(apply, "NodeConnection", unexpected)
    response = await client.post(f"/panel/nodes/{node_id}/owner", data={"owner": owner})
    assert response.status_code == 200


@pytest.mark.parametrize("outcome", ["absent", "inspection-failed", "changed", "same"])
async def test_pn_3_first_delivery_contact_pins_every_reconnect(
    client, session, reality_params, monkeypatch, local_delivery_host, outcome
):
    """PN-3: Discovery, pruning and publication can reach only the first pinned identity."""
    host = local_delivery_host
    owner = await _user(client, "recipient")
    node_id = await _node(client, reality_params, name="entry", address="entry.example.test")
    directory = host.root / "delivery"
    if outcome in ("changed", "same"):
        directory.mkdir()
        (directory / "previous.txt").write_text("fixture")

    attempts = []
    observed_pin = host.learned_host_key
    replacement = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().strip()

    def connect(target):
        attempts.append(target.host_key)
        # The first session learns the key. Discovery on the second session sees
        # files. A replacement host appears when pruning opens the third session.
        presented = replacement if outcome == "changed" and len(attempts) >= 3 else observed_pin
        if target.host_key and target.host_key != presented:
            raise NodeUnreachable("fixture host key mismatch")
        if presented != observed_pin:
            pytest.fail("replacement host was dialled without its predecessor's pin")
        return host

    inspect = delivery.has_published_directory

    async def inspect_pinned(connection):
        session.expire_all()
        assert (await nodes.get_node(session, node_id)).ssh_host_key == observed_pin
        if outcome == "inspection-failed":
            raise NodeUnreachable("fixture inspection failed")
        return await inspect(connection)

    monkeypatch.setattr(apply, "NodeConnection", connect)
    monkeypatch.setattr(delivery, "has_published_directory", inspect_pinned)
    response = await client.post(f"/panel/nodes/{node_id}/owner", data={"owner": owner})
    refused = outcome in ("changed", "inspection-failed")
    assert response.status_code == (422 if refused else 200)
    assert len(attempts) >= (3 if outcome in ("changed", "same") else 2)
    assert attempts[0] is None
    assert all(pin == observed_pin for pin in attempts[1:])
    session.expire_all()
    node = await nodes.get_node(session, node_id)
    assert node.ssh_host_key == observed_pin
    assert node.owner_user_id == (None if refused else owner)
    if outcome == "changed":
        assert (directory / "previous.txt").read_text() == "fixture"

async def test_pn_3_stale_first_connection_cannot_replace_the_committed_pin(
    client, session, app, reality_params, local_delivery_host
):
    """PN-3: Concurrent first contacts may agree on an identity, but cannot replace it."""
    node_id = await _node(client, reality_params, name="entry", address="entry.example.test")
    stale = await nodes.get_node(session, node_id)
    target = apply.target_for(stale, apply.settings())
    assert target.host_key is None
    pin = local_delivery_host.learned_host_key
    async with AsyncSession(app.state.database.engine, expire_on_commit=False) as first:
        fresh = await nodes.get_node(first, node_id)
        await apply._record_first_host_key(first, fresh, target, pin)
        await first.commit()

    changed = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().strip()
    with pytest.raises(NodeOperationFailed, match="differs from the stored pin"):
        await apply._record_first_host_key(session, stale, target, changed)
    await session.rollback()
    assert (await nodes.get_node(session, node_id)).ssh_host_key == pin


def test_pn_3_pn_12_pending_withdrawals_store_only_link_and_node_references():
    """PN-3, PN-12: Pending configuration has no secrets, traffic history or user counters."""
    table = PendingWithdrawal.__table__
    assert set(table.c.keys()) == set(table.primary_key.columns.keys()) == {
        "subscription_id", "node_id"
    }
    assert {(key.target_fullname, key.ondelete) for key in table.foreign_keys} == {
        ("subscriptions.id", "CASCADE"), ("nodes.id", "CASCADE")
    }


@pytest.mark.parametrize("scope", ["user", "link"])
@pytest.mark.parametrize("push", ["revoke", "offline", "manual", "unmeasured"])
async def test_pn_3_pn_4_withdrawal_reaches_the_host_that_last_authorized_the_link(
    client, session, reality_params, accepting_nodes, monkeypatch, scope, push
):
    """PN-3, PN-4: Full apply retires pending withdrawals; delivery and failed pushes cannot."""
    owner = await _user(client, "recipient")
    other = await _user(client, "other")
    node_id = await _node(client, reality_params, name="serving")
    link_id = (await links.list_links(session, other))[0].id
    apply_url = f"/api/nodes/{node_id}/apply"
    pushed_clients = []
    place = apply.node_stack.place_config

    async def record(connection, **kwargs):
        config = json.loads(kwargs["config"])
        pushed_clients.append({
            hashlib.sha256(peer["id"].encode()).digest()
            for inbound in config["inbounds"] for peer in inbound["settings"].get("clients", [])
        })
        await place(connection, **kwargs)

    monkeypatch.setattr(apply.node_stack, "place_config", record)
    assert (await client.post(apply_url)).status_code == 200
    subject = await session.scalar(select(Credential.subject).where(
        Credential.subscription_id == link_id
    ))
    assert subject
    old_peer = hashlib.sha256(subject.encode()).digest()
    assert old_peer in pushed_clients[-1]
    owner_url = f"/panel/nodes/{node_id}/owner"
    pending = select(PendingWithdrawal.node_id).where(PendingWithdrawal.subscription_id == link_id)
    for recipient in (owner, other, "everyone", owner):
        assert (await client.post(owner_url, data={"owner": recipient})).status_code == 200
        assert (await session.scalars(pending)).all() == [node_id]

    assert len(pushed_clients) == 1
    pushed_clients.clear()
    if push == "manual":
        assert (await client.post(apply_url)).status_code == 200
        assert await session.scalar(pending) is None
        assert pushed_clients and all(old_peer not in peers for peers in pushed_clients)
        pushed_clients.clear()

    revoke_url = f"/api/users/{other}/revoke"
    if scope == "link":
        revoke_url = f"/api/users/{other}/links/{link_id}/revoke"
    with monkeypatch.context() as fault:
        if push == "offline":
            def unreachable(target):
                raise NodeUnreachable("fixture offline")

            fault.setattr(apply, "NodeConnection", unreachable)
        elif push == "unmeasured":
            async def no_ports(connection):
                return None

            async def no_answers(connection, *, checks, about):
                return {name: None for name in checks}

            fault.setattr(listening, "bound_ports", no_ports)
            fault.setattr(apply.serving.serving_question, "ask", no_answers)

        response = await client.post(revoke_url)
        assert response.status_code == 200
        result = response.json()

    if push in ("offline", "unmeasured"):
        assert not result["complete"] and node_id in result["nodes_failed"]
        assert await session.scalar(pending) == node_id
        response = await client.post(revoke_url)
        assert response.status_code == 200
        result = response.json()
        assert not result["withdrew"]
    else:
        assert result["complete"]

    assert result["nodes_updated"] == ([] if push == "manual" else [node_id])
    assert bool(pushed_clients) == (push != "manual")
    assert all(old_peer not in peers for peers in pushed_clients)
    assert await session.scalar(pending) is None
    assert await session.scalar(select(Credential.id).where(
        Credential.subscription_id == link_id
    )) is None
    assert (await the_probe(session)).placed_at is not None


async def test_pn_3_pending_withdrawal_is_scoped_to_the_issued_link(
    client, session, reality_params, accepting_nodes
):
    """PN-3: A never-granted sibling has its own limit slot and no pending host to revoke."""
    owner = await _user(client, "recipient")
    other = await _user(client, "other")
    await links.set_limit(session, other, 2)
    first_id = (await links.list_links(session, other))[0].id
    node_id = await _node(client, reality_params, name="serving")
    assert (await client.post(f"/api/nodes/{node_id}/apply")).status_code == 200
    owner_url = f"/panel/nodes/{node_id}/owner"
    assert (await client.post(owner_url, data={"owner": owner})).status_code == 200
    link_url = f"/api/users/{other}/links"
    second = await client.post(link_url, json={"label": "second"})
    assert second.status_code == 201
    second_id = second.json()["id"]
    assert (await client.post(link_url, json={"label": "over limit"})).status_code == 409
    revoked = await client.post(f"{link_url}/{second_id}/revoke")
    assert revoked.status_code == 200 and revoked.json()["nodes_updated"] == []
    assert (await session.scalars(select(PendingWithdrawal.subscription_id))).all() == [first_id]
    assert (await client.post(link_url, json={"label": "replacement"})).status_code == 201
    assert (await client.post(owner_url, data={"owner": "everyone"})).status_code == 200
    assert await session.scalar(select(Credential.id).where(
        Credential.subscription_id == second_id
    )) is None
