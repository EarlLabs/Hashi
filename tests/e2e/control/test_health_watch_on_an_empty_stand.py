"""M43 blind walk with real Reality clients and servers and an AmneziaWG hop."""

import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest

HARNESS = Path(__file__).resolve().parents[3] / "scripts/acceptance/health-watch.sh"
pytestmark = pytest.mark.skipif(
    os.environ.get("M43_EMPTY_STAND") != "1", reason="requires a dedicated empty stand"
)


def action(name):
    result = subprocess.run(
        [HARNESS, name], capture_output=True, text=True, timeout=300 if name == "setup" else 60
    )
    assert result.returncode == 0, f"stand action failed: {name}"
    return result.stdout


def wait_for(predicate):
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(1)
    pytest.fail("the expected stand observation did not arrive")


def test_the_owner_rehearses_node_faults_from_an_empty_stand(base_url):
    """HW-4 HW-6 HW-8 HW-12 HW-13 HW-15 HW-19 HW-20 HW-21 HW-23 HW-24 HW-32."""
    action("setup")

    def leaf_state():
        return [
            s.strip()
            for s in next(
                (
                    line
                    for line in action("state").splitlines()
                    if line.strip().startswith("m43-leaf")
                    and line.split("|")[1].strip() in {"up", "down", "unknown"}
                ),
                "||||",
            ).split("|")
        ]

    def readings():
        return [
            tuple(cell.strip() for cell in line.split("|")) for line in action("state").splitlines()
        ]

    def healthy():
        rows = readings()
        expected = {
            (node, check)
            for node in ("m43-entry", "m43-leaf")
            for check in ("port", "handshake", "tunnel", "ssh")
        }
        expected.add(("m43-entry", "hop"))
        return expected <= {(r[0], r[1]) for r in rows if len(r) == 5 and r[3] == "pass"}

    wait_for(healthy)
    wait_for(lambda: leaf_state()[1] == "up")
    action("drop-one")
    wait_for(lambda: leaf_state()[3] == "1")
    wait_for(lambda: leaf_state()[3] == "0")
    assert action("messages") == ""
    expected = []
    for fault, check in (("transport", "port"), ("ssh", "ssh"), ("inside", "tunnel")):
        try:
            if fault == "transport":
                action("delivery-stop")
            action(f"{fault}-stop")
            if fault == "transport":
                try:
                    with httpx.Client(base_url=base_url, trust_env=False) as panel:
                        login = panel.post(
                            "/panel/login",
                            data={"username": "owner", "password": "e2e-operator-password"},
                        )
                        assert login.status_code == 303
                        wait_for(lambda: "alert not delivered" in panel.get("/panel/nodes").text)
                        view = panel.get("/panel/nodes/table").text
                        for label in ("health: down", "last check:", "UTC", "failing: port"):
                            visible = label in view
                            assert visible, f"missing panel text: {label}"
                    assert action("messages") == ""
                finally:
                    action("delivery-start")
            level = "inside" if fault == "inside" else "address"
            expected.append(f"m43-leaf down: {check} ({level})")
            wait_for(lambda: action("messages").splitlines() == expected)
            if fault == "transport":
                wait_for(
                    lambda: any(
                        len(row) == 6
                        and row[:2] == ("m43-leaf", "down")
                        and int(row[4]) >= 2
                        and row[5]
                        for row in readings()
                    )
                )
                with httpx.Client(base_url=base_url, trust_env=False) as panel:
                    login = panel.post(
                        "/panel/login",
                        data={"username": "owner", "password": "e2e-operator-password"},
                    )
                    assert login.status_code == 303
                    view = panel.get("/panel/nodes/table")
                    assert view.status_code == 200
                    still_failed = "alert not delivered" in view.text
                    assert not still_failed, "delivered alert still marked failed"
            if fault in {"inside", "ssh"}:
                rows = readings()
                assert any(r[:4] == ("m43-leaf", "port", "plain", "pass") for r in rows)
                if fault == "ssh":
                    assert any(r[:4] == ("m43-leaf", "tunnel", "inside", "pass") for r in rows)
            streak = int(leaf_state()[3])
            wait_for(lambda minimum=streak: int(leaf_state()[3]) > minimum)
        finally:
            action(f"{fault}-start")
        expected.append("m43-leaf recovered")
        wait_for(lambda: action("messages").splitlines() == expected)

    # HW-6: both TLS listeners stay up throughout the interruption.
    try:
        action("hop-cut")
        expected.append("m43-entry down: hop (inside)")
        wait_for(lambda: action("messages").splitlines() == expected)
        measurements = readings()
        assert any(r[:4] == ("m43-entry", "tunnel", "inside", "fail") for r in measurements)
        for node in ("m43-entry", "m43-leaf"):
            assert any(row[:4] == (node, "port", "plain", "pass") for row in measurements)
    finally:
        action("hop-heal")
    expected.append("m43-entry recovered")
    wait_for(lambda: action("messages").splitlines() == expected)
    wait_for(healthy)
    passes = int(leaf_state()[4])
    wait_for(lambda: int(leaf_state()[4]) > passes)
    alerts = [r for r in readings() if len(r) == 6 and r[1] in {"up", "down"}]
    assert len(alerts) == len(expected)
    assert all(r[-1] for r in alerts)
    assert action("messages").splitlines() == expected
