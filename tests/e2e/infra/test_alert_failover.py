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
    node_id = str(uuid.uuid4())
    name = f"watch-{node_id}"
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

    def matches(endpoint):
        response = httpx.get(f"{telegram_url}/_test/{endpoint}", trust_env=False)
        response.raise_for_status()
        return [
            (row["chat_id"], row["text"])
            for row in response.json()["result"]
            if name in row.get("text", "")
        ]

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

    def wait_for(predicate, seconds):
        end = time.monotonic() + seconds
        while not predicate():
            assert time.monotonic() < end, "stand condition timed out"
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
            run("up", "-d", "--no-deps", "--force-recreate", "telegram-bot")
            wait_for(lambda: sql(truth) == "1|t", 120)
            assert not route_ready()
            # A second bot startup exercises replay against the committed delivery marker.
            run("up", "-d", "--no-deps", "--force-recreate", "telegram-bot")
            wait_for(
                lambda: (
                    compose(
                        "exec", "-T", "telegram-bot", "test", "-s", "/tmp/hashi-alerts.deadline"
                    ).returncode
                    == 0
                ),
                120,
            )
            assert matches("sent") == [(telegram_owner_id, message)]
            assert matches("secondary-sent") == [(telegram_owner_id, message)]
            assert sql(truth) == "1|t"
        finally:
            run("exec", "-T", "leaf", "awg-quick", "up", "/etc/amneziawg/leaf.conf")
    finally:
        try:
            sql(f"DELETE FROM nodes WHERE id='{node_id}'")
        finally:
            run("up", "-d", "--no-deps", "telegram-bot")
            wait_for(route_ready, 90)
