"""The stack, as an operator's `docker compose ps` sees it.

WHAT: every service in the booted e2e stack reports healthy.
WHY:  tests/infra/test_compose.py reads the compose files and proves what they
      SAY. This proves what they DO, and the gap between the two is where the
      expensive failures live — a bind mount that resolves on the daemon rather
      than in this checkout, a healthcheck command missing from the image, a
      dependency ordering that only breaks on a cold volume.
HOW:  asks compose for the state of the project named by E2E_PROJECT. Boots
      nothing: an unbooted stack is a failed scenario, not something to fix by
      starting one mid-test.

Boundary: real control + postgres + caddy, plus the fake Telegram the e2e overlay runs
beside them (M37.4) — stubbed, and part of every stand — and the add-user bot as its own
container (M39), switched on for the stand behind the `telegram-bot` profile. Nothing external.
"""

import json
import time


def services(compose) -> dict[str, dict]:
    result = compose("ps", "--format", "json")
    assert result.returncode == 0, f"compose ps failed:\n{result.stderr}"
    # compose emits either one JSON object per line or a single JSON array,
    # depending on version. Accept both rather than pinning a compose release.
    text = result.stdout.strip()
    assert text, "the e2e stack is not up — run: make e2e-up"
    parsed = json.loads(text) if text.startswith("[") else [
        json.loads(line) for line in text.splitlines() if line.strip()
    ]
    return {entry["Service"]: entry for entry in parsed}


def test_every_service_is_running(compose) -> None:
    """Caddy is the one that used to be missing here: its config arrived as a
    bind mount, which exists only on the machine holding this checkout."""
    state = services(compose)
    assert set(state) == {
        "control", "db", "caddy", "telegram", "telegram-bot",
        # M40: the bot's egress sidecar (its way out, over AmneziaWG to the leaf) and the
        # stand's leaf itself. The bot has no network of its own — it rides the sidecar's.
        "telegram-bot-egress", "leaf", "telegram-alert-primary",
        "telegram-alert-egress", "alert-leaf",
    }, (
        f"unexpected set of running services: {sorted(state)}"
    )
    stopped = {name: entry["State"] for name, entry in state.items()
               if entry["State"] != "running"}
    assert stopped == {}, f"services not running: {stopped}"


def test_every_service_reports_healthy(compose) -> None:
    """A container that is up but unhealthy is the failure mode `ps` hides."""
    deadline = time.monotonic() + 60
    while True:
        state = services(compose)
        starting = []
        checked = ("telegram-bot", "telegram-alert-primary", "telegram-alert-egress", "alert-leaf")
        for name in checked:
            assert name in state, f"{name} is missing"
            health = state[name].get("Health")
            assert health in ("starting", "healthy"), f"{name} health is {health!r}"
            if health == "starting":
                starting.append(name)
        if not starting:
            break
        remaining = deadline - time.monotonic()
        assert remaining > 0, f"services still starting after 60s: {starting}"
        time.sleep(min(2, remaining))
    unhealthy = {
        name: entry.get("Health")
        for name, entry in state.items()
        if entry.get("Health") not in ("healthy", "")
    }
    assert unhealthy == {}, f"unhealthy services: {unhealthy}"


def test_the_database_is_actually_reachable_from_the_control_plane(compose) -> None:
    """`depends_on: service_healthy` is a promise about ordering, not about
    connectivity — the two diverge the moment a network or a name changes."""
    result = compose("exec", "-T", "control", "python", "-c",
                     "import socket; socket.create_connection(('db', 5432), timeout=5)")
    assert result.returncode == 0, (
        f"the control plane cannot open a socket to db:5432:\n{result.stderr}"
    )


def test_hw_30_alert_sender_reaches_the_stand_fake_only_through_its_proxy(compose) -> None:
    """Check the isolated fixture from the running sender without writing a message."""
    namespaces = []
    for service in ("telegram-bot", "telegram-alert-primary", "telegram-bot-egress"):
        result = compose("exec", "-T", service, "readlink", "/proc/self/ns/net")
        assert result.returncode == 0
        namespaces.append(result.stdout.strip())
    assert namespaces[0] and len(set(namespaces)) == 1
    direct_probe = """
import socket
try:
    direct = socket.create_connection(("10.90.1.9", 8081), timeout=3)
except OSError:
    pass
else:
    direct.close()
    raise AssertionError("control has a direct route to the fake")
"""
    assert compose("exec", "-T", "control", "python", "-c", direct_probe).returncode == 0
    probe = """
import os
import httpx

assert os.environ["HASHI_TELEGRAM_API_URL"] == "http://10.90.1.9:8081"
assert os.environ["HASHI_TELEGRAM_ALERT_SECONDARY_PROXY"] == "http://telegram-alert-egress:18082"
with httpx.Client(proxy=os.environ["HASHI_TELEGRAM_ALERT_PRIMARY_PROXY"],
                  trust_env=False, timeout=5) as client:
    response = client.get("http://10.90.1.9:8081/_test/sent")
    assert response.status_code == 200
with httpx.Client(proxy=os.environ["HASHI_TELEGRAM_ALERT_SECONDARY_PROXY"],
                  trust_env=False, timeout=5) as client:
    assert client.get("http://10.90.1.9:8081/_test/sent").status_code == 200
    try:
        wrong_port = client.get("http://10.90.1.9:8082/_test/sent")
    except httpx.TransportError:
        pass
    else:
        assert not wrong_port.is_success
"""
    result = compose("exec", "-T", "telegram-bot", "python", "-c", probe)
    assert result.returncode == 0, "alert sender failed the direct/proxied fixture checks"
