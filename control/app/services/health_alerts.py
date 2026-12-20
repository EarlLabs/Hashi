"""WHAT: Deliver pending node transitions to the owner.
WHY: A failed route must leave the latest state available for retry.
HOW: Lock each node, try the configured proxies in order and record the result."""

import asyncio
import datetime
import logging
import time
from pathlib import Path

import httpx
from sqlalchemy import select

from control.app.db import Database
from control.app.models.health import AlertKind, HealthAlert, NodeHealth, NodeHealthResult
from control.app.models.node import Node
from control.app.services.telegram_api import (
    CALL_TIMEOUT,
    CONNECT_TIMEOUT,
    TelegramApi,
    TelegramCallFailed,
)
from control.app.settings import Settings


async def send(paths: list[TelegramApi], owner: int, message: str) -> bool:
    for index, path in enumerate(paths):
        try:
            # HTTPX bounds individual I/O phases. Bound the whole attempt too,
            # including proxy connection and response, while the row is locked.
            budget = CONNECT_TIMEOUT if index + 1 < len(paths) else CALL_TIMEOUT
            async with asyncio.timeout(budget):
                await path.send_message(owner, message)
        except TelegramCallFailed, TimeoutError:
            continue
        return True
    return False


async def deliver(database: Database, paths: list[TelegramApi], owner: int) -> None:
    async for session in database.session():
        nodes = list(
            await session.scalars(
                select(HealthAlert.node_id).where(HealthAlert.delivered_at.is_(None)).distinct()
            )
        )
    # Each node owns its own transaction and FIFO. A slow node should not
    # consume the only dispatch slot. Keep DB connections and sends bounded.
    pending = iter(nodes)

    async def drain() -> None:
        for node_id in pending:
            await _deliver_node(database, paths, owner, node_id)

    results = await asyncio.gather(
        *(drain() for _ in range(min(4, len(nodes)))), return_exceptions=True
    )
    for result in results:
        if isinstance(result, BaseException):
            raise result


async def _deliver_node(
    database: Database, paths: list[TelegramApi], owner: int, node_id: str
) -> None:
    pending = select(HealthAlert).where(HealthAlert.delivered_at.is_(None))
    while True:
        async for session in database.session():
            health = await session.get(NodeHealth, node_id, with_for_update=True)
            alerts = list(
                await session.scalars(
                    pending.where(HealthAlert.node_id == node_id).order_by(
                        HealthAlert.created_at, HealthAlert.id
                    )
                )
            )
            if health is None or not alerts:
                return
            name = await session.scalar(select(Node.name).where(Node.id == node_id))
            group = alerts if alerts[0].attempts else alerts[:1]
            latest = group[-1]
            message = f"{name} recovered"
            if latest.kind == AlertKind.DOWN:
                check, level = latest.failed_check, latest.failed_level
                if not check:
                    legacy = (
                        await session.execute(
                            select(NodeHealthResult.check, NodeHealthResult.level)
                            .where(
                                NodeHealthResult.node_id == node_id,
                                NodeHealthResult.outcome == "fail",
                            )
                            .order_by(NodeHealthResult.check)
                            .limit(1)
                        )
                    ).first()
                    if legacy:
                        check, level = legacy
                detail = (
                    f"{check} ({'address' if level == 'plain' else 'inside'})"
                    if check
                    else "check unavailable"
                )
                message = f"{name} down: {detail}"
            delivered = await send(paths, owner, message)
            now = datetime.datetime.now(datetime.UTC)
            for alert in group:
                alert.attempts += 1
                alert.last_attempt_at = now
                if delivered:
                    alert.delivered_at = now
            await session.commit()
            if not delivered or len(group) == len(alerts):
                return


async def run(database: Database, settings: Settings) -> None:
    if (
        not settings.health_watch_interval
        or not settings.telegram_bot_token
        or not settings.telegram_owner_id
    ):
        return
    paths = [
        TelegramApi(
            token=settings.telegram_bot_token.get_secret_value(),
            api_url=settings.telegram_api_url,
            transport=httpx.AsyncHTTPTransport(proxy=proxy),
        )
        for proxy in (
            settings.telegram_alert_primary_proxy,
            settings.telegram_alert_secondary_proxy,
        )
        if proxy
    ]
    try:
        while True:
            try:
                await deliver(database, paths, settings.telegram_owner_id)
                Path("/tmp/hashi-alerts.deadline").write_text(
                    str(time.time() + max(1, settings.health_watch_interval) + 60)
                )
            except Exception:
                logging.getLogger(__name__).error("Health alert delivery pass failed.")
            await asyncio.sleep(max(1, settings.health_watch_interval))
    finally:
        for path in paths:
            await path.aclose()
