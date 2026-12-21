"""SQLAlchemy models — persistence shape only, no behaviour.

WHAT: every model and enum the control plane persists, re-exported from one place.
WHY:  callers import from ``control.app.models`` rather than from each module, and
      Alembic's autogenerate sees every table by importing one name.
HOW:  plain re-exports; each module's own header says what its tables are for.
"""

from control.app.models.audit import AuditAction, AuditEntry
from control.app.models.base import Base
from control.app.models.health import (
    AlertKind,
    HealthAlert,
    HealthStatus,
    NodeHealth,
    NodeHealthResult,
)
from control.app.models.node import (
    Node,
    NodeState,
    NodeTransport,
    TransportPurpose,
)
from control.app.models.panel import PanelPlacement
from control.app.models.probe import ProbeCredential
from control.app.models.routing import (
    OwnerList,
    RoutingListVersion,
    RoutingOwnerEntry,
    RoutingSchedule,
    RoutingSource,
    VersionStatus,
)
from control.app.models.telegram import TelegramAccount
from control.app.models.user import (
    Credential,
    PendingWithdrawal,
    Subscription,
    SubscriptionNode,
    User,
    UserNodeGrant,
)

__all__ = [
    "AlertKind",
    "AuditAction",
    "AuditEntry",
    "Base",
    "Credential",
    "HealthAlert",
    "HealthStatus",
    "Node",
    "NodeHealth",
    "NodeHealthResult",
    "NodeState",
    "NodeTransport",
    "OwnerList",
    "PanelPlacement",
    "PendingWithdrawal",
    "ProbeCredential",
    "RoutingListVersion",
    "RoutingOwnerEntry",
    "RoutingSchedule",
    "RoutingSource",
    "TransportPurpose",
    "Subscription",
    "SubscriptionNode",
    "TelegramAccount",
    "User",
    "UserNodeGrant",
    "VersionStatus",
]
