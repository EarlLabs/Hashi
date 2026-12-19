"""Exercise the Nodes health detail on first paint and table refresh."""

import datetime
from unittest.mock import AsyncMock

import pytest

from control.app.models.health import (
    AlertKind,
    HealthAlert,
    HealthStatus,
    NodeHealth,
    NodeHealthResult,
)
from control.app.services.console import health_notes
from control.app.settings import Settings

from .test_a_node_changes_state_only_past_the_thresholds import an_entry


async def test_hw_24_27_only_current_check_labels_reach_health_detail():
    """HW-24 and HW-27 show current checks and the missing credential action."""
    now = datetime.datetime(2026, 1, 2, 3, 4, tzinfo=datetime.UTC)
    row = ("checked", HealthStatus.DOWN, now, True, True)
    session = AsyncMock()
    rows = [
        ("new", None, None, False, False, None, None, None, None),
        (*row, "port", "plain", "fail", "private fixture"),
        (*row, "hop", "inside", "fail", "private fixture"),
        (*row, "private fixture", "inside", "fail", "private fixture"),
        (*row, "tunnel", "inside", "unknown", "probe-credential-not-placed"),
    ]
    session.execute.return_value = rows
    assert await health_notes(session, sender_configured=True) == {
        "new": ["health: not yet known · last check: never"],
        "checked": [
            "health: down · last check: 02 Jan 2026 03:04 UTC",
            "alert not delivered",
            "failing: port (address)",
            "failing: hop (inside)",
            "apply this node to start the in-tunnel check",
        ],
    }
    session.execute.assert_awaited_once()


@pytest.mark.parametrize("value, expected", [("", False), ("false", False), ("true", True)])
def test_hw_23_sender_configuration_environment(
    monkeypatch, operator_password_hash, value, expected
):
    """HW-23 reads the deployment signal before any sender can connect."""
    monkeypatch.setenv("HASHI_HEALTH_ALERT_SENDER_CONFIGURED", value)
    settings = Settings(
        secret_key="fixture" * 8,
        database_url="fixture",
        operator_password_hash=operator_password_hash,
    )
    assert settings.health_alert_sender_configured is expected


@pytest.mark.parametrize(
    "configured, expected",
    [
        (True, "alert awaiting delivery"),
        (False, "alert not delivered · no send attempted yet"),
    ],
)
async def test_hw_23_unattempted_alert_reports_delivery_status(configured, expected):
    """HW-23 distinguishes a queued first attempt from an absent sender."""
    session = AsyncMock()
    session.execute.return_value = [("node", None, None, True, False, None, None, None, None)]
    notes = await health_notes(session, sender_configured=configured)
    assert notes["node"][-1] == expected


async def test_hw_23_24_27_nodes_screen_and_refresh(client, session, reality_params, settings):
    """HW-23, HW-24, HW-27 on first paint and after per-node delivery."""
    first = await an_entry(client, session, reality_params)
    second = await an_entry(client, session, reality_params, name="second")
    initial = await client.get("/panel/nodes")
    assert initial.text.count("health: not yet known · last check: never") == 2
    now = datetime.datetime.now(datetime.UTC)
    for node in (first, second):
        session.add(
            NodeHealth(node_id=node, status=HealthStatus.DOWN, checked_at=now, changed_at=now)
        )
    await session.flush()
    alert = HealthAlert(node_id=first, kind=AlertKind.DOWN)
    session.add_all([alert, HealthAlert(node_id=second, kind=AlertKind.DOWN)])
    for check, level, outcome, reason in [
        ("port", "plain", "fail", "no-answer"),
        ("hop", "inside", "fail", "no-handshake"),
        ("tunnel", "inside", "unknown", "probe-credential-not-placed"),
    ]:
        session.add(
            NodeHealthResult(
                node_id=first,
                check=check,
                level=level,
                outcome=outcome,
                reason=reason,
                transport="private-test-marker",
            )
        )
    await session.commit()
    table = (await client.get("/panel/nodes/table")).text
    assert table.count("alert not delivered · no send attempted yet") == 2
    settings.health_alert_sender_configured = True
    queued = (await client.get("/panel/nodes/table")).text
    assert queued.count("alert awaiting delivery") == 2
    later = HealthAlert(node_id=first, kind=AlertKind.UP)
    session.add(later)
    alert.attempts = 1
    await session.commit()
    mixed = (await client.get("/panel/nodes/table")).text
    assert mixed.count("alert not delivered") == mixed.count("alert awaiting delivery") == 1
    settings.health_alert_sender_configured = False
    await session.commit()
    attempted = (await client.get("/panel/nodes/table")).text
    assert attempted.count("alert not delivered") == 2
    assert attempted.count("alert not delivered · no send attempted yet") == 1
    assert "private-test-marker" not in table
    for line in (
        "failing: port (address)",
        "failing: hop (inside)",
        "apply this node to start the in-tunnel check",
    ):
        assert table.count(line) == 1
    later.delivered_at = now
    alert.delivered_at = now
    await session.commit()
    refreshed = (await client.get("/panel/nodes/table")).text
    assert refreshed.count("alert not delivered") == 1
    assert refreshed.index("second") < refreshed.index(
        "alert not delivered · no send attempted yet"
    )
