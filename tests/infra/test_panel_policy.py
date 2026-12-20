"""Static checks for the optional public panel."""

import runpy
from pathlib import Path

import pytest
import yaml

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
POLICY = runpy.run_path(str(DEPLOY / "caddy/panel_policy.py"))


@pytest.mark.parametrize("rule", ["MT-1"])
def test_opt_in_only(rule):
    """MT-1 keeps the base command and publications unchanged."""
    overlay = yaml.safe_load((DEPLOY / "docker-compose.panel-mtls.yml").read_text())
    caddy = overlay["services"]["caddy"]
    assert set(caddy) == {"command", "volumes"}
    assert caddy["volumes"][0]["read_only"]
    assert "panel-policy" not in (DEPLOY / "docker-compose.yml").read_text()


@pytest.mark.parametrize("hostname", ["*.example.test", "127.0.0.1", "bad\nname"], ids=str)
@pytest.mark.parametrize("rule", ["MT-2"])
def test_unsafe_hostname(hostname, rule):
    """MT-2 refuses wildcard, IP and multiline site addresses."""
    with pytest.raises(ValueError):
        POLICY["panel_site"](hostname)


@pytest.mark.parametrize("rule", ["MT-4", "MT-6"])
def test_panel_routes(rule):
    """MT-4 and MT-6 preserve the login upstream, path boundary and discarded logs."""
    site = POLICY["panel_site"]("panel.example.test")
    assert "@console path /panel/* /api/* /static/*" in site
    assert "reverse_proxy control:8000" in site
    assert "output discard" in site


@pytest.mark.parametrize("rule", ["MT-2", "MT-3"])
def test_missing_or_untrusted_input(tmp_path, rule):
    """MT-2 and MT-3 reject missing, writable, and symlinked public trust inputs."""
    cert = tmp_path / "issuer.pem"
    read = POLICY["certificate"]
    with pytest.raises(ValueError, match="unsafe"):
        read(cert)
    cert.touch(mode=0o600)
    cert.chmod(0o666)
    with pytest.raises(ValueError, match="unsafe"):
        read(cert)
    link = tmp_path / "link.pem"
    link.symlink_to(cert)
    with pytest.raises(ValueError, match="unsafe"):
        read(link)


@pytest.mark.parametrize("rule", ["MT-5"])
def test_subscription_retains_delivery_only_policy(rule):
    """MT-5 applies client authentication only in the added panel block."""
    base = (DEPLOY / "caddy/Caddyfile").read_text()
    assert "client_auth" not in base
    assert "@delivery path /sub/*" in base
    panel = POLICY["panel_site"]("panel.example.test")
    assert "mode require_and_verify" in panel
    assert "/sub/" not in panel


@pytest.mark.parametrize("rule", ["MT-3"])
@pytest.mark.parametrize("leaves", [[], ["device"]], ids=["zero", "active"])
def test_render_provisions_inline_ca_and_leaf_check(rule, leaves, monkeypatch):
    """MT-3 provisions issuer and leaf checks even when zero devices are active."""
    import json
    from subprocess import CompletedProcess

    host = "panel.example.test"
    policy = {"match": {"sni": [host]}, "client_authentication": {"mode": "require_and_verify"}}
    server = {"listen": [":443"], "tls_connection_policies": [policy]}
    adapted = {"apps": {"http": {"servers": {"public": server}}, "tls": {}}}

    def run(command, *, input, **kwargs):
        assert command[2:4] == ["--config", "/dev/stdin"]
        if command[1] == "validate":
            assert json.loads(input)["apps"]["tls"]["session_tickets"]["disabled"]
        result = adapted if host.encode() in input else {}
        return CompletedProcess(command, 0, stdout=json.dumps(result).encode())

    monkeypatch.setattr("subprocess.run", run)
    render = POLICY["render"]
    monkeypatch.setitem(render.__globals__, "certificate", lambda path, **kwargs: path)
    result = json.loads(render(host, "issuer", leaves, ["caddy"]))
    server = result["apps"]["http"]["servers"]["public"]
    auth = server["tls_connection_policies"][0]["client_authentication"]
    assert auth["ca"] == {"provider": "inline", "trusted_ca_certs": ["issuer"]}
    assert "trusted_ca_certs" not in auth
    if leaves:
        assert auth["trusted_leaf_certs"] == leaves
    else:
        assert auth["verifiers"] == [{"verifier": "leaf"}]


@pytest.mark.parametrize("rule", ["MT-2"])
def test_writable_ancestor_refuses_input_and_output(tmp_path, rule):
    """MT-2 refuses a replaceable directory even with a private immediate parent."""
    shared = tmp_path / "shared"
    private = shared / "private"
    private.mkdir(parents=True, mode=0o700)
    issuer = private / "issuer.pem"
    issuer.touch(mode=0o644)
    shared.chmod(0o770)
    with pytest.raises(ValueError, match="unsafe policy directory"):
        POLICY["certificate"](issuer, issuer=True)
    with pytest.raises(ValueError, match="unsafe policy directory"):
        POLICY["write_candidate"](private / "candidate.json", b"policy")
    assert list(private.iterdir()) == [issuer]


@pytest.mark.parametrize("rule", ["MT-2"])
def test_candidate_preserves_existing_file(tmp_path, rule):
    """MT-2 publishes complete candidates exclusively in a trusted directory."""
    candidate = tmp_path / "candidate.json"
    POLICY["write_candidate"](candidate, b"first")
    with pytest.raises(FileExistsError):
        POLICY["write_candidate"](candidate, b"second")
    assert candidate.read_bytes() == b"first"
    assert list(tmp_path.iterdir()) == [candidate]
