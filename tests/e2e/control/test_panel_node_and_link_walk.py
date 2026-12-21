"""PM-7 and scoped links through the deployed operator panel.

WHAT: Register draft nodes, then hand off an existing and a narrower link.
WHY: A working API alone cannot prove the signed form or copy controls work.
HOW: Follow rendered HTMX actions and verify the copy sources against the
     authenticated inventory. These stand-only records have no SSH key or
     listeners, so granting access never requires contacting a host.
"""

import uuid
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.control._panel_dom import dom, one, text_of

from .test_the_owner_issues_and_revokes_access import OPERATOR

HX = {"HX-Request": "true", "HX-Target": "dialog-slot"}


async def open_dialog(client, page, label):
    action = one(page, ".//button[@hx-get]", label=label)
    assert "disabled" not in action.attrib
    response = await client.get(action.attrib["hx-get"], headers=HX)
    assert response.status_code == 200
    return one(dom(response.text), ".//*[@role='dialog']")


def hidden(form, name):
    return one(form, f".//input[@type='hidden'][@name='{name}']").attrib["value"]


async def register(client, name):
    nodes = await client.get("/panel/nodes")
    assert nodes.status_code == 200
    dialog = await open_dialog(client, dom(nodes.text), "connect node")
    form = one(dialog, ".//form")
    one(form, ".//button[@type='submit']/span", label="check connection")
    one(form, ".//*[@id='node-review']")
    fields = {"name": name, "address": f"{name}.test", "location_label": "West"}
    for field in fields:
        one(form, f".//input[@name='{field}'][@required]")
    for field, value in (("role", "Leaf"), ("visibility", "public")):
        choice = one(form, f".//select[@name='{field}']")
        if "disabled" not in choice.attrib:
            fields[field] = one(choice, f"option[@value='{value}']").attrib["value"]
    fields["stage"] = hidden(form, "stage")
    checked = await client.post(form.attrib["hx-post"], data=fields, headers=HX)
    assert checked.status_code == 200 and checked.headers["HX-Retarget"] == "#node-review"
    review = dom(checked.text)
    assert "SSH not checked" in text_of(review)
    one(review, ".//strong", label=name)
    confirm = one(review, ".//button[@hx-post]", label="register node")
    fields["review"] = hidden(review, "review")
    saved = await client.post(confirm.attrib["hx-post"], data=fields, headers=HX)
    assert saved.status_code == 200
    profile = await client.get(saved.headers["HX-Redirect"])
    assert profile.status_code == 200
    page = dom(profile.text)
    detail = one(page, ".//*[@id='fleet-detail']")
    one(detail, ".//h3", label=name)
    assert "out of service" in text_of(detail)
    node_id = one(page, ".//*[@id='fleet-selection']").attrib["value"].removeprefix("node-")
    assert saved.headers["HX-Redirect"] == f"/panel/nodes/{node_id}/profile"
    enable = one(detail, ".//button", label="enable transport")
    assert enable.get("hx-get") == f"/panel/transports/new?node_id={node_id}"
    return node_id


async def check_copy_sources(client, user_id, first_id, original, narrowed):
    # Never include credentials in a pytest comparison, request path or message.
    __tracebackhide__ = True
    inventory = await client.get(f"/api/users/{user_id}/links")
    assert inventory.status_code == 200
    links = {item["id"]: item["url"] for item in inventory.json()}
    assert len(links) == 2 and first_id in links
    first = links.pop(first_id)
    second = next(iter(links.values()))
    if not first or not second or first == second:
        pytest.fail("Expected two distinct issued links", pytrace=False)
    for dialog, expected in ((original, first), (narrowed, second)):
        button = one(dialog, ".//button[@data-copy-from]", label="copy link")
        assert "disabled" not in button.attrib
        box = one(dialog, ".//*[@role='textbox'][@aria-readonly='true']")
        if button.get("data-copy-from") != box.get("id") or text_of(box) != expected:
            pytest.fail("Copy control did not select the issued link", pytrace=False)


async def test_register_nodes_and_copy_a_scoped_users_links(client):
    assert (await client.post("/panel/login", data=OPERATOR)).status_code == 303
    suffix = uuid.uuid4().hex[:8]
    names = [f"{prefix}-{suffix}" for prefix in ("north", "south", "west")]
    ids = [await register(client, name) for name in names]
    # Link picks require serving nodes. Leave one eligible public node outside
    # the user's grant even when this test runs on a freshly booted stand.
    active = []
    try:
        for node in ids:
            state = await client.post(f"/api/nodes/{node}/state", json={"state": "active"})
            assert state.status_code == 200
            active.append(node)
        users = await client.get("/panel/users")
        assert users.status_code == 200
        dialog = await open_dialog(client, dom(users.text), "add user")
        form = one(dialog, ".//form[@hx-post='/panel/users/new']")
        one(form, ".//button[@type='submit']", label="save user")
        name = one(form, ".//input[@name='name']")
        one(form, f".//label[@for='{name.get('id')}']", label="Name")
        assert "maxlength" not in name.attrib
        hint = one(form, ".//*[@id='access-name-hint']")
        assert name.get("aria-describedby") == hint.get("id")
        assert "1 to 48 characters" in text_of(hint)
        one(form, ".//input[@name='allPublic'][@checked]")
        options = one(form, ".//fieldset[@id='individualPublic']")
        for node in ids:
            one(options, f".//input[@name='public_ids'][@value='{node}']")
        data = {"csrf_token": hidden(form, "csrf_token"), "public_ids": ids[:2]}
        long_name = "n" * 49
        refused = await client.post(form.attrib["hx-post"], headers=HX,
                                    data={**data, "name": long_name})
        assert refused.status_code == 422
        retry = one(dom(refused.text), ".//form[@hx-post='/panel/users/new']")
        invalid = one(retry, ".//input[@name='name'][@aria-invalid='true']")
        assert invalid.get("value") == long_name
        error = one(retry, ".//*[@id='access-name-error']")
        assert hint.get("id") in invalid.attrib["aria-describedby"].split()
        assert error.get("id") in invalid.attrib["aria-describedby"].split()
        assert "1 to 48 characters" in text_of(error)
        picks = retry.findall(".//input[@name='public_ids'][@checked]")
        assert {box.get("value") for box in picks} == set(ids[:2])
        data.update(name=f"walk-{suffix}", csrf_token=hidden(retry, "csrf_token"))
        saved = await client.post(retry.attrib["hx-post"], headers=HX, data=data)
        assert saved.status_code == 200
        manage = one(dom(saved.text), ".//*[@role='dialog']")
        assert not manage.findall(".//*[@data-copy-from]")
        if "/sub/" in saved.text:
            pytest.fail("User management exposed a bearer link", pytrace=False)
        action = one(manage, ".//button", label="open link")
        target = urlsplit(action.attrib["hx-get"])
        user_id = target.path.split("/")[-2]
        first_id, = parse_qs(target.query)["link_id"]
        original = await open_dialog(client, manage, "open link")
        one(original, ".//small", label=f"Currently included · {names[0]}, {names[1]}")
        manage = await open_dialog(client, original, "manage links")
        new = await open_dialog(client, manage, "add link")
        form = one(new, ".//form")
        pick = one(form, ".//input[@name='scope'][@value='pick']")
        options = form.findall(".//fieldset[@data-node-picks]//input[@name='node']")
        assert {box.get("value") for box in options} == set(ids[:2])
        one(form, ".//button[@type='submit']", label="create link")
        created = await client.post(form.attrib["hx-post"], headers=HX, data={
            "csrf_token": hidden(form, "csrf_token"), "scope": pick.get("value"), "node": ids[1],
        })
        assert created.status_code == 200
        narrowed = one(dom(created.text), ".//*[@role='dialog']")
        one(narrowed, ".//small", label=f"Currently included · {names[1]}")
        await check_copy_sources(client, user_id, first_id, original, narrowed)
    finally:
        for node in active:
            state = await client.post(f"/api/nodes/{node}/state", json={"state": "draft"})
            assert state.status_code == 200
