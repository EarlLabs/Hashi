"""WHAT: Deliver a queued transition when the bot boots during a primary leaf outage.
WHY: HW-30 requires a route independent of the failing leaf and of Telegram login.
HOW: Stop the primary leaf tunnel, seed the queue and compare Postgres with the fake's receipts.
"""

import time
import uuid

import httpx


def test_hw_30_bot_starts_and_delivers_through_the_second_leaf(
    compose, telegram_url, telegram_owner_id
):
    """HW-30: fail over on both boots. HW-19, HW-21, HW-23: announce each transition once."""
    node_id = str(uuid.uuid4())
    name = f"watch-{node_id}"
    recovery_id = str(uuid.uuid4())
    recovery_name = f"watch-{recovery_id}"
    message = f"{name} down: tunnel (inside)"

    def run(*args):
        result = compose(*args)
        assert result.returncode == 0, f"stand operation failed: {args[0]}"
        return result.stdout.strip()

    def sql(statement):
        return run(
            "exec",
            "-T",
            "db",
            "sh",
            "-c",
            'exec psql -XqAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"',
            "psql",
            statement,
        )

    def matches(endpoint, expected):
        response = httpx.get(f"{telegram_url}/_test/{endpoint}", trust_env=False)
        response.raise_for_status()
        receipts = [
            (row["chat_id"], row["text"])
            for row in response.json()["result"]
            if any(n in row.get("text", "") for n in (name, recovery_name))
        ]
        return receipts == expected

    def check_receipts(expected):
        for endpoint in ("sent", "secondary-sent"):
            receipts_match = matches(endpoint, expected)
            assert receipts_match, "unexpected alert receipts"

    probe = """
import os
import httpx
with httpx.Client(proxy=os.environ["HASHI_TELEGRAM_ALERT_PRIMARY_PROXY"],
                  trust_env=False, timeout=2) as client:
    r = client.get("http://10.90.1.9:8081/_test/sent")
    raise SystemExit(int(r.status_code != 200))
"""

    def route_ready(route="PRIMARY"):
        return (
            compose(
                "exec", "-T", "telegram-bot", "python", "-c", probe.replace("PRIMARY", route)
            ).returncode
            == 0
        )

    def recreate_bot():
        previous = run("ps", "--all", "-q", "telegram-bot")
        run("up", "-d", "--no-deps", "--force-recreate", "telegram-bot")
        current = run("ps", "--status", "running", "-q", "telegram-bot")
        replaced = bool(previous and current and previous != current)
        assert replaced, "bot container was not replaced"

    marker = "/tmp/hashi-alerts.deadline"

    def worker_state():
        # Return only fixed categories, including when exec itself fails.
        probe = f"""
from pathlib import Path
heartbeat = Path("/tmp/hashi-telegram-bot.alive").is_file()
marker = Path("{marker}").is_file()
running = Path("/proc/1/comm").read_text().strip().startswith("python")
print(int(running), int(heartbeat), int(marker))
"""
        result = compose("exec", "-T", "telegram-bot", "python", "-c", probe)
        bits = result.stdout.split()
        if result.returncode or len(bits) != 3 or any(bit not in ("0", "1") for bit in bits):
            return "worker state unavailable"
        return f"bot process={bits[0]}, heartbeat={bits[1]}, marker={bits[2]}"

    def wait_for(predicate, seconds, failure="stand condition timed out"):
        end = time.monotonic() + seconds
        while not predicate():
            if time.monotonic() >= end:
                raise AssertionError(f"{failure} ({worker_state()})")
            time.sleep(1)

    wait_for(route_ready, 60)
    wait_for(lambda: route_ready("SECONDARY"), 60)
    run("stop", "telegram-bot")
    try:
        run("exec", "-T", "leaf", "awg-quick", "down", "/etc/amneziawg/leaf.conf")
        try:
            sql(f"""
                BEGIN;
                INSERT INTO nodes (id,name,address,location_label,state,ssh_port,ssh_user)
                VALUES ('{node_id}','{name}','127.0.0.1','fixture','active',22,'fixture');
                INSERT INTO node_health (node_id,status,failing_streak,passing_streak,
                                         checked_at,changed_at)
                VALUES ('{node_id}','down',1,0,now(),now());
                INSERT INTO health_alerts (id,node_id,kind,attempts,failed_check,failed_level)
                VALUES ('{node_id}','{node_id}','down',0,'tunnel','inside');
                COMMIT;
            """)
            truth = "SELECT attempts, delivered_at IS NOT NULL FROM health_alerts "
            truth += f"WHERE id='{node_id}'"
            assert sql(truth) == "0|f"
            recreate_bot()
            wait_for(lambda: sql(truth) == "1|t", 120, "down delivery timed out")
            assert not route_ready()
            expected = [(telegram_owner_id, message)]
            check_receipts(expected)
            # Queue a recovery while PID 1 is stopped. Only the next bot process
            # can deliver it. Leave the first node down through the replay.
            run("stop", "telegram-bot")
            sql(f"""
                BEGIN;
                INSERT INTO nodes (id,name,address,location_label,state,ssh_port,ssh_user)
                VALUES ('{recovery_id}','{recovery_name}','127.0.0.2',
                        'fixture','active',22,'fixture');
                INSERT INTO node_health (node_id,status,failing_streak,passing_streak,
                                         checked_at,changed_at)
                VALUES ('{recovery_id}','up',0,1,now(),now());
                INSERT INTO health_alerts (id,node_id,kind,attempts)
                VALUES ('{recovery_id}','{recovery_id}','up',0);
                COMMIT;
            """)
            recovery = (
                "SELECT attempts, delivered_at IS NOT NULL FROM health_alerts "
                f"WHERE id='{recovery_id}'"
            )
            assert sql(recovery) == "0|f"
            recreate_bot()
            wait_for(lambda: sql(recovery) == "1|t", 120, "recovery delivery timed out")
            # The new container has a private /tmp. Its first completed scan
            # includes the recovery queued before boot.
            wait_for(
                lambda: (
                    compose(
                        "exec",
                        "-T",
                        "telegram-bot",
                        "python",
                        "-c",
                        f"import os; raise SystemExit(os.path.getsize('{marker}') == 0)",
                    ).returncode
                    == 0
                ),
                120,
                "alert pass did not finish",
            )
            check_receipts([*expected, (telegram_owner_id, f"{recovery_name} recovered")])
            assert sql(recovery) == "1|t"
            assert sql(truth) == "1|t"
        finally:
            run("exec", "-T", "leaf", "awg-quick", "up", "/etc/amneziawg/leaf.conf")
    finally:
        try:
            sql(f"DELETE FROM nodes WHERE id IN ('{node_id}','{recovery_id}')")
        finally:
            run("up", "-d", "--no-deps", "telegram-bot")
            wait_for(route_ready, 90)
