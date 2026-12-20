"""Read user and link choices for the operator.

WHAT: Display stored selections separately from nodes currently included.
WHY: A named selection survives a temporary outage. A link can never select
     a node outside its user's current serving scope.
HOW: Project node labels and ids, then resolve eligibility through access.
     Only an explicit link handoff needs a subscription URL.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import DomainError
from control.app.models import Node, NodeState, Subscription, SubscriptionNode, User
from control.app.services import access, nodes


async def choices(session: AsyncSession):
    return (await session.execute(
        select(Node.id, Node.name, Node.provider, Node.owner_user_id)
        .where(Node.state != NodeState.RETIRED).order_by(Node.name)
    )).all()


async def check_name(session: AsyncSession, name: str) -> None:
    if not name or len(name) > 48 or len(name.splitlines()) != 1:
        raise DomainError("Enter a name of 1 to 48 characters.")
    # Serialize the case-insensitive panel check with admissions through other channels.
    await nodes.lock_topology(session)
    if any(other.casefold() == name.casefold() for other in await session.scalars(
        select(User.nickname)
    )):
        raise DomainError("Enter a unique name.")


async def profile(session: AsyncSession, user: User, link: Subscription | None = None) -> dict:
    fleet = await choices(session)
    configured = await access.effective_node_ids(session, user.id, require_serving=False)
    allowed = await access.effective_node_ids(session, user.id)
    eligible = [node for node in fleet if node.id in allowed]
    public = [node.id for node in fleet if node.id in configured and not node.owner_user_id]
    private = [node.id for node in fleet if node.id in configured and node.owner_user_id]
    scope = access.UserScope(user.all_public, () if user.all_public else public, private)
    names = [node.name for node in fleet
             if node.id in scope.public_ids or node.id in scope.private_ids]
    if scope.all_public:
        names.insert(0, "All public nodes")
    label = " + ".join(names) or "No nodes"

    picks = {}
    for link_id, node_id in await session.execute(
        select(SubscriptionNode.subscription_id, SubscriptionNode.node_id)
        .join(Subscription).where(Subscription.user_id == user.id)
    ):
        picks.setdefault(link_id, set()).add(node_id)
    labels = {
        key: ", ".join(node.name for node in fleet if node.id in ids) or "No nodes"
        for key, ids in picks.items()
    }
    included = await access.effective_node_ids(session, user.id, link.id) if link else allowed
    return {
        "user": user, "fleet": fleet, "scope": scope, "access_label": label,
        "eligible": eligible, "included": [node.name for node in fleet if node.id in included],
        "link_labels": labels, "selected": link,
        "inherit": link is None or link.inherit_scope,
        "picked": picks.get(link.id, set()) if link else set(),
    }


async def pending_warning(session: AsyncSession, failed) -> str | None:
    if not failed:
        return None
    names = await session.scalars(select(Node.name).where(Node.id.in_(failed)).order_by(Node.name))
    return (
        "Saved. Host changes are unconfirmed on " + (", ".join(names) or "one or more nodes")
        + ". Previous access may still work. Check Nodes before relying on this change."
    )
