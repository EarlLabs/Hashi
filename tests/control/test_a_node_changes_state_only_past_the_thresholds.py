"""M43.2 — the watch runs on a schedule; a node's state changes past thresholds and persists.

WHAT: ``services/health_watch`` — the loop, the fold of a pass into a node's state, the
      persisted state and results, and the one alert row per announced change.
WHY:  rules HW-14 to HW-19, HW-22, HW-25, HW-28, HW-29 of ``spec/c4/health-watch.c4``.
      Each test carries its rule ID first in its docstring.
HOW:  passes are driven through ``health_watch.run_pass`` against the real database, with
      the network replaced at the seams M43.1's test file defines (its ``FakeNetwork``
      and ``network`` fixture are reused). A pass is healthy while the fake network
      answers and failing while ``tcp_open`` is false. ``pass_n`` runs several passes.
"""

import asyncio
import datetime
from types import SimpleNamespace
from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import func, inspect, select

from control.app.db import Database
from control.app.models import (
    AlertKind,
    HealthAlert,
    HealthStatus,
    NodeHealth,
    NodeHealthResult,
    NodeState,
)
from control.app.services import health_checks, health_watch, nodes
from control.app.services.health_checks import Outcome
from control.app.settings import Settings

from .test_a_nodes_health_is_checked_from_outside import (  # noqa: F401  (fixtures)
    ENTRY_ADDRESS,
    LEAF_ADDRESS,
    NOW,
    a_node,
    network,
    place_probe_credential,
    watch_settings,
    with_a_hop,
)

DOWN_AFTER = 3
UP_AFTER = 2


@pytest.fixture
def thresholds(watch_settings):  # noqa: F811
    return watch_settings.model_copy(
        update={"health_down_threshold": DOWN_AFTER, "health_up_threshold": UP_AFTER}
    )


async def pass_n(app, settings, times: int = 1) -> None:
    for i in range(times):
        await health_watch.run_pass(
            app.state.database,
            settings=settings,
            prober_=None,
            now=NOW + datetime.timedelta(minutes=i),
        )


async def health_of(session, node_id: str) -> NodeHealth | None:
    session.expire_all()
    return await session.get(NodeHealth, node_id)


async def alerts_of(session, node_id: str) -> list[HealthAlert]:
    session.expire_all()
    rows = await session.execute(
        select(HealthAlert)
        .where(HealthAlert.node_id == node_id)
        .order_by(HealthAlert.created_at, HealthAlert.id)
    )
    return list(rows.scalars())


async def an_entry(client, session, reality_params, name="entry", address=ENTRY_ADDRESS) -> str:
    return await a_node(client, session, name=name, address=address, params=reality_params)


# --- the decision, as a table ---------------------------------------------------------


def folded(status, failing_streak, passing_streak, failing):
    return health_watch.fold(
        status=status,
        failing_streak=failing_streak,
        passing_streak=passing_streak,
        failing=failing,
        down_threshold=DOWN_AFTER,
        up_threshold=UP_AFTER,
    )


def test_a_pass_that_could_only_not_ask_moves_neither_run() -> None:
    """HW-15: could not ask is neither a failure nor a success; it leaves both runs as they were."""
    result = folded(HealthStatus.UP, 2, 0, None)

    assert (result.status, result.failing_streak, result.passing_streak, result.alert) == (
        HealthStatus.UP,
        2,
        0,
        None,
    )


def test_a_success_ends_a_run_of_failures() -> None:
    """HW-15: one lost probe and then a success starts the count again."""
    after_fail = folded(HealthStatus.UP, 1, 0, True)
    after_success = folded(after_fail.status, after_fail.failing_streak, 0, False)

    assert after_success.failing_streak == 0
    assert after_success.status is HealthStatus.UP and after_success.alert is None


def test_the_thresholds_decide_which_pass_changes_the_state() -> None:
    """HW-16: down on the configured failure, up on the configured success, not before."""
    assert folded(HealthStatus.UP, DOWN_AFTER - 2, 0, True).alert is None
    assert folded(HealthStatus.UP, DOWN_AFTER - 1, 0, True).alert is AlertKind.DOWN
    assert folded(HealthStatus.DOWN, 0, UP_AFTER - 2, False).alert is None
    assert folded(HealthStatus.DOWN, 0, UP_AFTER - 1, False).alert is AlertKind.UP


def test_a_node_not_yet_known_goes_up_silently_and_down_loudly() -> None:
    """HW-18: from not yet known, up announces nothing and down announces."""
    up = folded(HealthStatus.UNKNOWN, 0, UP_AFTER - 1, False)
    down = folded(HealthStatus.UNKNOWN, DOWN_AFTER - 1, 0, True)

    assert (up.status, up.alert) == (HealthStatus.UP, None)
    assert (down.status, down.alert) == (HealthStatus.DOWN, AlertKind.DOWN)


def test_a_down_node_that_keeps_failing_announces_nothing_more() -> None:
    """HW-19: a node already down changes no state on a further failing pass."""
    result = folded(HealthStatus.DOWN, 50, 0, True)

    assert (result.status, result.alert) == (HealthStatus.DOWN, None)


# --- through the database -------------------------------------------------------------


async def test_one_lost_probe_changes_nothing_and_sends_nothing(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-15: a node that is up loses one probe, then answers; no state change, no alert."""
    node_id = await an_entry(client, session, reality_params)
    await pass_n(app, thresholds, UP_AFTER)
    assert (await health_of(session, node_id)).status is HealthStatus.UP

    network.tcp_open = False
    await pass_n(app, thresholds)
    network.tcp_open = True
    await pass_n(app, thresholds)

    health = await health_of(session, node_id)
    assert health.status is HealthStatus.UP
    assert health.failing_streak == 0
    assert await alerts_of(session, node_id) == []


async def test_a_node_goes_down_after_the_configured_failures_with_one_alert(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-16: failures reaching the down threshold turn the node down and record one alert."""
    node_id = await an_entry(client, session, reality_params)
    await pass_n(app, thresholds, UP_AFTER)

    network.tcp_open = False
    await pass_n(app, thresholds, DOWN_AFTER - 1)
    assert (await health_of(session, node_id)).status is HealthStatus.UP
    assert await alerts_of(session, node_id) == []

    await pass_n(app, thresholds)
    assert (await health_of(session, node_id)).status is HealthStatus.DOWN
    assert [a.kind for a in await alerts_of(session, node_id)] == [AlertKind.DOWN]

    # And the passes after it add nothing: each change of state is exactly one alert.
    await pass_n(app, thresholds, 5)
    assert [a.kind for a in await alerts_of(session, node_id)] == [AlertKind.DOWN]


async def test_a_down_node_comes_back_after_the_configured_successes(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-16: successes reaching the up threshold turn a down node up, with one alert."""
    node_id = await an_entry(client, session, reality_params)
    network.tcp_open = False
    await pass_n(app, thresholds, DOWN_AFTER)
    network.tcp_open = True

    await pass_n(app, thresholds, UP_AFTER - 1)
    assert (await health_of(session, node_id)).status is HealthStatus.DOWN

    await pass_n(app, thresholds)
    assert (await health_of(session, node_id)).status is HealthStatus.UP
    await pass_n(app, thresholds, 3)
    assert [a.kind for a in await alerts_of(session, node_id)] == [
        AlertKind.DOWN,
        AlertKind.UP,
    ]


@pytest.mark.parametrize("field", ["health_down_threshold", "health_up_threshold"])
def test_one_result_is_an_invalid_threshold(field):
    """HW-15: a single observation cannot establish an outage or recovery."""
    with pytest.raises(ValidationError) as error:
        Settings(**{field: 1})
    assert any(
        e["loc"] == (field,) and e["type"] == "greater_than_equal" for e in error.value.errors()
    )


async def test_a_later_nodes_handshake_expires_during_the_first_check(
    client,
    session,
    app,
    reality_params,
    network,  # noqa: F811
    thresholds,
    monkeypatch,  # noqa: F811
):
    """HW-6: handshake age and persisted timestamps use that node's check time."""
    await an_entry(client, session, reality_params, "first", "192.0.2.123")
    second = await an_entry(client, session, reality_params, "second")
    await with_a_hop(client, second)
    later = NOW + datetime.timedelta(minutes=6)
    instant = NOW
    checks = health_checks.run_node_checks

    async def delayed(*args, **kwargs):
        nonlocal instant
        report = await checks(*args, **kwargs)
        instant = later
        return report

    clock = SimpleNamespace(UTC=datetime.UTC, datetime=SimpleNamespace(now=lambda tz: instant))
    monkeypatch.setattr(health_watch, "datetime", clock)
    monkeypatch.setattr(health_checks, "run_node_checks", delayed)
    await health_watch.run_pass(app.state.database, settings=thresholds, prober_=None)

    state = await health_of(session, second)
    assert state.checked_at == state.changed_at == later
    assert state.failing_streak == 1
    assert (
        await session.scalar(
            select(NodeHealthResult.reason).where(
                NodeHealthResult.node_id == second, NodeHealthResult.check == "hop"
            )
        )
        == health_checks.Reason.HOP_HANDSHAKE_STALE.value
    )


async def test_the_schedule_and_thresholds_are_the_configured_ones(
    client,
    session,
    app,
    reality_params,
    network,  # noqa: F811
    thresholds,  # noqa: F811
) -> None:
    """HW-14: a different configured threshold moves the pass on which the node goes down."""
    node_id = await an_entry(client, session, reality_params)
    network.tcp_open = False
    quick = thresholds.model_copy(update={"health_down_threshold": 2, "health_up_threshold": 3})

    await pass_n(app, quick)

    assert (await health_of(session, node_id)).status is HealthStatus.UNKNOWN
    await pass_n(app, quick)
    assert (await health_of(session, node_id)).status is HealthStatus.DOWN
    network.tcp_open = True
    await pass_n(app, quick, 2)
    assert (await health_of(session, node_id)).status is HealthStatus.DOWN
    await pass_n(app, quick)
    assert (await health_of(session, node_id)).status is HealthStatus.UP


async def test_the_watch_runs_every_configured_interval(app, thresholds, monkeypatch) -> None:  # noqa: F811
    """HW-14: the loop sleeps the configured interval between passes; 0 turns it off."""
    passes = 0

    async def counting_pass(database, *, settings, prober_, now=None):
        nonlocal passes
        passes += 1
        return 0

    monkeypatch.setattr(health_watch, "run_pass", counting_pass)
    fast = thresholds.model_copy(update={"health_watch_interval": 0.01})

    task = health_watch.start_watch(app.state.database, settings=fast)
    assert task is not None
    await asyncio.sleep(0.2)
    await health_watch.stop_watch(task)

    assert passes >= 3
    off = thresholds.model_copy(update={"health_watch_interval": 0})
    assert health_watch.start_watch(app.state.database, settings=off) is None


async def test_the_lifespan_holds_the_watch_and_stops_it(app, thresholds) -> None:  # noqa: F811
    """HW-14: the control plane starts the loop at boot and cancels it at shutdown."""
    from control.app.main import create_app

    watched = create_app(thresholds.model_copy(update={"health_watch_interval": 3600}))
    async with watched.router.lifespan_context(watched):
        task = watched.state.health_watch
        assert task is not None and not task.done()
    assert task.done()


async def test_a_new_node_that_is_up_starts_silently(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-18: a node never checked is not yet known, and becoming up from there is silent."""
    node_id = await an_entry(client, session, reality_params)
    assert await health_of(session, node_id) is None

    await pass_n(app, thresholds, UP_AFTER - 1)
    assert (await health_of(session, node_id)).status is HealthStatus.UNKNOWN

    await pass_n(app, thresholds)
    assert (await health_of(session, node_id)).status is HealthStatus.UP
    assert await alerts_of(session, node_id) == []


async def test_a_new_node_that_is_dead_alerts(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-18: a node never checked that fails past the threshold goes down and alerts."""
    node_id = await an_entry(client, session, reality_params)
    network.tcp_open = False

    await pass_n(app, thresholds, DOWN_AFTER)

    assert [a.kind for a in await alerts_of(session, node_id)] == [AlertKind.DOWN]


async def test_a_restart_reads_the_state_back_and_announces_nothing_again(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-17: a new process picks up the run in progress and does not repeat a sent alert."""
    node_id = await an_entry(client, session, reality_params)
    network.tcp_open = False
    await pass_n(app, thresholds, DOWN_AFTER - 1)

    restarted = Database(thresholds.database_url)
    try:
        await health_watch.run_pass(restarted, settings=thresholds, prober_=None, now=NOW)
        assert (await health_of(session, node_id)).status is HealthStatus.DOWN
        assert len(await alerts_of(session, node_id)) == 1

        again = Database(thresholds.database_url)
        try:
            await health_watch.run_pass(again, settings=thresholds, prober_=None, now=NOW)
        finally:
            await again.dispose()
    finally:
        await restarted.dispose()

    assert len(await alerts_of(session, node_id)) == 1


async def test_each_change_of_state_is_exactly_one_pending_alert(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-19: a change leaves one undelivered alert, and a repeat pass leaves no more."""
    node_id = await an_entry(client, session, reality_params)
    network.tcp_open = False
    await pass_n(app, thresholds, DOWN_AFTER + 2)

    session.expire_all()
    pending = await health_watch.pending_alerts(session)

    assert [(a.node_id, a.kind, a.delivered_at, a.attempts) for a in pending] == [
        (node_id, AlertKind.DOWN, None, 0)
    ]


async def test_a_down_node_failing_a_second_check_stays_down_and_updates_its_checks(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-28: state is per node; a further failing check sends nothing and is recorded."""
    node_id = await an_entry(client, session, reality_params)
    network.handshake = False
    await pass_n(app, thresholds, DOWN_AFTER)

    async def failing() -> set[str]:
        session.expire_all()
        rows = await session.execute(
            select(NodeHealthResult.check)
            .where(NodeHealthResult.node_id == node_id)
            .where(NodeHealthResult.outcome == Outcome.FAIL.value)
        )
        return set(rows.scalars())

    assert await failing() == {"handshake"}

    network.tcp_open = False
    await pass_n(app, thresholds)

    assert await failing() == {"port"}
    assert (await health_of(session, node_id)).status is HealthStatus.DOWN
    assert len(await alerts_of(session, node_id)) == 1


async def test_a_whole_fleet_failing_is_one_alert_per_node(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-29: no special case; each node goes down on its own and has its own alert."""
    first = await an_entry(client, session, reality_params, "first", ENTRY_ADDRESS)
    second = await an_entry(client, session, reality_params, "second", LEAF_ADDRESS)
    network.tcp_open = False

    await pass_n(app, thresholds, DOWN_AFTER + 1)

    assert [len(await alerts_of(session, n)) for n in (first, second)] == [1, 1]


async def test_a_node_that_leaves_the_watched_states_while_down_is_dropped_silently(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-25: made a draft while down, the node is no longer watched and nothing is owed."""
    node_id = await an_entry(client, session, reality_params)
    network.tcp_open = False
    await pass_n(app, thresholds, DOWN_AFTER)
    assert len(await alerts_of(session, node_id)) == 1
    calls = len(network.tcp_calls)

    await nodes.set_node_state(session, node_id=node_id, state=NodeState.DRAFT)
    await pass_n(app, thresholds, 2)

    assert len(network.tcp_calls) == calls
    assert await health_of(session, node_id) is None
    assert await alerts_of(session, node_id) == []

    # It returns as not yet known, with no memory of having been down.
    await nodes.set_node_state(session, node_id=node_id, state=NodeState.ACTIVE)
    network.tcp_open = True
    await pass_n(app, thresholds, UP_AFTER)
    assert (await health_of(session, node_id)).status is HealthStatus.UP
    assert await alerts_of(session, node_id) == []


async def test_the_hop_reading_is_kept_so_the_next_pass_can_judge_bytes_moving(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-16: the stored hop reading is handed to the next pass, even across a restart."""
    entry_id = await an_entry(client, session, reality_params)
    await with_a_hop(client, entry_id)
    await place_probe_credential(session, entry_id)

    await pass_n(app, thresholds)
    first = await health_watch.previous_hops(session)
    assert first[entry_id].received_bytes == network.hop.received_bytes

    # The counters did not move since the stored reading: a dead hop.
    await pass_n(app, thresholds)
    session.expire_all()
    hop = await session.execute(
        select(NodeHealthResult.reason)
        .where(NodeHealthResult.node_id == entry_id)
        .where(NodeHealthResult.check == health_checks.Check.HOP.value)
    )
    assert hop.scalar_one() == health_checks.Reason.HOP_BYTES_STILL.value


async def test_nothing_the_watch_stores_names_a_user_a_credential_or_a_destination(
    client, session, app, reality_params, network, thresholds  # noqa: F811
) -> None:
    """HW-22: every stored value is a number, a time, a node id or a closed-vocabulary word."""
    node_id = await an_entry(client, session, reality_params)
    subject = await place_probe_credential(session, node_id)
    network.tcp_open = False
    await pass_n(app, thresholds, DOWN_AFTER)

    session.expire_all()
    health = await session.get(NodeHealth, node_id)
    results = (await session.execute(select(NodeHealthResult))).scalars().all()
    alerts = (await session.execute(select(HealthAlert))).scalars().all()
    for row in (health, *results, *alerts):
        for column in inspect(type(row)).column_attrs:
            value = getattr(row, column.key)
            text = str(value)
            assert ENTRY_ADDRESS not in text and subject not in text
            if column.key in {"id", "node_id"}:
                # A valid record ID can contain the same digits as a port.
                assert text == str(UUID(text))
            elif not isinstance(value, datetime.datetime):
                assert str(reality_params["port"]) not in text
    reasons = {r.value for r in health_checks.Reason}
    assert {r.reason for r in results} <= reasons
    assert (await session.scalar(select(func.count()).select_from(NodeHealthResult))) > 0


@pytest.mark.parametrize("direct", ["hop", "ssh", "port", "handshake", None])
def test_alert_names_the_direct_failure_when_the_fetch_also_fails(direct):
    """HW-4 HW-6 HW-8 HW-20: the down message identifies the direct failing check."""
    checks = health_checks
    failures = [
        checks.CheckResult("entry", checks.Check.TUNNEL, checks.Level.INSIDE,
                           Outcome.FAIL, checks.Reason.FETCH_FAILED)
    ]
    if direct:
        level = checks.Level.INSIDE if direct == "hop" else checks.Level.PLAIN
        failures.append(checks.CheckResult("entry", checks.Check(direct), level,
                                           Outcome.FAIL, checks.Reason.NO_ANSWER))
    report = checks.NodeReport("entry", NOW, tuple(failures))
    assert health_watch.alert_failure(report) == failures[-1]
