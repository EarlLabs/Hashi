"""Review a new hop or a draft change before either end is applied.

WHAT: bind the submitted settings to the original and proposed hosts and their placements.
WHY: a stale dialog must never change a different route or deploy a host.
HOW: sign a digest, check it under the topology lock and use the domain
     validators before writing. No key material enters the review.
"""

import hashlib
import json

from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from control.app.errors import Conflict, DomainError
from control.app.models import AuditAction, Node, NodeState, NodeTransport, TransportPurpose
from control.app.services import apply, audit, console, nodes, placement, relay, transports
from edge.registry import profile

STALE = "The hop review expired or the configuration changed. Review the current settings again."


def _ticket(settings, action, values, versions, confirmation):
    signer = URLSafeTimedSerializer(settings.secret_key, salt="panel-hop-review")
    payload = json.dumps([action, values, versions], sort_keys=True, default=str)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    if confirmation is None:
        return signer.dumps(digest)
    try:
        if signer.loads(confirmation, max_age=600) == digest:
            return None
    except BadData:
        pass
    raise DomainError(STALE)


async def _versions(session, ids):
    """Lock in establishment order. Bind even disabled rows that still own a socket."""
    hosts = (await session.execute(
        select(Node.id, Node.name, Node.address, Node.updated_at, Node.state, Node.owner_user_id)
        .where(Node.id.in_(ids)).order_by(Node.id).with_for_update()
    )).all()
    if any(row.state == NodeState.RETIRED for row in hosts):
        raise DomainError("Choose nodes that have not been retired.")
    rows = (await session.execute(
        select(NodeTransport.id, NodeTransport.updated_at, NodeTransport.node_id,
               NodeTransport.config_name, NodeTransport.purpose, NodeTransport.transport_name,
               NodeTransport.params[transports.PORT_FIELD].astext,
               NodeTransport.bound_hop_id, NodeTransport.peer_node_transport_id,
               NodeTransport.dedicated, NodeTransport.enabled, NodeTransport.applied_at)
        .where(NodeTransport.node_id.in_(ids)).order_by(NodeTransport.id).with_for_update()
    )).all()
    return [tuple(row) for row in (*hosts, *rows)]


def _leg(entry, target, port):
    name = entry.transport_name
    protocols = "/".join(sorted(placement.binds_of(name))).upper()
    local_port = placement.port_of(entry.params)
    local = f"{protocols} {local_port}" if local_port else "outbound only"
    return (f"{entry.node.name} ({entry.node.address}, {local}) → {target.name} "
            f"({target.address}, {protocols} {port}) over {name}")


async def connect(session, settings, values, confirmation, **proposal):
    if proposal["transport_name"] not in transports.hop_transports():
        raise DomainError("Choose an installed hop transport.")
    await nodes.lock_topology(session)
    versions = await _versions(session, [proposal["entry_node_id"], proposal["leaf_node_id"]])
    if confirmation is not None:
        _ticket(settings, "connect", [values, proposal], versions, confirmation)
        entry, _ = await relay.establish_hop(session, **proposal)
        return entry.id

    entry, leaf, template = await relay.prepare_hop(session, **proposal)
    leg = _leg(entry, leaf.node, placement.port_of(leaf.params))
    if template:
        port = proposal["listener_port"] or await placement.next_listener_port(
            session, entry.node, template, settings
        )
        # Pin automatic placement too. A confirmation may never silently pick
        # a different listener or socket from the one in the review.
        values = {**values, "template_id": template.id, "listener_port": str(port)}
        proposal.update(template_id=template.id, listener_port=port)
        name = template.transport_name
        effect = (
            f"Add {leg} with a dedicated {name} listener on port {port}. "
            "After both nodes are applied, only links that allow both the public entry "
            f"and private leaf qualify. {console.delivery_notes([name])[name]}"
        )
    else:
        effect = (f"Change the direct exit to {leg} for links that include the entry’s "
                  "shared listeners after both nodes are applied.")
    ticket = _ticket(settings, "connect", [values, proposal], versions, None)
    await session.rollback()
    return {"confirmation": ticket, "effect": effect, "values": values, "action": "/panel/hops"}


def _restriction(entry, leaf):
    if not leaf or entry.purpose != TransportPurpose.RELAY_ENTRY or not relay.paired(entry, leaf):
        return "This hop is incomplete. Its remaining configuration is read-only."
    if entry.dedicated:
        return "Dedicated hops are read-only here to preserve the bound listener and access."
    if entry.transport_name not in transports.hop_transports():
        return "This transport is unavailable for hops."
    if leaf.node.owner_user_id:
        return "A shared hop needs a public exit."
    for end in (entry, leaf):
        if not end.enabled or end.node.state == NodeState.RETIRED:
            return "A disabled hop or retired host is read-only."
        if end.applied_at is not None or end.applied_digest is not None:
            return "Changes are only available before either end has been applied."
        if end.node.state == NodeState.DEGRADED:
            return "A failed apply may have written this hop. Check the degraded host first."
    return None


def _can_move_to(node, entry_id, connected):
    """Keep entry nodes and existing pairs out of the public leaf picker."""
    if (node.id == entry_id or node.owner_user_id is not None
            or node.state == NodeState.RETIRED or node.declared_role == "Entry"):
        return False
    return not any(row.purpose == TransportPurpose.RELAY_ENTRY or row.id in connected
                   for row in node.transports)


async def _connected(session, entry_id):
    return {row.peer_node_transport_id for row in await relay.hop_ends(session, entry_id)
            if row.purpose == TransportPurpose.RELAY_ENTRY}


async def editor(session, hop_id):
    hop = await console.hop_row(session, hop_id)
    entry = await nodes.get_node_transport(session, hop_id)
    leaf = (await session.get(NodeTransport, entry.peer_node_transport_id)
            if hop.state != console.HOP_INCOMPLETE and entry.peer_node_transport_id else None)
    restriction = _restriction(entry, leaf)
    leaves = []
    if not restriction:
        connected = await _connected(session, entry.node_id)
        for node in await nodes.list_nodes(session):
            if node.id == leaf.node_id or not _can_move_to(node, entry.node_id, connected):
                continue
            # A different port can fix a socket collision. The tunnel range is fixed.
            try:
                await placement.tunnel_network_is_free(
                    session, node=node, transport_name=leaf.transport_name, params=leaf.params
                )
            except Conflict:
                continue
            leaves.append((node.id, node.name))
    return {
        "hop": hop, "restriction": restriction, "leaves": leaves,
        "transports": transports.hop_transports(),
        "entry_id": hop.entry_id, "entry_port": hop.entry_port, "leaf_id": hop.leaf_id,
    }


async def change_draft(session, settings, hop_id, values, confirmation):
    """Validate both placements before changing the existing leaf row in one transaction."""
    if "port" not in values or values.keys() - {"port", "leaf_node_id"}:
        raise DomainError("Only the leaf and its port can be changed here.")
    await nodes.lock_topology(session)
    entry = await nodes.get_node_transport(session, hop_id)
    if entry.purpose != TransportPurpose.RELAY_ENTRY:
        raise DomainError("Select the entry end of a configured hop.")
    leaf = await relay.peer_of(session, entry)
    target_id = values.get("leaf_node_id", leaf.node_id)
    original = entry.node_id, leaf.node_id
    versions = await _versions(session, [*original, target_id])
    # The first read finds the lock set. Reload the joined host labels and
    # pair now so the sentence and signature describe the same revisions.
    entry = await session.get(NodeTransport, hop_id, populate_existing=True)
    leaf = await session.get(NodeTransport, leaf.id, populate_existing=True)
    if not entry or not leaf or (entry.node_id, leaf.node_id) != original:
        raise DomainError(STALE)
    if reason := _restriction(entry, leaf):
        raise DomainError(reason)
    ticket = _ticket(settings, hop_id, values, versions, confirmation)
    moving = target_id != leaf.node_id
    target = leaf.node
    if moving:
        target = await session.get(Node, target_id, populate_existing=True)
        if not target or not _can_move_to(
            target, entry.node_id, await _connected(session, entry.node_id)
        ):
            raise DomainError("Choose an available public leaf other than the entry.")

    name = leaf.transport_name
    transport = profile(name)
    try:
        near = nodes.render_params(entry)
        if not transports.tcp_hop(name):
            near = transport.validate(near)
        proposed = transport.validate({
            **nodes.render_params(leaf), transports.PORT_FIELD: values["port"],
        })
    except ValidationError:
        raise DomainError("Choose a valid port and check the stored hop settings.") from None
    port = placement.port_of(proposed)
    old = placement.port_of(leaf.params)
    if moving:
        config_name = await placement.claim(
            session, node=target, transport_name=name, params=proposed,
            settings=settings, purpose=leaf.purpose,
        )
    else:
        if port == old:
            raise DomainError("Choose a different leaf port or another leaf.")
        await placement.port_is_free(session, node=target, transport_name=name,
                                     port=port, excluding=leaf.id)
        await placement.delivery_socket_is_free(
            session, node=target, transport_name=name, port=port,
            settings=settings, purpose=leaf.purpose, excluding=leaf.id,
        )
    relay.check_renders_as_a_pair(
        entry, leaf, end_params=near, peer_params=proposed, peer_node=target,
    )
    if ticket:
        effect = (f"Change {_leg(entry, leaf.node, old)} to {_leg(entry, target, port)} "
                  "for links using the entry’s shared listeners after both nodes are applied.")
        await session.rollback()
        return {"confirmation": ticket, "effect": effect, "values": values,
                "action": f"/panel/hops/{hop_id}/edit"}

    # Block a push already writing either endpoint. An earlier render waiting
    # to push must see a new entry revision too, since its peer address changed.
    for node in dict.fromkeys((entry.node, leaf.node, target)):
        await apply.reserve_host_writer(session, node)
    entry.updated_at = func.now()
    if moving:
        leaf.node = target
        leaf.node_id = target.id
        leaf.config_name = config_name
        audit.record(session, AuditAction.HOP_RETARGETED, first_label=entry.node.name,
                     second_label=target.name)
    else:
        audit.record(session, AuditAction.PARAMS_REPLACED, first_label=target.name,
                     second_label=name)
    leaf.params = {**leaf.params, transports.PORT_FIELD: proposed[transports.PORT_FIELD]}
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if "uq_node_transport_config_name" not in str(exc.orig):
            raise
        raise Conflict(STALE) from exc
    return None
