"""What a listener change means for configured links.

WHAT: Describe eligible links and the client format for operator decisions.
WHY:  A credential count includes retained material. It cannot say which links
      would qualify if a withdrawn listener were offered again.
HOW:  Aggregate the access projections, including pending nodes and withdrawn
      listeners. State the service condition separately. No link identities leave SQL.
"""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.models import Node, NodeState, NodeTransport, TransportPurpose
from control.app.services import access, relay
from edge.registry import SubscriptionFormat, discover


def delivery(formats: frozenset[SubscriptionFormat], *, enabling: bool = False) -> str:
    """Only name the shapes registered for this listener."""
    channels = []
    if SubscriptionFormat.V1_URI_LIST in formats:
        channels.append("Subscription link on refresh.")
    if SubscriptionFormat.CLIENT_CONFIG_FILE in formats:
        channels.append(
            "Share the separate config-file link." if enabling else "Download via config-file link."
        )
    return " ".join(channels) or "No supported delivery format."


def direct_scope(private: bool) -> str:
    if private:
        return "Private · Only links of the owner or additional users that include this node."
    return "Public · Both user access and link selection must include this node."


def _count(count: int, serving: bool, *, dedicated: bool = False) -> str:
    condition = "" if serving else (
        " once both nodes serve" if dedicated else " once the node serves"
    )
    return f"{count} eligible link{'s' if count != 1 else ''}{condition}."


@dataclass(frozen=True, slots=True)
class Placement:
    name: str
    audience: str


async def placements(session: AsyncSession) -> dict[str, Placement]:
    """A new listener is unbound, even on an entry with dedicated listeners."""
    scope = access.node_scope(links=True, require_serving=False).subquery()
    rows = await session.execute(
        select(Node.id, Node.name, Node.owner_user_id, Node.state,
               func.count(scope.c.subscription_id))
        .outerjoin(scope, scope.c.node_id == Node.id)
        .where(Node.state != NodeState.RETIRED).group_by(Node.id).order_by(Node.created_at, Node.id)
    )
    return {
        node_id: Placement(
            name, f"{direct_scope(owner is not None)} {_count(count, state in NodeState.serving())}"
        )
        for node_id, name, owner, state, count in rows
    }


@dataclass(frozen=True, slots=True)
class Effect:
    audience: str
    formats: frozenset[SubscriptionFormat]
    bound: bool
    enabled: bool

    @property
    def description(self) -> str:
        return f"{self.audience} {delivery(self.formats)}"

    @property
    def change(self) -> str:
        status = "" if self.enabled else "Withdrawn. No links receive updates until re-offered. "
        return status + self.description


async def listeners(
    session: AsyncSession, *, node_id: str | None = None, listener_id: str | None = None,
    withdrawn_only: bool = False,
) -> dict[str, Effect]:
    """Count potential offers, including disabled listeners but never broken bindings."""
    eligible = (await access.transport_scope(
        session, require_serving=False, include_disabled=True
    )).subquery()
    counts = (
        select(eligible.c.transport_id, func.count().label("total"))
        .group_by(eligible.c.transport_id).subquery()
    )
    exits = (
        (await relay.eligible_exits(session, require_serving=False, include_disabled=True))
        .add_columns(Node.state.label("far_state")).subquery()
    )
    row = NodeTransport
    query = (
        select(row.id, row.transport_name, row.enabled, row.dedicated, row.bound_hop_id,
               Node.name, Node.owner_user_id, Node.state,
               exits.c.name.label("far_name"), exits.c.owner_user_id.label("far_owner"),
               exits.c.far_state, counts.c.total)
        .select_from(row).join(Node, Node.id == row.node_id)
        .outerjoin(counts, counts.c.transport_id == row.id)
        .outerjoin(exits, exits.c.listener_id == row.id)
        .where(row.purpose == TransportPurpose.USERS)
    )
    if node_id is not None:
        query = query.where(row.node_id == node_id)
    if listener_id is not None:
        query = query.where(row.id == listener_id)
    if withdrawn_only:
        query = query.where(row.enabled.is_(False))

    installed = discover()
    effects = {}
    for item in await session.execute(query):
        serving = item.state in NodeState.serving()
        if item.far_name is not None:
            near = "private" if item.owner_user_id is not None else "public"
            far = "private" if item.far_owner is not None else "public"
            both_serve = serving and item.far_state in NodeState.serving()
            scope = (
                f"Dedicated · The same link must allow both {near} {item.name} and "
                f"{far} {item.far_name}. " + _count(item.total or 0, both_serve, dedicated=True)
            )
        elif item.dedicated or item.bound_hop_id is not None:
            scope = "Dedicated route incomplete or unavailable. No links qualify."
        else:
            scope = direct_scope(item.owner_user_id is not None) + " " + _count(
                item.total or 0, serving
            )
        meta = installed.get(item.transport_name)
        effects[item.id] = Effect(
            scope, meta.subscription_formats if meta else frozenset(),
            item.bound_hop_id is not None, item.enabled,
        )
    return effects
