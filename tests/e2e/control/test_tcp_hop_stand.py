"""Replay one mixed pair on a fresh leased private stand."""

import os
from itertools import product

import pytest

from tests.e2e.control.test_private_subscription_refresh import step


@pytest.mark.skipif(os.environ.get("M47_EMPTY_STAND") != "1", reason="requires leased stand")
@pytest.mark.parametrize("_rules", [None], ids=["HT-4 HT-6 HT-7 HT-8 HT-9 HT-10"])
def test_ht_4_ht_6_ht_7_ht_8_ht_9_ht_10_mixed_tcp_hop(_rules):
    """HT-4 HT-6 HT-7 HT-8 HT-9 HT-10: measure both routes across a leaf outage."""
    transport = os.environ["M47_TRANSPORT"]
    candidate = os.environ["M47_ROUTE"]
    assert transport in {"vless-xhttp", "vless-reality"}
    assert candidate in {"shared", "dedicated"}
    step("nodes")
    actors = ("assigned", "ordinary")
    for actor in actors:
        step("user", actor)
    step("assign", "assigned")
    for route in ("shared", "dedicated"):
        if route == candidate:
            step("tcp", route, transport)
        else:
            step(route)
    step("apply")
    step("check-shared")
    step("tcp-check", "assigned", "dedicated", "private")
    step("routing")
    step("apply")
    step("identities")
    for phase in ("healthy", "cut", "recovered"):
        if phase == "cut":
            step("cut-tcp", "shared" if candidate == "shared" else "private")
        if phase == "recovered":
            step("apply")
        step("tcp-health", "fail" if phase == "cut" else "pass")
        for route, users, listeners, leaf in (
            ("shared", actors, ("ordinary", "xhttp"), "shared"),
            ("dedicated", ("assigned",), ("dedicated",), "private"),
        ):
            expected = "closed" if phase == "cut" and route == candidate else leaf
            for actor, inbound in product(users, listeners):
                step("tcp-check", actor, inbound, expected)
                step("tcp-check", actor, inbound, "entry")
                step("tcp-check", actor, inbound, "refused")
