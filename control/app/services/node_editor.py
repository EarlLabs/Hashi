"""Edit a node from its profile.

WHAT: Present the actual hop roles, eligible recipients and service transitions.
WHY: A declaration must never change a route or bypass an ownership or state check.
HOW: Rebuild choices on submission. Bind operational changes to a short-lived
     confirmation and delegate each to its existing transaction.
"""

from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.api.schemas import NodeLabels
from control.app.errors import DomainError, NotFound
from control.app.models import Node, NodeState, NodeTransport, TransportPurpose
from control.app.services import console, node_registration, nodes


class InvalidChoice(DomainError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def recipient(visibility, owner, people, current=None):
    if visibility == "public":
        return None
    if visibility != "private":
        raise InvalidChoice("visibility", "Choose Public or Private.")
    if owner and (owner == current or any(
        user.id == owner and user.revoked_at is None for user in people
    )):
        return owner
    raise InvalidChoice("owner", "Choose an active user for private access.")


async def _ssh_key_record(session: AsyncSession, node_id: str, *, lock=False):
    """Only the destination, revision and presence of a key belong in the dialog."""
    query = select(
        Node.id, Node.name, Node.address, Node.ssh_host, Node.ssh_user, Node.ssh_port,
        Node.updated_at, Node.ssh_private_key.is_not(None).label("has_key"),
    ).where(Node.id == node_id)
    if lock:
        query = query.with_for_update()
    node = (await session.execute(query)).one_or_none()
    if node is None:
        raise NotFound("no such node")
    return node


def _ssh_signer(settings):
    return URLSafeTimedSerializer(settings.secret_key, salt="panel-node-ssh-key")


def _ssh_destination(node):
    return [node.id, node.updated_at.isoformat(), node.address, node.ssh_host,
            node.ssh_user, node.ssh_port]


async def ssh_key_form(session: AsyncSession, node_id: str, settings):
    node = await _ssh_key_record(session, node_id)
    review = _ssh_signer(settings).dumps(_ssh_destination(node))
    return {"node": node, "has_key": node.has_key, "review": review, "errors": {}}


async def replace_ssh_key(session, node_id, settings, review, ssh_private_key):
    # Hold the row through the key write so a draft cannot move after validation.
    node = await _ssh_key_record(session, node_id, lock=True)
    try:
        if _ssh_signer(settings).loads(review, max_age=600) != _ssh_destination(node):
            raise BadData("changed")
    except BadData:
        raise DomainError(
            "The review expired or the node changed. Check the SSH destination and paste again."
        ) from None
    return await nodes.set_ssh_key(session, node_id=node_id, ssh_private_key=ssh_private_key)


async def form(session: AsyncSession, node_id: str, *, lock=False, confirming=False):
    if lock:
        # Acquire the population lock before the node, in ownership write order.
        if confirming:
            await nodes.lock_topology(session)
        else:
            await nodes.lock_grant_population(session)
    node = await nodes.label_record(session, node_id, lock=lock)
    ends = set(await session.execute(select(
        NodeTransport.purpose, NodeTransport.dedicated,
    ).where(NodeTransport.node_id == node_id, NodeTransport.purpose.in_(
        TransportPurpose.relays()
    ))))
    roles = [label for purpose, label in (
        (TransportPurpose.RELAY_ENTRY, "Entry"), (TransportPurpose.RELAY_LEAF, "Leaf")
    ) if any(end == purpose for end, _ in ends)]
    role = " · ".join(roles) or node.declared_role or ""
    restrictions = {}
    if ends:
        restrictions["role"] = "The connected hops determine this role."
    if (TransportPurpose.RELAY_ENTRY, True) in ends:
        restrictions["visibility"] = "An entry with a dedicated hop must remain public."
    elif (TransportPurpose.RELAY_LEAF, False) in ends:
        restrictions["visibility"] = "A shared hop needs a public exit."
    if reason := await nodes.address_restriction(session, node):
        restrictions["address"] = reason
    target = NodeState.DRAFT if node.is_serving() else NodeState.ACTIVE
    transition = next((choice for choice in await console.state_choices(session, node)
                       if choice.state == target), None)
    if not transition:
        restrictions["service"] = "A retired node cannot return to service."
    elif transition.withheld:
        restrictions["service"] = transition.withheld
    return {
        "node_id": node.id, "name": node.name, "version": node.updated_at.isoformat(),
        "people": await console.owner_choices(session), "restrictions": restrictions,
        "additional": await console.additional_recipients(session, node),
        "pending": node.owner_delivery_pending, "state": node.state,
        "values": {
            "name": node.name, "location_label": node.location_label,
            "provider": node.provider, "country": node.country, "address": node.address,
            "role": role, "owner": node.owner_user_id,
            "visibility": "private" if node.owner_user_id else "public",
            "service": "in" if node.is_serving() else "out",
        },
    }


async def submit(session, editor, values, version, ticket, settings):
    """Return a review before an operational change. A label save needs no second click."""
    current = editor["values"]
    if version != editor["version"]:
        raise DomainError("This node changed. Reopen the editor to review its current details.")
    node_id = editor["node_id"]
    labels = NodeLabels(**{key: values[key] for key in NodeLabels.model_fields})
    values.update(labels.model_dump())
    for field, reason in editor["restrictions"].items():
        if values[field] != current[field]:
            raise InvalidChoice(field, reason)
    role = values["role"]
    if role != current["role"] and role not in ("Leaf", "Entry"):
        raise InvalidChoice("role", "Choose Leaf or Entry.")
    owner = recipient(values["visibility"], values["owner"], editor["people"], current["owner"])
    values["owner"] = owner
    if values["service"] not in ("in", "out"):
        raise InvalidChoice("service", "Choose In service or Out of service.")
    address = values["address"]
    moving = address != current["address"]
    if moving and (len(address) > 255 or not node_registration.valid_host(address)):
        raise InvalidChoice("address", "Enter a hostname or IP address.")
    assigning = owner != current["owner"]
    switching = values["service"] != current["service"]
    details = moving or role != current["role"] or any(
        value != current[key] for key, value in labels.model_dump().items()
    )
    # Ownership may commit a delivery checkpoint. Combining independent writes
    # would make it possible to report a refusal after saving half the form.
    if sum((assigning, switching, details)) > 1:
        raise InvalidChoice("service" if switching else "visibility",
                            "Save access, service and node details separately.")
    effect = None
    if assigning:
        if owner:
            name = next(u.nickname for u in editor["people"] if u.id == owner)
            effect = f"Make this node private for {name}. "
            effect += ("Additional private grants remain." if current["owner"] else
                       "Other users lose public access and their saved selections for this node.")
        else:
            effect = "Make this node public within each user's and link's scope."
        effect += " Apply affected hosts to update credentials."
    elif switching:
        effect = ("Put this node in service for eligible links. This does not apply the host."
                  if values["service"] == "in" else
                  "Remove this node from refreshed links. Its host configuration stays in place.")
    elif moving:
        if not ticket:
            await nodes.check_address(session, address, excluding=node_id)
        effect = f"Change draft address from {current['address']} to {address} and clear checks."

    if ticket and not effect:
        raise DomainError("The changes no longer match the review. Reopen the editor.")
    if effect:
        signer = URLSafeTimedSerializer(settings.secret_key, salt="panel-node-edit")
        review = [node_id, version, values, effect]
        if not ticket:
            # A review is read-only. Confirmation rebuilds and locks the form
            # again, checking its version and signed contents before writing.
            await session.commit()
            return {"effect": effect, "confirmation": signer.dumps(review)}
        try:
            if signer.loads(ticket, max_age=600) != review:
                raise BadData("changed")
        except BadData:
            raise DomainError("The review expired or changed. Save again to review.") from None

    if assigning:
        await nodes.set_owner(session, node_id=node_id, owner_user_id=owner)
    elif switching:
        state = NodeState.ACTIVE if values["service"] == "in" else NodeState.DRAFT
        await nodes.set_node_state(session, node_id=node_id, state=state)
    elif details:
        node = await nodes.label_record(session, node_id, lock=True)
        await nodes.save_details(
            session, node, address=address, **labels.model_dump(),
            declared_role=node.declared_role if role == current["role"] else role,
        )
    # No-op saves also need to release the population and label locks.
    if session.in_transaction():
        await session.commit()
    return None
