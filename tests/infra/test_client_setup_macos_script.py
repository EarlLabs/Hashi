"""The macOS client setup script — run, not read.

WHAT: runs ``scripts/client-setup-macos.sh`` in its two modes that change nothing on the
      machine (``--print-runner`` and ``--bundle``), then runs the runner it would install
      in its one mode that needs neither macOS nor sing-box (``--config-from``), and checks
      the sing-box config that comes out.
WHY:  installing needs a Mac with Happ on it, which CI is not; but everything the runner
      decides — which routes go into the auto group, which hosts bypass the tunnel, which
      suffixes go direct — is decided in ``build_config``, and that runs anywhere bash,
      base64 and sed do. A test that only read the source would miss the one thing that
      matters: whether the JSON sing-box receives says what the header promises.

      Every address below is a reserved test name (``.invalid``, TEST-NET-3), because the
      repository holds no fleet address — CLAUDE.md's hard rule.
HOW:  each scenario runs the script with no TTY and closed stdin, in a temporary HOME.
"""

import base64
import json
import os
import pathlib
import re
import stat
import subprocess

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "client-setup-macos.sh"

SUBSCRIPTION = "https://sub.example.invalid/sub/TOKEN-for-tests-only"

# Three routes as the delivery endpoint writes them: two on one entry host (two ports), one
# on a leaf registered by IP. The fragment is the node's display name.
ROUTES = [
    "vless://11111111-1111-1111-1111-111111111111@entry.example.invalid:8443"
    "?encryption=none&flow=xtls-rprx-vision&security=reality&type=tcp"
    "&sni=decoy-a.invalid&fp=chrome&pbk=PUBKEYAAAA&sid=ab12#Somewhere%20%C2%B7%20entry-one",
    "vless://11111111-1111-1111-1111-111111111111@203.0.113.7:443"
    "?encryption=none&flow=xtls-rprx-vision&security=reality&type=tcp"
    "&sni=decoy-b.invalid&fp=firefox&pbk=PUBKEYBBBB&sid=cd34#Elsewhere%20%C2%B7%20leaf-two",
    "vless://11111111-1111-1111-1111-111111111111@entry.example.invalid:49443"
    "?encryption=none&flow=xtls-rprx-vision&security=reality&type=tcp"
    "&sni=decoy-c.invalid&fp=chrome&pbk=PUBKEYCCCC&sid=ef56#Somewhere%20%C2%B7%20entry-one",
]


def run(
    *args: str, script: pathlib.Path = SCRIPT, home: pathlib.Path
) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(script), *args],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=REPO,
        stdin=subprocess.DEVNULL,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home)},
    )


def runner_text(tmp_path: pathlib.Path, *extra: str) -> str:
    result = run("--subscription", SUBSCRIPTION, *extra, "--print-runner", home=tmp_path)
    assert result.returncode == 0, result.stderr
    return result.stdout


def config_run(
    tmp_path: pathlib.Path, *pick: str, mode: str = "--config-from"
) -> subprocess.CompletedProcess:
    """The runner's ``--config-from`` (or ``--xray-from``) over ``ROUTES``, with ``pick`` args."""
    runner = tmp_path / "hashi-vpn.sh"
    runner.write_text(runner_text(tmp_path))
    sub = tmp_path / "subscription.b64"
    sub.write_text(base64.b64encode("\n".join(ROUTES).encode()).decode())
    return subprocess.run(
        ["bash", str(runner), mode, str(sub), *pick],
        capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
    )


def xray_config(tmp_path: pathlib.Path) -> dict:
    result = config_run(tmp_path, mode="--xray-from")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def built_config(tmp_path: pathlib.Path, *extra: str) -> dict:
    """The config the installed runner would hand sing-box for ``ROUTES``."""
    runner = tmp_path / "hashi-vpn.sh"
    runner.write_text(runner_text(tmp_path, *extra))
    sub = tmp_path / "subscription.b64"
    # Unpadded, as the endpoint may serve it: the runner pads it itself.
    sub.write_text(base64.b64encode("\n".join(ROUTES).encode()).decode().rstrip("="))
    result = subprocess.run(
        ["bash", str(runner), "--config-from", str(sub)],
        capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def rules_with(config: dict, section: str, key: str) -> list[dict]:
    return [rule for rule in config[section]["rules"] if key in rule]


def test_the_script_exists_and_is_executable() -> None:
    assert SCRIPT.is_file()
    assert SCRIPT.stat().st_mode & stat.S_IXUSR


def test_it_fails_the_whole_run_on_any_error() -> None:
    assert re.search(r"^set -euo pipefail$", SCRIPT.read_text(), re.M)


def test_the_repository_copy_holds_no_subscription_and_no_country() -> None:
    """A bundle fills these two lines; the committed file must leave both empty."""
    text = SCRIPT.read_text()
    assert re.search(r'^BUNDLED_SUBSCRIPTION=""$', text, re.M)
    assert re.search(r'^BUNDLED_DIRECT_SUFFIXES=""$', text, re.M)


def test_an_unknown_argument_exits_two(tmp_path) -> None:
    assert run("--frobnicate", home=tmp_path).returncode == 2


def test_the_subscription_is_never_defaulted(tmp_path) -> None:
    result = run("--print-runner", home=tmp_path)
    assert result.returncode == 1
    assert "--subscription" in result.stderr


@pytest.mark.parametrize("bad", ["http://sub.example.invalid/sub/x", "sub.example.invalid/sub/x",
                                 'https://sub.example.invalid/sub/x"y'])
def test_a_malformed_subscription_is_refused(tmp_path, bad: str) -> None:
    assert run("--subscription", bad, "--print-runner", home=tmp_path).returncode == 1


@pytest.mark.parametrize("bad", ["RU", ".example", "exa mple", "ex/ample"])
def test_a_malformed_direct_suffix_is_refused(tmp_path, bad: str) -> None:
    result = run(
        "--subscription", SUBSCRIPTION, "--direct-suffix", bad, "--print-runner", home=tmp_path
    )
    assert result.returncode == 1


def test_the_runner_carries_the_subscription_and_no_placeholder(tmp_path) -> None:
    text = runner_text(tmp_path)
    assert f'SUB_URL="{SUBSCRIPTION}"' in text
    assert "__SUBSCRIPTION__" not in text and "__DIRECT_SUFFIXES__" not in text


def test_every_route_in_the_subscription_goes_into_the_auto_group(tmp_path) -> None:
    config = built_config(tmp_path)
    auto = next(o for o in config["outbounds"] if o["tag"] == "auto")
    assert auto["type"] == "urltest"
    assert auto["outbounds"] == ["entry-one:8443", "leaf-two:443", "entry-one:49443"]


def test_traffic_and_dns_leave_through_the_pick_selector_defaulting_to_auto(tmp_path) -> None:
    config = built_config(tmp_path)
    pick = next(o for o in config["outbounds"] if o["tag"] == "pick")
    assert pick["type"] == "selector"
    assert pick["outbounds"] == ["auto", "entry-one:8443", "leaf-two:443", "entry-one:49443"]
    assert pick["default"] == "auto"
    assert config["route"]["final"] == "pick"
    remote = next(s for s in config["dns"]["servers"] if s["tag"] == "remote")
    assert remote["detour"] == "pick"


@pytest.mark.parametrize(
    ("asked", "pinned"),
    [
        ("leaf-two", "leaf-two:443"),
        ("49443", "entry-one:49443"),
        ("entry-one:8443", "entry-one:8443"),
    ],
)
def test_a_route_named_by_a_unique_part_is_pinned(tmp_path, asked: str, pinned: str) -> None:
    result = config_run(tmp_path, asked)
    assert result.returncode == 0, result.stderr
    pick = next(o for o in json.loads(result.stdout)["outbounds"] if o["tag"] == "pick")
    assert pick["default"] == pinned


def test_an_unknown_option_is_refused(tmp_path) -> None:
    assert config_run(tmp_path, "--bogus").returncode == 2


@pytest.mark.parametrize("asked", ["entry-one", "nowhere"])
def test_an_ambiguous_or_unknown_route_is_refused_with_the_list(tmp_path, asked: str) -> None:
    result = config_run(tmp_path, asked)
    assert result.returncode == 2
    assert result.stdout == ""
    assert "entry-one:8443, leaf-two:443, entry-one:49443" in result.stderr


def test_each_route_keeps_its_own_server_and_disguise_in_xray(tmp_path) -> None:
    config = xray_config(tmp_path)
    leaf = next(o for o in config["outbounds"] if o["tag"] == "out-1")
    assert leaf["protocol"] == "vless"
    (server,) = leaf["settings"]["vnext"]
    assert (server["address"], server["port"]) == ("203.0.113.7", 443)
    assert server["users"][0]["flow"] == "xtls-rprx-vision"
    assert leaf["streamSettings"]["realitySettings"] == {
        "serverName": "decoy-b.invalid", "fingerprint": "firefox",
        "publicKey": "PUBKEYBBBB", "shortId": "cd34",
    }


def test_each_sing_box_route_is_a_socks_hop_to_its_own_xray_port(tmp_path) -> None:
    config = built_config(tmp_path)
    xray = xray_config(tmp_path)
    hops = {o["tag"]: o for o in config["outbounds"] if o["type"] == "socks"}
    assert list(hops) == ["entry-one:8443", "leaf-two:443", "entry-one:49443"]
    ports = [o["server_port"] for o in hops.values()]
    assert len(set(ports)) == 3 and all(o["server"] == "127.0.0.1" for o in hops.values())
    # Each hop lands on the Xray inbound routed to the outbound for the same route.
    inbound_port = {i["tag"]: i["port"] for i in xray["inbounds"]}
    for rule in xray["routing"]["rules"]:
        (inbound,) = rule["inboundTag"]
        n = int(rule["outboundTag"].removeprefix("out-"))
        assert inbound_port[inbound] == ports[n]
    assert all(i["listen"] == "127.0.0.1" for i in xray["inbounds"])


def test_xray_never_logs_who_reached_what(tmp_path) -> None:
    assert xray_config(tmp_path)["log"]["access"] == "none"


def test_xrays_own_sockets_go_straight_out_before_anything_else(tmp_path) -> None:
    rules = built_config(tmp_path)["route"]["rules"]
    assert rules[0] == {"action": "sniff"}
    assert rules[1]["outbound"] == "direct"
    assert rules[1]["process_path"][0].endswith("/core/xray")


def test_sing_box_mode_speaks_vless_itself(tmp_path) -> None:
    result = config_run(tmp_path, "--sing-box")
    assert result.returncode == 0, result.stderr
    config = json.loads(result.stdout)
    assert not [o for o in config["outbounds"] if o["type"] == "socks"]
    assert not [r for r in config["route"]["rules"] if "process_path" in r]
    leaf = next(o for o in config["outbounds"] if o["tag"] == "leaf-two:443")
    assert (leaf["server"], leaf["server_port"]) == ("203.0.113.7", 443)
    assert leaf["flow"] == "xtls-rprx-vision"
    assert leaf["tls"]["server_name"] == "decoy-b.invalid"
    assert leaf["tls"]["utls"]["fingerprint"] == "firefox"
    assert leaf["tls"]["reality"] == {
        "enabled": True, "public_key": "PUBKEYBBBB", "short_id": "cd34"
    }


def test_hashis_own_hosts_bypass_the_tunnel(tmp_path) -> None:
    """The subscription host and every route host — each once, IPs as /32s."""
    config = built_config(tmp_path)
    (by_name,) = [r for r in rules_with(config, "route", "domain") if r["outbound"] == "direct"]
    assert by_name["domain"] == ["sub.example.invalid", "entry.example.invalid"]
    (by_ip,) = rules_with(config, "route", "ip_cidr")
    assert by_ip == {"ip_cidr": ["203.0.113.7/32"], "outbound": "direct"}
    (dns_by_name,) = rules_with(config, "dns", "domain")
    assert dns_by_name["server"] == "local"


def test_nothing_goes_direct_by_suffix_unless_asked(tmp_path) -> None:
    config = built_config(tmp_path)
    assert rules_with(config, "route", "domain_suffix") == []
    assert rules_with(config, "dns", "domain_suffix") == []


def test_direct_suffixes_reach_both_dns_and_routing(tmp_path) -> None:
    config = built_config(tmp_path, "--direct-suffix", "example", "--direct-suffix", "xn--example")
    (route,) = rules_with(config, "route", "domain_suffix")
    (dns,) = rules_with(config, "dns", "domain_suffix")
    assert route == {"domain_suffix": ["example", "xn--example"], "outbound": "direct"}
    assert dns == {"domain_suffix": ["example", "xn--example"], "server": "local"}


def test_a_bundle_is_private_and_runs_with_no_arguments(tmp_path) -> None:
    bundle = tmp_path / "setup-for-someone.sh"
    result = run(
        "--subscription", SUBSCRIPTION, "--direct-suffix", "example", "--bundle", str(bundle),
        home=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    assert stat.S_IMODE(bundle.stat().st_mode) == 0o600
    assert f'BUNDLED_SUBSCRIPTION="{SUBSCRIPTION}"' in bundle.read_text()
    printed = run("--print-runner", script=bundle, home=tmp_path)
    assert printed.returncode == 0, printed.stderr
    assert f'SUB_URL="{SUBSCRIPTION}"' in printed.stdout
    assert 'DIRECT_SUFFIXES="example"' in printed.stdout


def test_a_bundle_is_never_written_inside_the_repository(tmp_path) -> None:
    target = REPO / "scripts" / "bundle-that-must-not-exist.sh"
    result = run("--subscription", SUBSCRIPTION, "--bundle", str(target), home=tmp_path)
    assert result.returncode == 1
    assert not target.exists()


# --- XHTTP routes (M45.4) ---------------------------------------------------------------

# One XHTTP route on the entry's 443 beside one Reality route, as the delivery endpoint
# writes them after M45: the path is percent-encoded in the query, no `flow`.
XHTTP_ROUTES = [
    "vless://22222222-2222-2222-2222-222222222222@entry.example.invalid:443"
    "?encryption=none&security=reality&type=xhttp&sni=sub.example.invalid&fp=chrome"
    "&pbk=PUBKEYXXXX&sid=9a8b&path=%2FPATHsecret_for-tests&mode=auto"
    "#Somewhere%20%C2%B7%20entry-one",
    ROUTES[1],
]


def xhttp_run(tmp_path: pathlib.Path, *extra: str, mode: str) -> subprocess.CompletedProcess:
    runner = tmp_path / "hashi-vpn.sh"
    runner.write_text(runner_text(tmp_path))
    sub = tmp_path / "subscription.b64"
    sub.write_text(base64.b64encode("\n".join(XHTTP_ROUTES).encode()).decode())
    return subprocess.run(
        ["bash", str(runner), mode, str(sub), *extra],
        capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
    )


def test_an_xhttp_route_is_rendered_for_xray_with_its_path_and_mode(tmp_path) -> None:
    result = xhttp_run(tmp_path, mode="--xray-from")
    assert result.returncode == 0, result.stderr
    config = json.loads(result.stdout)
    entry = next(o for o in config["outbounds"] if o["tag"] == "out-0")
    (server,) = entry["settings"]["vnext"]
    assert (server["address"], server["port"]) == ("entry.example.invalid", 443)
    assert server["users"][0]["flow"] == ""
    stream = entry["streamSettings"]
    assert stream["network"] == "xhttp"
    assert stream["security"] == "reality"
    assert stream["realitySettings"] == {
        "serverName": "sub.example.invalid", "fingerprint": "chrome",
        "publicKey": "PUBKEYXXXX", "shortId": "9a8b",
    }
    assert stream["xhttpSettings"] == {"path": "/PATHsecret_for-tests", "mode": "auto"}
    # The Reality route beside it is untouched.
    leaf = next(o for o in config["outbounds"] if o["tag"] == "out-1")
    assert leaf["streamSettings"]["network"] == "tcp"
    assert "xhttpSettings" not in leaf["streamSettings"]


def test_both_routes_reach_the_auto_group_under_xray(tmp_path) -> None:
    result = xhttp_run(tmp_path, mode="--config-from")
    assert result.returncode == 0, result.stderr
    auto = next(o for o in json.loads(result.stdout)["outbounds"] if o["tag"] == "auto")
    # The XHTTP route's name carries its kind, so `vpnon xhttp` picks it.
    assert auto["outbounds"] == ["entry-one:443/xhttp", "leaf-two:443"]


def test_vpnon_xhttp_pins_the_xhttp_route(tmp_path) -> None:
    result = xhttp_run(tmp_path, "xhttp", mode="--config-from")
    assert result.returncode == 0, result.stderr
    pick = next(o for o in json.loads(result.stdout)["outbounds"] if o["tag"] == "pick")
    assert pick["default"] == "entry-one:443/xhttp"


def test_sing_box_mode_leaves_an_xhttp_route_out_and_says_so(tmp_path) -> None:
    result = xhttp_run(tmp_path, "--sing-box", mode="--config-from")
    assert result.returncode == 0, result.stderr
    assert "skipped entry-one:443/xhttp: XHTTP needs Xray" in result.stderr
    config = json.loads(result.stdout)
    auto = next(o for o in config["outbounds"] if o["tag"] == "auto")
    assert auto["outbounds"] == ["leaf-two:443"]


def test_a_subscription_of_only_xhttp_routes_is_refused_under_sing_box(tmp_path) -> None:
    runner = tmp_path / "hashi-vpn.sh"
    runner.write_text(runner_text(tmp_path))
    sub = tmp_path / "subscription.b64"
    sub.write_text(base64.b64encode(XHTTP_ROUTES[0].encode()).decode())
    result = subprocess.run(
        ["bash", str(runner), "--config-from", str(sub), "--sing-box"],
        capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
    )
    assert result.returncode != 0
    assert "no route this engine can speak" in result.stderr


@pytest.mark.parametrize("_rule", [None], ids=["PN-13"])
def test_subscription_stdin_keeps_invalid_link_out_of_diagnostics(tmp_path, _rule):
    """PN-13: receive a link on stdin without repeating it on failure."""
    result = subprocess.run(
        ["bash", str(SCRIPT), "--subscription-stdin", "--print-runner"],
        input="http://example.invalid/sub/synthetic-secret\n",
        capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)},
    )
    assert result.returncode == 1
    assert "https://" in result.stderr
    assert "synthetic-secret" not in result.stderr + result.stdout


def route_run(tmp_path, links, *args):
    runner = tmp_path / "runner"
    runner.write_text(runner_text(tmp_path))
    return subprocess.run(
        ["bash", str(runner), *args], input=base64.b64encode("\n".join(links).encode()).decode(),
        capture_output=True, timeout=10, text=True,
        env=dict(os.environ, HOME=str(tmp_path), HASHI_SUBSCRIPTION_STDIN="1"),
    )


def named_route(index, transport):
    uri, label = ROUTES[index].split("#")
    return f"{uri}&hashi_node=Node%20A&hashi_transport={transport}&hashi_via=#{label}"


@pytest.mark.parametrize("_rule", [None], ids=["PN-13"])
def test_list_routes_with_decoded_names(tmp_path, _rule):
    """PN-13: the list names each route once, including newly supplied entries."""
    result = route_run(tmp_path, [named_route(0, "vless-reality"), named_route(2, "extra")], "list")
    assert result.returncode == 0
    assert result.stdout.splitlines() == [
        "Node A | vless-reality | direct", "Node A | extra | direct"
    ]


@pytest.mark.parametrize("pick", ["Node", "Node A"], ids=["PN-14 unknown", "PN-14 ambiguous"])
def test_exact_selection_refuses_with_list(tmp_path, pick):
    """PN-14: ambiguous and partial node names both refuse with the complete list."""
    result = route_run(tmp_path, [named_route(0, "tcp"), named_route(2, "alternate")],
                       "connect", "--port", "51000", "--node", pick)
    assert result.returncode == 2
    assert "Node A | tcp | direct" in result.stderr
    assert "Node A | alternate | direct" in result.stderr


@pytest.mark.parametrize("_rule", [None], ids=["PN-15 PN-16"])
def test_check_all_continues_after_malformed_routes(tmp_path, _rule):
    """PN-15 PN-16: a malformed URI has one safe failure line and its successor is checked."""
    result = route_run(tmp_path, ["broken-secret", "another-secret"],
                       "check-all", "--observer", "http://example.invalid/")
    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        f"route {i} (invalid) | connection=failed traffic=failed exit=unavailable" for i in [1, 2]
    ]
    assert "secret" not in result.stderr


@pytest.mark.parametrize("_rule", [None], ids=["PN-13 live refresh"])
def test_list_fetches_again_without_a_bearer_in_curl_arguments(tmp_path, _rule):
    """PN-13: each list fetches over curl stdin and sees the current document."""
    runner = tmp_path / "runner"
    runner.write_text(runner_text(tmp_path))
    curl = tmp_path / "curl"
    curl.write_text(
        '#!/bin/sh\ncase "$*" in *TOKEN*) exit 1 ;; esac\n'
        'read -r config\n[ "$config" = \'url = "' + SUBSCRIPTION + '"\' ] || exit 1\n'
        'cat "$HOME/sub"\n'
    )
    curl.chmod(0o700)
    for transport in ("old", "new"):
        (tmp_path / "sub").write_bytes(base64.b64encode(named_route(0, transport).encode()))
        result = subprocess.run(
            ["bash", str(runner), "list"], capture_output=True, text=True, timeout=5,
            env=dict(os.environ, HOME=str(tmp_path), PATH=f"{tmp_path}:{os.environ['PATH']}"),
        )
        assert result.returncode == 0
        assert result.stdout == f"Node A | {transport} | direct\n"
        assert not result.stderr


@pytest.mark.parametrize("_rule", [None], ids=["PN-13 escaped names"])
def test_utf8_labels_stay_on_one_line(tmp_path, _rule):
    """PN-13: decode UTF-8 once and reject embedded line separators."""
    routes = [
        named_route(0, "tcp").replace("Node%20A", name)
        for name in ("%C3%89tage%202", "a%E2%80%A8b")
    ]
    result = route_run(tmp_path, routes, "list")
    assert result.returncode == 0
    assert result.stdout.splitlines() == ["Étage 2 | tcp | direct", "route 2 (invalid)"]
    assert not result.stderr


@pytest.mark.parametrize("_rule", [None], ids=["PN-13 PN-14 legacy"])
def test_legacy_route_identity_and_selection(tmp_path, _rule):
    """PN-13 PN-14: legacy labels survive, duplicate selections and guessed paths refuse."""
    routes = [ROUTES[0], ROUTES[0]]
    listed = route_run(tmp_path, routes, "list")
    assert listed.returncode == 0
    assert listed.stdout.count(" | vless-reality | path unknown\n") == 2
    label = listed.stdout.split(" | ")[0]
    for selector, count in [(["--node", label], 2), (["--direct"], 0), (["--via", label], 0)]:
        result = route_run(tmp_path, routes, "connect", "--port", "51000", *selector)
        assert result.returncode == 2 and f"matches {count} routes" in result.stderr
