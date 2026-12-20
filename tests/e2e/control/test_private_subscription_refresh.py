"""Private-node traffic and subscription delivery on the leased three-node stand."""

import os
import subprocess
from pathlib import Path

import pytest

WALK = Path(__file__).resolve().parents[3] / "scripts/acceptance/private-nodes.sh"
pytestmark = pytest.mark.skipif(
    os.environ.get("M44_EMPTY_STAND") != "1",
    reason="requires the isolated empty private-node stand",
)


CATEGORIES = (
    "M44_OBSERVER_START",
    "M44_SUBSCRIPTION_FETCH",
    "M44_ROUTE_SELECTION",
    "M44_CLIENT_CONFIG",
    "M44_CLIENT_START",
    "M44_CLIENT_RUNTIME",
    "M44_CLIENT_CHECK",
    "M44_CLIENT_READY",
    "M44_CLIENT_READY_TIMEOUT",
    "M44_CLIENT_WINNER_ARRIVAL",
    "M44_CLIENT_LOSER_ARRIVAL",
    "M44_CLIENT_COLLISION",
    "M44_CLIENT_COLLISION_TIMEOUT",
    "M44_CLIENT_CLEANUP",
    "M44_TRANSFER",
    "M44_EXIT_CHECK",
    "M44_CONTROL",
    "M44_AUDIT_CHANGED",
)


def failure_category(stderr):
    lines = stderr.splitlines()
    return next((name for name in CATEGORIES if name.encode() in lines), "M44_STAND_ACTION")


def step(*args):
    try:
        result = subprocess.run([WALK, *args], capture_output=True, timeout=180)
    except subprocess.TimeoutExpired:
        pytest.fail("private stand action timed out", pytrace=False)
    if result.returncode:
        pytest.fail(
            f"private stand action failed: {args[0]} ({failure_category(result.stderr)})",
            pytrace=False,
        )


def pn_1_pn_7_original_shared_exit():
    """PN-1 PN-7: assign ownership and measure the original shared exit."""
    step("nodes")
    step("user", "assigned")
    step("user", "ordinary")
    step("assign", "assigned")
    step("shared")
    step("apply")
    step("check-shared")


def pn_5_pn_6_pn_2_pn_4_pn_9_pn_11_bound_routes():
    """PN-5 PN-6 PN-2 PN-4 PN-9 PN-11: place, inspect and exercise the dedicated route."""
    step("dedicated")
    step("apply")

    step("inspect")
    step("check-private")
    for action in ("client-list", "client-connect", "client-check"):
        step(action)
    step("later-link")
    step("user", "later")
    step("apply")
    step("check-later")


def pn_3_pn_10_publication_and_immediate_withdrawal():
    """PN-3 PN-10: refresh before applying re-restriction."""
    step("assign", "everyone")
    step("check-public-refresh")
    step("apply")
    step("check-public")
    step("assign", "assigned")
    step("check-refresh")
    step("apply")
    step("check-restricted")
    step("check-later")


def pn_7_pn_8_pn_12_outage_and_privacy():
    """PN-7 PN-8 PN-12: cut the hop and compare audit state around traffic."""
    step("cut")
    step("check-outage")
    step("client-outage")
    step("apply")
    step("check-restricted")
    step("check-privacy")


@pytest.mark.parametrize("_rules", [None], ids=["PN-13 PN-14 PN-15 PN-16"])
def test_pn_1_pn_2_pn_3_pn_4_pn_5_pn_6_pn_7_pn_8_pn_9_pn_10_pn_11_pn_12_private_stand(_rules):
    """PN-1 PN-2 PN-3 PN-4 PN-5 PN-6 PN-7 PN-8 PN-9 PN-10 PN-11 PN-12.

    PN-13 PN-14 PN-15 PN-16: list, select and measure the shipped client routes.
    """
    pn_1_pn_7_original_shared_exit()
    pn_5_pn_6_pn_2_pn_4_pn_9_pn_11_bound_routes()
    pn_3_pn_10_publication_and_immediate_withdrawal()
    pn_7_pn_8_pn_12_outage_and_privacy()
