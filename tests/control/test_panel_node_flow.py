"""PM-1 and PM-7. Exercise the operator forms with no external SSH traffic.

The review must keep the private key in the browser's original field. Submit
the same fields twice and vary them to exercise stale confirmation.
"""

import asyncio
import html
import re

import pytest
from sqlalchemy import select

from control.app.models import Credential, Node
from control.app.panel.routes import TEMPLATES, _node_form

from ._panel_dom import dom, one, text_of

FORM = {"name": "west", "location_label": "Lake District", "address": "west.test",
        "country": "gb", "provider": "Cloud & Co"}


def test_pm7_connect_form_offers_check_before_creation():
    body = TEMPLATES.get_template("panel/add_node_dialog.html").render(**_node_form())
    assert "check connection" in body and 'name="country"' in body
    assert 'id="node-review"' in body and 'name="ssh_private_key"' in body


async def test_pm7_review_confirm_and_edit(client, anonymous, session):
    url = "/panel/nodes"
    for path in (url + "/confirm", url + "/gone/edit"):
        assert (await anonymous.post(path, data=FORM)).status_code == 303
    checked = await client.post(url, data={**FORM, "stage": "check"})
    assert checked.headers["HX-Retarget"] == "#node-review"
    assert "SSH not checked" in checked.text and "Cloud &amp; Co" in checked.text
    assert not await session.scalar(select(Node.id))
    ticket = re.search(r'name="review" value="([^"]+)"', checked.text)[1]
    data = {**FORM, "review": ticket}
    changed = await client.post(url + "/confirm", data={**data, "address": "other.test"})
    assert changed.status_code == 422 and not await session.scalar(select(Node.id))
    response = await client.post(url + "/confirm", data=data)
    profile = response.headers["HX-Redirect"]
    page = (await client.get(profile)).text
    assert "Lake District" in page and 'data-country="GB"' in page and "out of service" in page
    assert "show on map" in page and "enable transport" in page
    edit = profile.removesuffix("profile") + "edit"
    editor = (await client.get(edit)).text
    assert 'role="dialog"' in editor
    version = re.search(r'name="version" value="([^"]+)"', editor)[1]
    fields = {"version": version, "name": "far", "country": "fr",
              "provider": "<host>", "location_label": "Paris"}
    for bad in ({"country": "X1"}, {"country": "ZZ"}, {"provider": "x"*61}, {"name": "\0"}):
        assert (await client.post(edit, data={**fields, **bad})).status_code == 422
    saved = await client.post(edit, data=fields)
    assert "nodes-changed" in saved.headers["HX-Trigger"]
    assert (await client.post(edit, data={**fields, "name": "stale"})).status_code == 422
    node = await session.scalar(select(Node))
    assert (node.name, node.country, node.provider, node.location_label) == (
        "far", "FR", "<host>", "Paris")
    for path in (profile, "/panel/?inspect=node-" + node.id):
        body = (await client.get(path)).text
        assert "&lt;host&gt;" in body and "Paris" in body and 'data-country="FR"' in body
    assert "Fleet · 1" in (await client.get(url)).text
    assert (await client.get(url + "/gone/profile")).status_code == 404


@pytest.mark.parametrize(("label", "code"), [("Paris", ""), ("FR", "FR"), ("North", "")])
async def test_pm1_legacy_labels_remain_locations(client, label, code):
    added = await client.post("/api/nodes", json={"name": "one", "location_label": label,
                                                  "address": "example.test"})
    profile = (await client.get(f"/panel/nodes/{added.json()['id']}/profile")).text
    assert f"<dt>Location</dt><dd>{label}</dd>" in profile
    assert f'data-country="{code}"' in profile


async def test_pm7_ssh_review_pins_the_checked_host_and_rejects_changes(monkeypatch):
    """Use only the SSH context manager double, including on refusal."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from control.app.api.schemas import NodeCreate
    from control.app.errors import DomainError
    from control.app.services import node_registration
    from edge.bootstrap import NodeUnreachable

    from .conftest import GENERATED_SSH_KEY, TEST_SECRET_KEY

    session = AsyncMock()
    session.scalars.return_value = []
    settings = SimpleNamespace(secret_key=TEST_SECRET_KEY, node_connect_timeout=1,
                               node_ssh_timeout=1)
    connection = MagicMock()
    monkeypatch.setattr(node_registration, "NodeConnection", connection)
    payload = NodeCreate(**FORM)
    ticket = await node_registration.check(session, payload, settings)
    assert node_registration.confirmed_pin(payload, ticket, settings) is None
    connection.assert_not_called()
    payload.ssh_private_key = GENERATED_SSH_KEY
    with pytest.raises(DomainError, match="details changed"):
        node_registration.confirmed_pin(payload, ticket, settings)
    login = connection.return_value.__aenter__
    login.side_effect = NodeUnreachable("sensitive diagnostic")
    with pytest.raises(DomainError, match="SSH check failed") as refused:
        await node_registration.check(session, payload, settings)
    assert "sensitive" not in refused.value.message
    login.side_effect = None
    login.return_value.learned_host_key = "checked identity"
    ticket = await node_registration.check(session, payload, settings)
    assert node_registration.confirmed_pin(payload, ticket, settings) == "checked identity"
    with pytest.raises(DomainError, match="review expired"):
        node_registration.confirmed_pin(payload, "invalid", settings)
    session.commit.assert_not_called()


def test_connect_node_field_order():
    """PM-7: collect role and access before checking a host."""
    body = TEMPLATES.get_template("panel/add_node_dialog.html").render(**_node_form())
    fields = re.findall(r'<label for="[^"]+">([^<]+)</label>', body)
    assert fields[:8] == [
        "Node name", "Host address", "Provider", "Country code", "Location",
        "Role", "Access", "Available to",
    ]
    assert 'name="service"' not in body


def hidden(body, name):
    return re.search(rf'name="{name}" value="([^"]+)"', body)[1]


async def test_declared_entry_can_be_configured_before_the_first_hop(client, session):
    """PM-7: registration binds access and role, then opens the real node controls."""
    user = (await client.post("/api/users", json={"nickname": "Jules"})).json()
    data = {**FORM, "role": "Entry", "visibility": "private", "owner": user["id"]}
    url = "/panel/nodes"
    review = await client.post(url, data={**data, "stage": "check"})
    assert all(value in review.text for value in ("Entry", "Private", "Jules"))
    data["review"] = hidden(review.text, "review")
    for changed in ({"role": "Leaf"}, {"visibility": "public"}, {"owner": "gone"}):
        refused = await client.post(url + "/confirm", data={**data, **changed})
        assert refused.status_code == 422
        assert not await session.scalar(select(Node.id))
    profile = (await client.post(url + "/confirm", data=data)).headers["HX-Redirect"]
    node = await session.scalar(select(Node))
    assert node.owner_user_id == user["id"] and node.declared_role == "Entry"
    assert profile == f"{url}/{node.id}/profile"
    page = (await client.get(profile)).text
    assert "<dt>Primary user</dt><dd>Jules</dd>" in page
    assert "<dt>Access granted</dt><dd>Jules</dd>" in page
    assert "show on map" in page and "connect hop" in page and "out of service" in page
    map_page = (await client.get(f"/panel/?inspect=node-{node.id}")).text
    overview = dom(map_page)
    drawing = one(overview, ".//svg[@id='map']")
    hover = one(overview, f".//template[@id='tip-node-{node.id}']")
    for region in (drawing, hover, one(overview, ".//aside[@id='deviceTip']")):
        assert "Jules" not in text_of(region)
        assert all("Jules" not in value for item in region.iter() for value in item.attrib.values())
    detail = one(overview, ".//*[@id='fleet-detail']")
    owner = one(detail, ".//div[dt='Primary user']/dd")
    assert text_of(owner) == "Jules"
    granted = one(detail, ".//div[dt='Access granted']/dd")
    assert text_of(granted) == "Jules"
    # The optional administrative user list may also name the user.
    admin = overview.findall(".//details[summary='Users and nodes']//td")
    assert all(item in (owner, granted, *admin)
               for item in overview.iter() if "Jules" in (item.text or ""))
    assert f'data-node="node-{node.id}" data-entry="true"' in map_page
    assert f'data-connect="node-{node.id}"' in map_page
    assert f'hx-get="/panel/hops/new?entry_node_id={node.id}"' in map_page
    transports = f"{url}/{node.id}/transports"
    assert f'hx-get="{transports}"' in page and f'hx-get="{transports}"' in map_page
    assert "Transports on west" in (await client.get(transports)).text
    enabled = await client.post(transports, headers={"HX-Request": "true"}, data={
        "transport_name": "vless-reality", "vless-reality-port": "8443",
        "vless-reality-decoy_host": "www.example.com",
        "vless-reality-server_names": "www.example.com",
    })
    assert "nodes-changed" in enabled.headers["HX-Trigger"]
    refreshed = (await client.get(profile)).text
    assert "TCP 8443" in refreshed and "0 of 1 enabled transports applied" in refreshed
    assert "out of service" in refreshed and f'hx-post="{url}/{node.id}/apply"' in refreshed


async def test_node_editor_confirms_service_and_access(client, session, reality_params):
    """PM-1: changing either setting requires a fresh confirmation for that node."""
    user = (await client.post("/api/users", json={"nickname": "Jules"})).json()
    node_id = (await client.post("/api/nodes", json=FORM)).json()["id"]
    guest = (await client.post("/api/users", json={"nickname": "Taylor"})).json()
    enabled = await client.post(f"/api/nodes/{node_id}/transports", json={
        "transport_name": "vless-reality", "params": reality_params,
    })
    assert enabled.status_code == 201
    url = f"/panel/nodes/{node_id}/edit"
    for change, state, owner in (
        ({"visibility": "private", "owner": user["id"]}, "draft", user["id"]),
        ({"service": "in"}, "active", user["id"]),
        ({"visibility": "public"}, "active", None),
        ({"service": "out"}, "draft", None),
    ):
        editor = (await client.get(url)).text
        labels = re.findall(r'<label for="[^"]+">([^<]+)</label>', editor)
        assert labels == ["Node name", "Host address", "Provider", "Country code", "Location",
                          "Role", "Access", "Available to", "Service"]
        data = {"version": hidden(editor, "version"), **change}
        review = await client.post(url, data=data)
        assert "confirm changes" in review.text
        assert "HX-Trigger" not in review.headers
        data = {key: html.unescape(value) for key, value in re.findall(
            r'<input type="hidden" name="([^"]+)" value="([^"]*)"', review.text
        )}
        assert data["confirmation"]
        saved = await client.post(url, data=data)
        assert "nodes-changed" in saved.headers["HX-Trigger"]
        assert (await session.execute(select(Node.state, Node.owner_user_id))).one() == (
            state, owner
        )
        assert (await session.execute(select(Node.name, Node.location_label, Node.country,
                                             Node.provider))).one() == (
            "west", "Lake District", "GB", "Cloud & Co"
        )
        if state == "active":
            recipients = set(await session.scalars(select(Credential.user_id)))
            assert recipients == ({owner} if owner else {user["id"], guest["id"]})
        assert (await client.post(url, data=data)).status_code == 422


async def test_only_a_fresh_draft_can_change_its_ssh_destination(client, session):
    """PM-7: confirm a draft correction and refuse redirects after first trust."""
    node_id = (await client.post("/api/nodes", json=FORM)).json()["id"]
    url = f"/panel/nodes/{node_id}/edit"
    data = {**FORM, "version": hidden((await client.get(url)).text, "version")}
    assert (await client.post(url, data={**data, "address": "bad host"})).status_code == 422
    data["address"] = "new.test"
    review = await client.post(url, data=data)
    data["confirmation"] = hidden(review.text, "confirmation")
    changed = await client.post(url, data={**data, "address": "other.test"})
    assert changed.status_code == 422
    assert "nodes-changed" in (await client.post(url, data=data)).headers["HX-Trigger"]
    node = await session.get(Node, node_id)
    assert node.ssh_host == node.address == "new.test"
    node.ssh_host_key = "known host"
    await session.commit()
    editor = (await client.get(url)).text
    assert "verify the SSH identity" in editor
    refused = await client.post(url, data={**FORM, "version": hidden(editor, "version")})
    assert refused.status_code == 422
    await session.refresh(node)
    assert node.ssh_host == node.address == "new.test" and node.ssh_host_key == "known host"


async def test_partial_node_details_preserve_omissions_and_clear_explicit_blanks(client, session):
    """PM-1: changing just the role keeps labels, and clearing one leaves the rest."""
    node_id = (await client.post("/api/nodes", json=FORM)).json()["id"]
    url = f"/panel/nodes/{node_id}/edit"
    for fields, country, provider in (
        ({"role": "Entry"}, "GB", "Cloud & Co"),
        ({"provider": "  "}, "GB", None),
        ({"country": ""}, None, None),
    ):
        version = hidden((await client.get(url)).text, "version")
        saved = await client.post(url, data={"version": version, **fields})
        assert "nodes-changed" in saved.headers["HX-Trigger"]
        assert (await session.execute(select(
            Node.name, Node.location_label, Node.declared_role, Node.country, Node.provider
        ))).one() == ("west", "Lake District", "Entry", country, provider)


async def change_address(client, node_id, address):
    url = f"/panel/nodes/{node_id}/edit"
    data = {"address": address, "version": hidden((await client.get(url)).text, "version")}
    review = await client.post(url, data=data)
    data["confirmation"] = hidden(review.text, "confirmation")
    assert "nodes-changed" in (await client.post(url, data=data)).headers["HX-Trigger"]


@pytest.mark.parametrize("host", ["west.test", "admin.test", None])
async def test_explicit_ssh_host_stays_fixed_even_when_addresses_coincide(client, session, host):
    """PM-7: registration and relocation can explicitly name the current public address."""
    data = {**FORM, "ssh_host": host or "", "stage": "check"}
    review = await client.post("/panel/nodes", data=data)
    data["review"] = hidden(review.text, "review")
    saved = await client.post("/panel/nodes/confirm", data=data)
    node_id = saved.headers["HX-Redirect"].split("/")[-2]
    if host is None:
        host = FORM["address"]
        moved = await client.post(f"/api/nodes/{node_id}/relocate", json={
            "ssh_host": host, "ssh_user": "root", "ssh_port": 22,
        })
        assert moved.status_code == 200
    if host != FORM["address"]:
        await change_address(client, node_id, host)
    await change_address(client, node_id, "new.test")
    assert (await session.execute(select(Node.address, Node.ssh_host))).one() == ("new.test", host)


async def test_legacy_case_variants_remain_editable_with_fixed_ssh(client, session):
    """PM-7: older rows have no evidence that matching SSH destinations were defaults."""
    draft = Node(name="west", location_label="City", address="old.test", ssh_host="old.test")
    other = Node(name="WEST", location_label="Town", address="other.test", ssh_host="admin.test")
    session.add_all([draft, other])
    await session.commit()
    await change_address(client, draft.id, "new.test")
    await session.refresh(draft)
    assert (draft.name, draft.address, draft.ssh_host) == ("west", "new.test", "old.test")
    url = f"/panel/nodes/{draft.id}/edit"
    data = {"name": "West", "version": hidden((await client.get(url)).text, "version")}
    refused = await client.post(url, data=data)
    assert refused.status_code == 422 and "already exists" in refused.text
    assert set(await session.scalars(select(Node.name))) == {"west", "WEST"}


async def test_key_dialog_rejects_stale_or_missing_review(client, session):
    """PM-7: the key stays unsaved after a destination change or a version-only change."""
    from .conftest import GENERATED_SSH_KEY

    node_id = (await client.post("/api/nodes", json=FORM)).json()["id"]
    url = f"/panel/nodes/{node_id}/ssh-key"
    dialog = (await client.get(url)).text
    assert "west.test" in dialog
    await change_address(client, node_id, "new.test")
    for ticket in (hidden(dialog, "review"), ""):
        refused = await client.post(url, data={"review": ticket,
                                               "ssh_private_key": GENERATED_SSH_KEY})
        assert refused.status_code == 422
        assert 'role="alert"' in refused.text and "changed" in refused.text
        assert "new.test" in refused.text
    current = hidden((await client.get(url)).text, "review")
    await change_address(client, node_id, "other.test")
    await change_address(client, node_id, "new.test")
    refused = await client.post(url, data={"review": current, "ssh_private_key": GENERATED_SSH_KEY})
    assert refused.status_code == 422 and "changed" in refused.text
    assert not await session.scalar(select(Node.ssh_private_key.is_not(None)))


@pytest.mark.parametrize("renaming", [False, True])
async def test_panel_name_claims_serialize_across_case_variants(client, session, renaming):
    """PM-7: at most one competing confirmation or rename can claim a free name."""
    url = "/panel/nodes"
    first = {**FORM, "stage": "check"}
    first["review"] = hidden((await client.post(url, data=first)).text, "review")
    if renaming:
        other = {**FORM, "name": "other", "address": "other.test"}
        node_id = (await client.post("/api/nodes", json=other)).json()["id"]
        target = f"{url}/{node_id}/edit"
        second = {"name": "WEST", "version": hidden((await client.get(target)).text, "version")}
    else:
        target = url + "/confirm"
        second = {**FORM, "stage": "check", "name": "WEST", "address": "other.test"}
        second["review"] = hidden((await client.post(url, data=second)).text, "review")
    results = await asyncio.gather(client.post(url + "/confirm", data=first),
                                   client.post(target, data=second))
    assert sorted(result.status_code for result in results) == [200, 422]
    assert "already exists" in next(r.text for r in results if r.status_code == 422)
    assert [n.casefold() for n in await session.scalars(select(Node.name))].count("west") == 1
    duplicate = await client.post(url, data={**FORM, "stage": "check", "name": "West"})
    assert duplicate.status_code == 422 and "already exists" in duplicate.text


@pytest.mark.parametrize(("stored", "submitted"), [
    ("west.test", "WEST.test."), ("2001:db8::1", "2001:0DB8:0:0::1"),
])
async def test_equivalent_addresses_fail_before_registration_review(stored, submitted):
    """PM-7: DNS spelling and IPv6 compression cannot disguise an existing host."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from control.app.errors import Conflict
    from control.app.services import node_registration

    session = AsyncMock()
    session.scalars.side_effect = [[], [stored]]
    payload = node_registration.Registration(**{**FORM, "address": submitted})
    with pytest.raises(Conflict, match="Enter a unique hostname or IP address"):
        await node_registration.check(session, payload, SimpleNamespace(secret_key="fixture"))


@pytest.mark.parametrize("editing", [False, True])
async def test_panel_address_claims_compete_at_confirmation(client, session, editing):
    """PM-7: registrations and draft moves recheck a previously free address."""
    url = "/panel/nodes"
    first = {**FORM, "stage": "check"}
    first["review"] = hidden((await client.post(url, data=first)).text, "review")
    other = {**FORM, "name": "east", "address": "WEST.test."}
    if editing:
        seed = {**other, "address": "east.test"}
        node_id = (await client.post("/api/nodes", json=seed)).json()["id"]
        target = f"{url}/{node_id}/edit"
        second = {"address": other["address"], "version": hidden(
            (await client.get(target)).text, "version"
        )}
        second["confirmation"] = hidden((await client.post(target, data=second)).text,
                                        "confirmation")
    else:
        target = url + "/confirm"
        second = {**other, "stage": "check"}
        second["review"] = hidden((await client.post(url, data=second)).text, "review")
    results = await asyncio.gather(client.post(url + "/confirm", data=first),
                                   client.post(target, data=second))
    assert sorted(result.status_code for result in results) == [200, 422]
    refusal = next(r for r in results if r.status_code == 422)
    error = one(dom(refusal.text), ".//*[@id='node-address-error']")
    assert text_of(error) == "Enter a unique hostname or IP address."
    addresses = await session.scalars(select(Node.address))
    assert sum(value.lower().rstrip(".") == "west.test" for value in addresses) == 1


async def test_panel_checks_moves_without_blocking_legacy_shared_hosts(client, session):
    """PM-7: a shared API host can be relabelled and moved away, but not claimed again."""
    for name in ("west", "east"):
        response = await client.post("/api/nodes", json={**FORM, "name": name})
        assert response.status_code == 201
    node_id = response.json()["id"]
    url = f"/panel/nodes/{node_id}/edit"
    version = hidden((await client.get(url)).text, "version")
    saved = await client.post(url, data={"version": version, "provider": "New"})
    assert "nodes-changed" in saved.headers["HX-Trigger"]
    await change_address(client, node_id, "east.test")
    await change_address(client, node_id, "EAST.test.")
    version = hidden((await client.get(url)).text, "version")
    for path, data in (
        (url, {"version": version, "address": "WEST.test."}),
        ("/panel/nodes", {**FORM, "name": "third", "stage": "check"}),
        ("/panel/nodes", {**FORM, "name": "third"}),
    ):
        refused = await client.post(path, data=data)
        assert refused.status_code == 422
        one(dom(refused.text), ".//input[@name='address'][@aria-invalid='true']")
        one(dom(refused.text), ".//*[@id='node-address-error']")
    assert (await session.execute(select(Node.address, Node.provider)
                                  .where(Node.id == node_id))).one() == ("EAST.test.", "New")


async def test_key_review_locks_and_rechecks_the_destination_before_writing(monkeypatch):
    """PM-7: reject a changed destination even with an unchanged version, and vice versa."""
    import datetime
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from control.app.errors import DomainError
    from control.app.services import node_editor, nodes

    from .conftest import TEST_SECRET_KEY

    record = SimpleNamespace(
        id="one", name="west", address="west.test", updated_at=datetime.datetime.now(datetime.UTC),
        ssh_host="admin.test", ssh_port=22, ssh_user="operator", has_key=False,
    )
    settings = SimpleNamespace(secret_key=TEST_SECRET_KEY)
    session = AsyncMock()
    session.execute.return_value = MagicMock()
    session.execute.return_value.one_or_none.return_value = record
    write = AsyncMock()
    monkeypatch.setattr(nodes, "set_ssh_key", write)
    form = await node_editor.ssh_key_form(session, record.id, settings)
    body = TEMPLATES.get_template("panel/node_ssh_key_dialog.html").render(**form)
    assert "admin.test" in body and "operator" in body
    review = hidden(body, "review")
    for field, value in (("ssh_host", "other.test"), ("ssh_port", 2222), ("ssh_user", "other"),
                         ("updated_at", record.updated_at + datetime.timedelta(seconds=1))):
        original = getattr(record, field)
        setattr(record, field, value)
        with pytest.raises(DomainError, match="changed"):
            await node_editor.replace_ssh_key(session, record.id, settings, review, "unused")
        assert "FOR UPDATE" in str(session.execute.call_args.args[0])
        write.assert_not_called()
        setattr(record, field, original)
    await node_editor.replace_ssh_key(session, record.id, settings, review, "unused")
    write.assert_awaited_once_with(session, node_id=record.id, ssh_private_key="unused")
