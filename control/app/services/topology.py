"""Read the configured fleet for the operator's map.

WHAT: one selection per node, client listener and relay pair.
WHY:  a transport can appear several times on one host. Its name alone cannot
      identify a leg, and a private exit needs no identifying owner on the map.
HOW:  take one snapshot of named columns, index ends by placement id and join
      reciprocal pairs. Never load an ORM graph or render a host configuration.
"""

import datetime
from dataclasses import dataclass, field

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import NotFound
from control.app.models import Node, NodeTransport, PanelPlacement, TransportPurpose, User
from control.app.models.health import HealthStatus, NodeHealth
from control.app.services import access, console, placement, transports
from control.app.services.node_labels import display_country
from edge.registry import discover


@dataclass(frozen=True, slots=True)
class Leg:
    id: str
    is_hop: bool
    dedicated: bool
    source: str | None
    target: str | None
    transport: str
    protocol: str
    socket: str
    state: str
    port: str
    local_socket: str | None = None
    bound_hop: str | None = None

    @property
    def key(self) -> str:
        return f"hop-{self.id}" if self.is_hop else f"listener-{self.id}"

    @property
    def kind(self) -> str:
        if self.is_hop:
            return "Dedicated hop" if self.dedicated else "Shared hop"
        return "Dedicated listener" if self.dedicated else "Listener"


@dataclass(slots=True)
class Station:
    id: str
    name: str
    address: str
    state: str
    private: bool
    health: str
    checked: str | None
    provider: str | None
    country: str
    location: str
    declared_role: str | None = None
    last_probe: str | None = None
    probe_failed: bool = False
    configured: int = 0
    applied: int = 0
    users: int = 0
    primary_owner: str | None = field(default=None, repr=False)
    user_names: tuple[str, ...] = field(default=(), repr=False)
    links: int = 0
    ways: list[Leg] = field(default_factory=list)
    hops: list[Leg] = field(default_factory=list)
    incoming: list[Leg] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"node-{self.id}"

    @property
    def configuration(self) -> str:
        if not self.configured:
            return "Nothing enabled"
        return f"{self.applied} of {self.configured} enabled transports applied at least once"

    @property
    def is_entry(self) -> bool:
        return bool(self.hops) or (not self.incoming and self.declared_role == "Entry")

    @property
    def role(self) -> str:
        roles = []
        if self.private:
            roles.append("Private")
        if self.hops:
            roles.append("Entry")
        if self.incoming:
            roles.append("Leaf")
        if not self.hops and not self.incoming:
            roles.append(self.declared_role or ("Direct" if self.ways else "Unconnected"))
        return " · ".join(roles)


@dataclass(slots=True)
class Person:
    """An active user and the nodes their configuration grants. Never where they connect."""

    id: str
    name: str = field(repr=False)
    nodes: list[Station] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"user-{self.id}"


@dataclass(slots=True)
class Fleet:
    nodes: dict[str, Station]
    legs: dict[str, Leg]
    hop_count: int
    clients: bool
    selected_node: Station | None
    selected_leg: Leg | None
    stale: bool
    panel_selected: bool = False
    panel_host: Station | None = None
    panel_separate: bool = False
    # None while the operator has not asked for names. An empty list is an answer:
    # they asked, and there are no active users.
    users: list[Person] | None = None
    selected_user: Person | None = None

    @property
    def selection(self) -> str:
        if self.panel_selected:
            return "admin-service"
        if self.clients:
            return "clients"
        if item := self.selected_node or self.selected_leg or self.selected_user:
            return item.key
        return "none" if self.nodes or self.panel_separate else ""

    @property
    def map_legs(self) -> list[Leg]:
        """Draw configured hops and every enabled way in, including on leaves.

        A way in starts at the Clients icon, which named users replace.
        """
        return [leg for leg in self.legs.values()
                if leg.is_hop or (self.users is None and leg.state == "enabled")]


async def read(session: AsyncSession, inspect: str | None = None) -> Fleet:
    """Project only the labels, placements and checks shown to the operator."""
    t = NodeTransport
    rows = await session.execute(
        select(
            Node.id.label("node_id"), Node.name, Node.address, Node.state,
            Node.location_label, Node.country, Node.provider, Node.declared_role,
            NodeHealth.checked_at, Node.last_probe_at,
            Node.last_probe_finding.is_not(None).label("probe_failed"),
            Node.owner_user_id.is_not(None).label("private"), NodeHealth.status.label("health"),
            t.id, t.purpose, t.transport_name, t.config_name, t.enabled, t.dedicated,
            t.peer_node_transport_id, t.bound_hop_id, t.applied_at.is_not(None).label("applied"),
            t.params[placement.PORT_FIELD].astext.label("port"),
        )
        .select_from(Node)
        .outerjoin(t, t.node_id == Node.id)
        .outerjoin(NodeHealth, NodeHealth.node_id == Node.id)
        .order_by(Node.name, t.config_name)
    )
    fleet = _assemble(rows, inspect)
    if node := fleet.selected_node:
        # Access exists before a listener is placed. A user with no live
        # links still has an assignment, and multiple listeners count once.
        people = access.node_scope(links=False, require_serving=False).subquery()
        issued = access.node_scope(links=True, require_serving=True).subquery()
        rows = (await session.execute(
            select(User.nickname, func.count(issued.c.subscription_id))
            .join_from(people, User, User.id == people.c.user_id)
            .outerjoin(issued, (issued.c.user_id == people.c.user_id)
                       & (issued.c.node_id == people.c.node_id))
            .where(people.c.node_id == node.id)
            .group_by(User.id, User.nickname).order_by(User.nickname)
        )).all()
        node.user_names = tuple(name for name, _ in rows)
        node.users = len(rows)
        node.links = sum(count for _, count in rows)
        if node.private:
            # A draft can have a primary owner before it has any serving grants.
            owner = (await session.execute(
                select(User.nickname, User.revoked_at).join(Node, Node.owner_user_id == User.id)
                .where(Node.id == node.id)
            )).one_or_none()
            if owner:
                node.primary_owner = owner.nickname + (
                    " (revoked)" if owner.revoked_at else ""
                )
    return fleet


async def _people(session: AsyncSession, nodes: dict[str, Station]) -> list[Person]:
    """Active users with the same grants a node's own details count, drafts included."""
    granted = access.node_scope(links=False, require_serving=False).subquery()
    rows = await session.execute(
        select(User.id, User.nickname, granted.c.node_id)
        .outerjoin(granted, granted.c.user_id == User.id)
        .where(User.revoked_at.is_(None))
        .order_by(User.nickname, User.id)
    )
    people: dict[str, Person] = {}
    allowed: dict[str, set[str]] = {}
    for row in rows:
        people.setdefault(row.id, Person(row.id, row.nickname))
        allowed.setdefault(row.id, set()).add(row.node_id)
    for person in people.values():
        # The map's own order, so a user's list reads like the diagram.
        person.nodes = [node for key, node in nodes.items() if key in allowed[person.id]]
    return list(people.values())


async def overview(session: AsyncSession, inspect: str | None, *, users: bool = False) -> Fleet:
    """The map. Names are read only when ``users`` asks for them."""
    # Each selection exists in one of the two views. Switching view closes it.
    if inspect and (inspect == "clients" if users else inspect.startswith("user-")):
        inspect = "none"
    fleet = await read(session, inspect)
    if users:
        fleet.users = await _people(session, fleet.nodes)
        fleet.selected_user = next((item for item in fleet.users if item.key == inspect), None)
        fleet.stale = fleet.stale and not fleet.selected_user
    placement = await session.get(PanelPlacement, 1)
    if placement:
        fleet.panel_separate = placement.node_id is None
        fleet.panel_host = fleet.nodes.get(placement.node_id)
    return fleet


async def place_panel(session: AsyncSession, host: str) -> None:
    """Change only the diagram. Keep the referenced machine until the write commits."""
    if host == "unset":
        await session.execute(delete(PanelPlacement).where(PanelPlacement.id == 1))
    else:
        node_id = None
        if host != "separate":
            node_id = await session.scalar(
                select(Node.id).where(Node.id == host).with_for_update(read=True, key_share=True)
            )
            if node_id is None:
                raise NotFound("Choose a registered machine or a separate host.")
        statement = insert(PanelPlacement).values(id=1, node_id=node_id)
        await session.execute(statement.on_conflict_do_update(
            index_elements=[PanelPlacement.id], set_={"node_id": node_id},
        ))
    await session.commit()


async def profile(session: AsyncSession, node_id: str) -> Fleet:
    """Standalone view of the same selected record and its links."""
    fleet = await overview(session, f"node-{node_id}")
    if not fleet.selected_node:
        raise NotFound("no such node")
    return fleet


def _protocol_titles() -> dict[str, str]:
    """Shorten shared family prefixes and use declared interface abbreviations."""
    installed = discover()
    titles = {}
    for key, meta in installed.items():
        name = key.replace("_", "-")
        family, _, variant = name.partition("-")
        if variant and any(other != key and other.startswith(family + "-") for other in installed):
            name = variant
        if meta.hop_question:
            # Only use a tool name when it abbreviates this protocol's own
            # name. A general-purpose command would mislabel the connection.
            tool = meta.hop_question.transfer[0]
            if len(tool) >= 3 and name.startswith(tool[0]) and name.endswith(tool[1:]):
                name = tool
        titles[key.replace("_", "-")] = name.upper()
    return titles


def _socket(row) -> str:
    if row.port is None:
        if row.purpose == TransportPurpose.RELAY_ENTRY and transports.tcp_hop(row.transport_name):
            return "outbound only"
        return "port unknown"
    try:
        protocols = "/".join(sorted(placement.binds_of(row.transport_name))).upper()
    except KeyError:
        return f"port {row.port}"
    return f"{protocols} {row.port}"


def _assemble(rows, inspect: str | None) -> Fleet:
    nodes: dict[str, Station] = {}
    placements = {}
    for row in rows:
        if row.node_id not in nodes:
            # A manual probe can be newer than the watch. Keep the time and
            # result from the same observation, without reading its diagnostic.
            health = row.health or HealthStatus.UNKNOWN
            checked = row.checked_at
            if row.last_probe_at and (not checked or row.last_probe_at > checked):
                checked = row.last_probe_at
                health = HealthStatus.DOWN if row.probe_failed else HealthStatus.UP
            nodes[row.node_id] = Station(
                row.node_id, row.name, row.address, row.state, row.private,
                health, checked.astimezone(datetime.UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
                if checked else None, row.provider,
                display_country(row.country, row.location_label), row.location_label,
                declared_role=getattr(row, "declared_role", None),
                last_probe=row.last_probe_at.astimezone(datetime.UTC).strftime(
                    "%Y-%m-%d %H:%M:%S UTC"
                ) if row.last_probe_at else None,
                probe_failed=row.probe_failed,
            )
        if row.id:
            placements[row.id] = row
            if row.enabled:
                nodes[row.node_id].configured += 1
                nodes[row.node_id].applied += int(row.applied)

    titles = _protocol_titles()
    legs: dict[str, Leg] = {}
    for row in placements.values():
        node = nodes[row.node_id]
        key = row.transport_name.replace("_", "-")
        protocol = titles.get(key, row.transport_name.upper())
        name = console.placed_as(row.transport_name, row.config_name)
        if row.purpose == TransportPurpose.USERS:
            leg = Leg(
                id=row.id, is_hop=False, dedicated=row.dedicated,
                source=None, target=node.id, transport=name, socket=_socket(row),
                protocol=protocol, port=row.port or "?",
                state="enabled" if row.enabled else "disabled",
                bound_hop=f"hop-{row.bound_hop_id}" if row.bound_hop_id else None,
            )
            node.ways.append(leg)
        elif row.purpose in TransportPurpose.relays():
            pair = console.hop_pair(row, placements)
            if not pair:
                continue
            near, far, state = pair
            if state == console.HOP_ESTABLISHED:
                state = "both ends applied"
            elif state == console.HOP_PENDING:
                state = "pending apply"
            if near and far and near.config_name != far.config_name:
                name += f" → {console.placed_as(far.transport_name, far.config_name)}"
            local_socket = _socket(near) if near else None
            leg = Leg(
                id=row.id, is_hop=True, dedicated=row.dedicated,
                source=near.node_id if near else None, target=far.node_id if far else None,
                protocol=protocol, transport=name,
                socket=_socket(far) if far else f"local {local_socket}",
                state=state, local_socket=local_socket, port=(far or near).port or "?",
            )
            if near:
                nodes[near.node_id].hops.append(leg)
            if far:
                nodes[far.node_id].incoming.append(leg)
        else:
            continue
        legs[leg.key] = leg

    # Keep alphabetical order within each group. Connected exits occupy
    # the first row below their entries even when a spare sorts earlier.
    def order(node: Station):
        return (not node.is_entry, not any(hop.source for hop in node.incoming), not node.ways)

    nodes = {node.id: node for node in sorted(nodes.values(), key=order)}
    selected = None
    if not inspect:
        selected = next(iter(nodes.values()), None)
    elif inspect.startswith("node-"):
        selected = nodes.get(inspect.removeprefix("node-"))
    leg = legs.get(inspect)
    clients = inspect == "clients"
    panel = inspect == "admin-service"
    stale = bool(inspect and not selected and not leg and not clients and not panel
                 and inspect != "none")
    return Fleet(nodes, legs, sum(item.is_hop for item in legs.values()), clients,
                 selected, leg, stale, panel_selected=panel)
