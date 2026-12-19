"""The node health watch, on a schedule: state per node, changed only past thresholds — M43.2.

WHAT: ``watch_forever`` runs ``run_pass`` every ``health_watch_interval``. A pass asks
      ``health_checks`` about every watched node, folds each node's results into its
      persisted ``NodeHealth`` (up, down, or not yet known), and, for each change of state
      that is to be announced, inserts exactly one ``HealthAlert`` row in the same
      transaction as the state change.
WHY:  flapping must not page (HW-15): one lost probe is noise, so a node is called down
      only after ``health_down_threshold`` consecutive failing passes and up again only
      after ``health_up_threshold`` passing ones. The run and the state live in Postgres
      so a restart neither forgets a run in progress nor announces an old outage again
      (HW-17). State is per node (HW-28) and nothing is special-cased for a fleet-wide
      failure (HW-29): every node counts its own run, so each goes down on its own.
HOW:  ``fold`` is the decision, a pure function of the previous state, one pass's verdict
      and the thresholds, so the table of cases is testable without a database.

      A PASS'S VERDICT: failing when any result is ``FAIL``; healthy when none is and at
      least one is ``PASS``; otherwise it has no verdict and leaves both streaks as they
      were. ``UNKNOWN`` means "could not ask" (HW-9) and never counts toward either run.

      THE TRANSITIONS. Not yet known goes down on the down threshold (announced, HW-18) and
      up on the up threshold (silent, HW-18). Up goes down on the down threshold
      (announced). Down goes up on the up threshold (announced). A down node that keeps
      failing, or fails another check, changes nothing but its stored results (HW-28).

      WHAT IS NOT WATCHED. A node outside ``health_checks.WATCHED`` has its state row and
      any alert nobody has announced deleted on each pass, so a node made a draft or
      retired while down stops being watched and nothing is said about it (HW-25), and one
      that returns starts from not yet known.

      The watch owns separate state and leaves ``last_probe_*`` untouched. See
      ``services/health.py`` for the remeasurement loop.

      A pass never writes an address, a credential or an exception message anywhere: the
      results are members of closed vocabularies, and the log carries node counts and
      exception type names only (HW-22).
"""

import asyncio
import contextlib
import dataclasses
import datetime
import logging

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.db import Database
from control.app.models import (
    AlertKind,
    HealthAlert,
    HealthStatus,
    Node,
    NodeHealth,
    NodeHealthResult,
)
from control.app.services import health_checks, prober
from control.app.services.health_checks import Check, CheckResult, NodeReport, Outcome
from control.app.services.prober import Prober
from control.app.settings import Settings
from edge.registry import HopReading

logger = logging.getLogger(__name__)


@dataclasses.dataclass(frozen=True)
class Folded:
    """What one pass did to one node's state."""

    status: HealthStatus
    failing_streak: int
    passing_streak: int
    # The alert this pass owes, or ``None``: nothing changed, or the change is silent.
    alert: AlertKind | None


def verdict_of(report: NodeReport) -> bool | None:
    """``True`` for a failing pass, ``False`` for a healthy one, ``None`` for neither."""
    if report.failing():
        return True
    if any(r.outcome is Outcome.PASS for r in report.results):
        return False
    return None


def fold(
    *,
    status: HealthStatus,
    failing_streak: int,
    passing_streak: int,
    failing: bool | None,
    down_threshold: int,
    up_threshold: int,
) -> Folded:
    """One pass's verdict applied to one node's state (HW-15, HW-16, HW-18, HW-28)."""
    if failing is None:
        return Folded(status, failing_streak, passing_streak, None)
    if failing:
        failing_streak, passing_streak = failing_streak + 1, 0
    else:
        failing_streak, passing_streak = 0, passing_streak + 1

    if failing and failing_streak >= down_threshold and status is not HealthStatus.DOWN:
        return Folded(HealthStatus.DOWN, failing_streak, passing_streak, AlertKind.DOWN)
    if not failing and passing_streak >= up_threshold and status is not HealthStatus.UP:
        # Down to up is announced; not-yet-known to up is not.
        announced = AlertKind.UP if status is HealthStatus.DOWN else None
        return Folded(HealthStatus.UP, failing_streak, passing_streak, announced)
    return Folded(status, failing_streak, passing_streak, None)


def alert_failure(report: NodeReport) -> CheckResult:
    """Prefer a direct diagnostic over a failed fetch that may follow from it."""
    failures = report.failing()
    return next((r for r in failures if r.check != Check.TUNNEL), failures[0])


async def record(
    session: AsyncSession,
    report: NodeReport,
    *,
    settings: Settings,
) -> HealthAlert | None:
    """Fold one node's report into its persisted state. Returns the alert it inserted.

    Flushes but does not commit: the state, the stored results and the alert are one
    transaction, which is what makes "exactly one alert per change" hold across a crash.
    """
    health = await session.get(NodeHealth, report.node_id)
    if health is None:
        health = NodeHealth(
            node_id=report.node_id,
            status=HealthStatus.UNKNOWN,
            failing_streak=0,
            passing_streak=0,
            checked_at=report.at,
            changed_at=report.at,
        )
        session.add(health)

    folded = fold(
        status=health.status,
        failing_streak=health.failing_streak,
        passing_streak=health.passing_streak,
        failing=verdict_of(report),
        down_threshold=settings.health_down_threshold,
        up_threshold=settings.health_up_threshold,
    )
    if folded.status is not health.status:
        health.changed_at = report.at
    health.status = folded.status
    health.failing_streak = folded.failing_streak
    health.passing_streak = folded.passing_streak
    health.checked_at = report.at
    # A pass that could not read the hop keeps the last reading: the counters only grow,
    # so comparing against an older one is still a fair question.
    if report.hop is not None:
        health.hop_latest_handshake = report.hop.latest_handshake
        health.hop_received_bytes = report.hop.received_bytes
        health.hop_sent_bytes = report.hop.sent_bytes

    await session.flush()
    await session.execute(
        delete(NodeHealthResult).where(NodeHealthResult.node_id == report.node_id)
    )
    session.add_all(
        NodeHealthResult(
            node_id=report.node_id,
            check=r.check.value,
            level=r.level.value,
            outcome=r.outcome.value,
            reason=r.reason.value,
            transport=r.transport,
        )
        for r in report.results
    )
    alert = None
    if folded.alert is not None:
        alert = HealthAlert(node_id=report.node_id, kind=folded.alert, attempts=0)
        if folded.alert is AlertKind.DOWN:
            failure = alert_failure(report)
            alert.failed_check = failure.check.value
            alert.failed_level = failure.level.value
        session.add(alert)
    await session.flush()
    return alert


async def forget_unwatched(session: AsyncSession) -> None:
    """Drop the state, and any unannounced alert, of every node the watch does not dial (HW-25)."""
    unwatched = select(Node.id).where(Node.state.not_in(health_checks.WATCHED))
    await session.execute(delete(NodeHealth).where(NodeHealth.node_id.in_(unwatched)))
    await session.execute(
        delete(HealthAlert)
        .where(HealthAlert.node_id.in_(unwatched))
        .where(HealthAlert.delivered_at.is_(None))
    )


async def previous_hops(session: AsyncSession) -> dict[str, HopReading]:
    """Each node's last stored hop reading, for the next judgement of "bytes moving"."""
    rows = await session.execute(
        select(NodeHealth).where(NodeHealth.hop_received_bytes.is_not(None))
    )
    return {
        h.node_id: HopReading(
            latest_handshake=h.hop_latest_handshake,
            received_bytes=h.hop_received_bytes or 0,
            sent_bytes=h.hop_sent_bytes or 0,
        )
        for h in rows.scalars()
    }


async def pending_alerts(session: AsyncSession) -> list[HealthAlert]:
    """Every alert nothing has announced yet, oldest first."""
    rows = await session.execute(
        select(HealthAlert)
        .where(HealthAlert.delivered_at.is_(None))
        .order_by(HealthAlert.created_at, HealthAlert.id)
    )
    return list(rows.scalars())


async def run_pass(
    database: Database,
    *,
    settings: Settings,
    prober_: Prober | None,
    now: datetime.datetime | None = None,
) -> int:
    """One pass over the fleet. Returns how many nodes were folded in.

    Each node is checked and recorded in a session of its own, so a node whose checks
    raise costs its own reading and no other's, and its state change commits as soon as
    it is decided rather than waiting behind a slow node.
    """
    ids: list[str] = []
    hops: dict[str, HopReading] = {}
    async for session in database.session():
        await forget_unwatched(session)
        await session.commit()
        listed = await session.execute(
            select(Node.id)
            .where(Node.state.in_(health_checks.WATCHED))
            .order_by(Node.created_at, Node.id)
        )
        ids = list(listed.scalars())
        hops = await previous_hops(session)

    done = 0
    for node_id in ids:
        try:
            async for session in database.session():
                node = await session.get(Node, node_id)
                if node is None:
                    continue
                report = await health_checks.run_node_checks(
                    session,
                    node,
                    settings=settings,
                    prober=prober_,
                    now=now or datetime.datetime.now(datetime.UTC),
                    previous_hop=hops.get(node_id),
                )
                if report is None:
                    continue
                await record(session, report, settings=settings)
                await session.commit()
                done += 1
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # The type only, never ``str(exc)``: what the SSH layer raises can carry the
            # host's address (HW-22).
            logger.error("checking node %s failed: %s", node_id, type(exc).__name__)
    return done


async def watch_forever(database: Database, *, settings: Settings) -> None:
    """Sleep, run a pass, repeat, until cancelled.

    Sleeps first, so a control plane that has just started does not dial the fleet in its
    first second. A pass that fails is logged and the loop goes on: a loop that dies once
    dies silently, and nothing alerts on the watch going quiet.
    """
    probe = prober.from_settings(settings)
    while True:
        await asyncio.sleep(settings.health_watch_interval)
        try:
            checked = await run_pass(database, settings=settings, prober_=probe)
            logger.info("health watch checked %d node(s)", checked)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(
                "a health watch pass failed: %s; next pass in %.0f seconds",
                type(exc).__name__,
                settings.health_watch_interval,
            )


def start_watch(database: Database, *, settings: Settings) -> asyncio.Task | None:
    """The loop as a task for the lifespan to hold, or ``None`` when it is turned off."""
    if settings.health_watch_interval <= 0:
        return None
    return asyncio.create_task(watch_forever(database, settings=settings), name="health-watch")


async def stop_watch(task: asyncio.Task | None) -> None:
    """Cancel the loop and wait for it, so no session is open when the pool is disposed."""
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
