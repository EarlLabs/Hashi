"""Review a node before registering it.

WHAT: Validate the proposed host and issue a short-lived connection review.
WHY: The operator must confirm the same host and settings that were checked.
HOW: Sign the form digest and learned host pin. Keep the write-only key in
     the original browser form.
"""

import hashlib
import ipaddress
import re
from typing import Literal

from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.api.schemas import NodeCreate
from control.app.errors import DomainError
from control.app.models import Node
from control.app.services import apply, nodes
from control.app.settings import Settings
from edge.bootstrap import NodeConnection, NodeUnreachable


class Registration(NodeCreate):
    """Include the operator's choices in the signed review without changing the API."""

    declared_role: Literal["Leaf", "Entry"] | None = None
    owner_user_id: str | None = None


def valid_host(value: str) -> bool:
    """Accept an IP literal or hostname, without resolving it."""
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        labels = value.removesuffix(".").split(".")
        return not all(label.isdigit() for label in labels) and all(
            re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
            for label in labels
        )


def _review(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.secret_key, salt="panel-node-review")


def _fingerprint(payload: NodeCreate) -> str:
    return hashlib.sha256(payload.model_dump_json().encode()).hexdigest()


async def check(session: AsyncSession, payload: NodeCreate, settings: Settings) -> str:
    """A supplied key requests a login check only. Run no commands on the host."""
    await nodes.check_name(session, payload.name)
    await nodes.check_address(session, payload.address)
    pin = None
    if payload.ssh_private_key:
        draft = Node(**payload.model_dump())
        draft.ssh_host = payload.ssh_host or payload.address
        try:
            async with NodeConnection(apply.target_for(draft, settings)) as connection:
                pin = connection.learned_host_key
        except (NodeUnreachable, ValueError, OSError):
            raise DomainError("SSH check failed. Check the host, account, port and key.") from None
        if not pin or len(pin) > 1024:
            raise DomainError("SSH check failed. The host identity could not be recorded.")
    return _review(settings).dumps([_fingerprint(payload), pin])


def confirmed_pin(payload: NodeCreate, ticket: str, settings: Settings) -> str | None:
    """A changed form, an expired result or an invalid signature requires a new check."""
    try:
        fingerprint, pin = _review(settings).loads(ticket, max_age=600)
        if fingerprint == _fingerprint(payload):
            return pin
    except BadData:
        pass
    raise DomainError("The review expired or the details changed. Check the connection again.")
