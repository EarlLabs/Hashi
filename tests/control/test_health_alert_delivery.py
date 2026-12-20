"""WHAT: Exercise health alert delivery and retries.
WHY: HW-19 through HW-23 and HW-30 through HW-32 govern owner notifications.
HOW: Replace Telegram with async mocks and drive transitions through watch passes."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from control.app.services import health_alerts
from control.app.services.health_alerts import deliver, send
from control.app.services.telegram_api import TelegramCallFailed

from .test_a_node_changes_state_only_past_the_thresholds import (
    DOWN_AFTER,
    ENTRY_ADDRESS,
    UP_AFTER,
    alerts_of,
    an_entry,
    network,  # noqa: F401
    pass_n,
    thresholds,  # noqa: F401
    watch_settings,  # noqa: F401
)


@pytest.mark.parametrize("primary,secondary", [(True, False), (False, True), (False, False)])
async def test_hw_30_delivery_order(primary, secondary):
    paths = [AsyncMock(), AsyncMock()]
    for path, succeeds in zip(paths, (primary, secondary), strict=True):
        if not succeeds:
            path.send_message.side_effect = TelegramCallFailed("unavailable")
    assert await send(paths, 123, "test node recovered") == (primary or secondary)
    paths[0].send_message.assert_awaited_once_with(123, "test node recovered")
    assert paths[1].send_message.await_count == int(not primary)


async def test_stalled_alert_route_exhausts_its_whole_attempt(monkeypatch):
    """HW-30: a stalled primary yields to the secondary, which also has a deadline."""
    monkeypatch.setattr(health_alerts, "CONNECT_TIMEOUT", 0.02)
    monkeypatch.setattr(health_alerts, "CALL_TIMEOUT", 0.02)
    cancelled = []

    async def stalled(owner, message):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(owner)

    paths = [SimpleNamespace(send_message=stalled), AsyncMock()]
    async with asyncio.timeout(1):
        assert await send(paths, 123, "fixture")
        paths[1].send_message.side_effect = stalled
        assert not await send(paths, 123, "fixture")
    assert cancelled == [123, 123, 123]
    assert paths[1].send_message.await_count == 2


async def test_pending_node_cannot_block_another_nodes_dispatch(monkeypatch):
    """HW-30: another pending node can dispatch before a stalled node finishes."""
    blocked = asyncio.Event()
    dispatched = asyncio.Event()
    release = asyncio.Event()

    async def sessions():
        yield SimpleNamespace(scalars=AsyncMock(return_value=["earlier", "later"]))

    async def dispatch(database, paths, owner, node_id):
        if node_id == "earlier":
            blocked.set()
            await release.wait()
        else:
            await blocked.wait()
            dispatched.set()

    monkeypatch.setattr(health_alerts, "_deliver_node", dispatch)
    scan = asyncio.create_task(deliver(SimpleNamespace(session=sessions), [], 123))
    try:
        await asyncio.wait_for(dispatched.wait(), 1)
        assert not scan.done()
    finally:
        release.set()
        await asyncio.wait_for(scan, 1)


async def test_hw_19_20_21_23_31_32_latest_state_survives_failed_delivery(
    client,
    session,
    app,
    reality_params,
    network,  # noqa: F811
    thresholds,  # noqa: F811
):
    node_id = await an_entry(client, session, reality_params)
    network.tcp_open = False
    await pass_n(app, thresholds, DOWN_AFTER)
    path = AsyncMock()
    path.send_message.side_effect = TelegramCallFailed("unavailable")
    await deliver(app.state.database, [path], 123)
    message = path.send_message.await_args.args[1]
    assert message.startswith("entry down: ")
    assert "port (address)" in message
    assert ENTRY_ADDRESS not in message and str(reality_params["port"]) not in message
    assert (await alerts_of(session, node_id))[0].delivered_at is None

    network.tcp_open = True
    await pass_n(app, thresholds, UP_AFTER)
    path.send_message.side_effect = None
    await deliver(app.state.database, [path], 123)
    await deliver(app.state.database, [path], 123)
    assert path.send_message.await_count == 2
    assert path.send_message.await_args.args == (123, "entry recovered")
    alerts = await alerts_of(session, node_id)
    assert len(alerts) == 2 and all(alert.delivered_at for alert in alerts)


async def test_hw_19_unattempted_transitions_keep_their_order_and_trigger(
    client, session, app, reality_params, network, thresholds  # noqa: F811
):
    node_id = await an_entry(client, session, reality_params)
    network.tcp_open = False
    await pass_n(app, thresholds, DOWN_AFTER)
    network.tcp_open = True
    await pass_n(app, thresholds, UP_AFTER)
    path = AsyncMock()
    await deliver(app.state.database, [path], 123)
    assert [call.args for call in path.send_message.await_args_list] == [
        (123, "entry down: port (address)"),
        (123, "entry recovered"),
    ]
    assert all(alert.delivered_at for alert in await alerts_of(session, node_id))


async def test_hw_20_down_reports_the_trigger_after_another_check_fails(
    client, session, app, reality_params, network, thresholds  # noqa: F811
):
    await an_entry(client, session, reality_params)
    network.ssh_works = False
    await pass_n(app, thresholds, DOWN_AFTER)
    network.ssh_works = True
    network.tcp_open = False
    await pass_n(app, thresholds)
    path = AsyncMock()
    await deliver(app.state.database, [path], 123)
    path.send_message.assert_awaited_once_with(123, "entry down: ssh (address)")


async def test_hw_31_down_and_recovery_alerts_omit_node_address_and_port(
    client,
    session,
    app,
    reality_params,
    network,  # noqa: F811
    thresholds,  # noqa: F811
):
    """HW-31: Both owner messages identify the node by name only."""
    await an_entry(client, session, reality_params)
    path = AsyncMock()
    for tcp_open, passes, prefix in (
        (False, DOWN_AFTER, "entry down:"),
        (True, UP_AFTER, "entry recovered"),
    ):
        network.tcp_open = tcp_open
        await pass_n(app, thresholds, passes)
        await deliver(app.state.database, [path], 123)
        path.send_message.assert_awaited_once()
        message = path.send_message.await_args.args[1]
        assert message.startswith(prefix)
        assert ENTRY_ADDRESS not in message
        assert str(reality_params["port"]) not in message
        path.send_message.reset_mock()
