"""Operator-facing listener effects.

WHAT: Check the delivery channel and eligible links before a listener change.
WHY:  A public entry can also carry a route to a private leaf.
HOW:  Render the operational sheets and vary the same user's two link selections.
"""

from types import SimpleNamespace

import pytest

from control.app.models import TransportPurpose
from control.app.panel.routes import TEMPLATES
from control.app.services import access, console, listener_effects, subscriptions, users
from edge.registry import SubscriptionFormat

from ._panel_dom import dom, one, text_of
from .test_node_scopes import _node, _person, _transport


@pytest.mark.parametrize("name", [
    "node_transports", "remove_transport", "withdraw_transport", "rotate_keys", "replace_params",
])
def test_pm_7_operations_use_the_shared_modal(name):
    effect = listener_effects.Effect(
        "Public", frozenset({SubscriptionFormat.V1_URI_LIST}), False, True,
    )
    row = SimpleNamespace(id="row", node="east", name="east", for_users=True, transport="test",
                          holders=1, effect=effect)
    markup = TEMPLATES.get_template(f"panel/{name}_dialog.html").render(
        key=row, offer=row, node=row, boxes=[], transports=[], offers=[],
    )
    dialog = one(dom(markup), ".//*[@role='dialog']")
    assert "dialog-sheet" in dialog.get("class").split()
    title = one(dialog, "./header/h3")
    assert title.get("id") == dialog.get("aria-labelledby")
    close = one(dialog, "./header/button[@aria-label='Close dialog']")
    assert "data-close-dialog" in close.attrib
    assert one(dialog, ".//*[@class='dialog-actions']") is not None


@pytest.mark.parametrize(("protocol", "expected", "absent"), [
    ("vless-reality", "Subscription link on refresh", "config-file link"),
    ("amneziawg", "config-file link", "Subscription link on refresh"),
])
def test_pm_7_picker_announces_only_the_chosen_effect(protocol, expected, absent):
    choices = {
        "one": listener_effects.Placement("East", listener_effects.direct_scope(False)),
        "two": listener_effects.Placement("West", listener_effects.direct_scope(True)),
    }
    tuning = {"vless-reality": (), "amneziawg": ()}
    markup = TEMPLATES.get_template("panel/enable_transport_dialog.html").render(
        choices=choices, node_id="two", tuning=tuning,
        delivery=console.delivery_notes(list(tuning)),
        values={"transport_name": protocol}, errors={"transport_name": "Refused"}, pools={},
    )
    tree = dom(markup)
    status = one(tree, ".//*[@role='status']")
    said = text_of(status)
    assert "owner or additional users" in said and "Public" not in said
    assert expected in said and absent not in said
    for select in tree.findall(".//select"):
        assert status.get("id") in select.get("aria-describedby").split()
    assert one(tree, ".//select[@aria-invalid='true']").get("aria-describedby").endswith(
        "enable-protocol-error"
    )
    assert "Public" in one(tree, ".//option[@value='one']").get("data-audience")
    assert expected in one(tree, f".//option[@value='{protocol}']").get("data-delivery")


async def test_pn_3_pn_10_listener_eligibility_counts_the_same_link(session, client):
    person, first = await _person(session, "owner")
    second = subscriptions.issue(session, await users.get_user(session, person), label="second")
    entry = await _node(session, "entry")
    leaf = await _node(session, "exit", owner=person)
    ordinary = await _transport(session, entry, "ordinary")
    near = await _transport(session, entry, "near", dedicated=True,
                            purpose=TransportPurpose.RELAY_ENTRY)
    far = await _transport(session, leaf, "far", dedicated=True,
                           purpose=TransportPurpose.RELAY_LEAF, peer_node_transport_id=near.id)
    near.peer_node_transport_id = far.id
    listener = await _transport(session, entry, "bound", dedicated=True, bound_hop_id=near.id)
    await access.set_link_scope(session, person, first, node_ids=[entry])
    await access.set_link_scope(session, person, second.id, node_ids=[leaf])
    excluded, _ = await _person(session, "excluded")
    other = await _node(session, "other")
    await access.set_user_scope(session, excluded, all_public=False, public_ids=[other])
    choices = await listener_effects.placements(session)
    assert "1 eligible link" in choices[entry].audience
    assert "1 eligible link" in (await console.offer_row(session, ordinary.id)).standing
    assert "0 eligible links" in (await console.offer_row(session, listener.id)).standing
    await access.set_link_scope(session, person, first, node_ids=None)
    await session.commit()
    for path in (f"nodes/{entry}/transports", f"transports/{listener.id}/withdraw",
                 f"transports/{listener.id}/remove", f"keys/{listener.id}/rotate",
                 f"keys/{listener.id}/params"):
        reply = await client.get(f"/panel/{path}")
        assert reply.status_code == 200
        said = text_of(dom(reply.text))
        assert "same link" in said and "private exit" in said and "1 eligible link" in said
        assert "every user" not in said
    listener.enabled = False
    await session.flush()
    restoring = await listener_effects.listeners(session, withdrawn_only=True)
    assert set(restoring) == {listener.id}
    assert "1 eligible link" in restoring[listener.id].description
    assert "Withdrawn" in restoring[listener.id].change
    far.peer_node_transport_id = None
    await session.flush()
    broken = (await console.offer_row(session, listener.id)).standing
    assert "incomplete" in broken and "No links" in broken

    listener.enabled = True
    far.peer_node_transport_id = near.id
    near.transport_name = far.transport_name = "vless-reality"
    await session.flush()
    missing_identity = (await console.offer_row(session, listener.id)).standing
    assert "incomplete" in missing_identity and "No links" in missing_identity
