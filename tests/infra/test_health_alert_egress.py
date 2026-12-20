"""WHAT: Check the deployment routes for health alerts.
WHY: HW-30 requires independent egress when the primary fails.
HOW: Inspect the Compose services and the production and fixture proxy configurations."""

import json
from pathlib import Path

import yaml

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def test_hw_30_sender_can_start_before_either_route():
    services = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text())["services"]
    sender = services["telegram-bot"]
    assert sender["depends_on"] == {
        "control": {"condition": "service_healthy"},
        "telegram-bot-egress": {"condition": "service_started"},
    }
    assert {
        name
        for name, service in services.items()
        if "HASHI_TELEGRAM_BOT_TOKEN" in service.get("environment", {})
    } == {"telegram-bot"}
    assert sender["network_mode"] == "service:telegram-bot-egress"
    primary = services["telegram-alert-primary"]
    assert primary["network_mode"] == "service:telegram-bot-egress"
    secondary = services["telegram-alert-egress"]
    assert "network_mode" not in secondary
    assert "ports" not in primary and "ports" not in secondary
    assert secondary["volumes"] == ["../secrets/alert-egress.json:/etc/xray/secondary.json:ro"]
    config = json.loads((DEPLOY / "egress/primary.json").read_text())
    deny, leaf = config["outbounds"]
    assert deny["protocol"] == "blackhole"
    assert leaf["streamSettings"]["sockopt"]["interface"] == "awg0"


def test_hw_30_stand_delivery_targets_only_the_isolated_fake():
    overlay = yaml.safe_load((DEPLOY / "docker-compose.e2e.yml").read_text())["services"]
    assert (
        "http://10.90.1.9:8081"
        == (overlay["telegram-bot"]["environment"]["HASHI_TELEGRAM_API_URL"])
    )
    primary = overlay["telegram-bot"]["environment"]["HASHI_TELEGRAM_ALERT_PRIMARY_PROXY"]
    assert primary == "http://127.0.0.1:18082"
    config = json.loads((DEPLOY / "egress/primary.fixture.json").read_text())
    assert config["routing"]["rules"] == [
        {"type": "field", "ip": ["10.90.1.9/32"], "port": "8081", "outboundTag": "leaf"}
    ]


def test_hw_30_proxy_overrides_reach_the_sender():
    services = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text())["services"]
    sender = services["telegram-bot"]["environment"]
    for route, host in (("PRIMARY", "127.0.0.1"), ("SECONDARY", "telegram-alert-egress")):
        key = f"HASHI_TELEGRAM_ALERT_{route}_PROXY"
        assert sender[key] == "${" + key + f":-http://{host}:18082" + "}"
        assert key not in services["control"]["environment"]


def test_hw_30_stand_secondary_crosses_a_distinct_leaf_only_to_fake_telegram():
    overlay = yaml.safe_load((DEPLOY / "docker-compose.e2e.yml").read_text())
    services = overlay["services"]
    proxy = services["telegram-alert-egress"]
    leaf = services["alert-leaf"]
    assert proxy["networks"] == ["default", "alert-hop"]
    assert set(leaf["networks"]) == {"alert-hop", "egress"}
    assert overlay["networks"]["alert-hop"]["internal"]
    assert overlay["networks"]["egress"]["internal"]
    assert not any(service.get("ports") for service in (proxy, leaf))
    configs = [
        json.loads((DEPLOY / svc["volumes"][0].split(":")[0]).read_text()) for svc in (proxy, leaf)
    ]
    client, server = configs
    assert client["outbounds"] == [
        {"tag": "deny", "protocol": "blackhole"},
        {"tag": "leaf", "protocol": "freedom", "settings": {"redirect": "alert-leaf:18443"}},
    ]
    assert client["routing"]["rules"] == [
        {"type": "field", "ip": ["10.90.1.9/32"], "port": "8081", "outboundTag": "leaf"}
    ]
    fixture = server["apps"]["http"]["servers"]["fixture"]
    assert fixture["automatic_https"] == {"disable": True}
    assert fixture["listen"] == [":18443"]
    allowed, denied = fixture["routes"]
    assert allowed["match"] == [{"host": ["10.90.1.9"]}]
    assert allowed["handle"] == [
        {"handler": "reverse_proxy", "upstreams": [{"dial": "10.90.1.9:8081"}]}
    ]
    assert denied["handle"] == [{"handler": "static_response", "status_code": 403}]
    assert server["logging"]["logs"]["default"]["writer"] == {"output": "discard"}
    assert (
        leaf["networks"]["egress"]["ipv4_address"]
        == (services["telegram"]["environment"]["FAKE_SECONDARY_LEAF"])
    )


def test_hw_23_sender_configuration_follows_the_bot_profile():
    """HW-23 exposes only the configured boolean to control before the bot starts."""
    import subprocess

    overlay = "deploy/docker-compose.alert-sender.yml"
    for profiles, enabled in [("", False), ("telegram-bot telegram-alert-egress", True)]:
        command = subprocess.check_output(
            ["make", "-n", "ps", f"PROFILES={profiles}"], cwd=DEPLOY.parent, text=True
        )
        assert (overlay in command) == enabled

    key = "HASHI_HEALTH_ALERT_SENDER_CONFIGURED"
    base = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text())
    assert base["services"]["control"]["environment"][key] == "${" + key + ":-false}"
    services = yaml.safe_load((DEPLOY.parent / overlay).read_text())["services"]
    assert services == {
        "control": {
            "environment": {key: "${HASHI_TELEGRAM_BOT_TOKEN:+${HASHI_TELEGRAM_OWNER_ID:+true}}"}
        }
    }
    fixture = yaml.safe_load((DEPLOY / "docker-compose.e2e.yml").read_text())
    assert fixture["services"]["control"]["environment"][key] == "true"


def test_hw_23_profileless_redeploy_preserves_installed_sender(tmp_path):
    """HW-23 keeps a queued alert awaiting its first try across deployment targets."""
    import os
    import subprocess

    docker = tmp_path / "docker"
    docker.write_text("""#!/bin/sh
set -eu
case " $* " in
  *" config --services "*) echo control
    if [ "${COMPOSE_PROFILES:-}" = telegram-bot ]; then echo telegram-bot; fi ;;
  *" ps --all "*) cat state ;;
  *" up -d --build "*)
    case " $* " in *" --profile telegram-bot "*)
      echo running > state; echo started >> launches ;; esac
    case " $* " in *" -f deploy/docker-compose.alert-sender.yml "*) echo enabled ;;
      *) echo disabled ;; esac > selection ;;
  *) exit 2 ;;
esac
""")
    docker.chmod(0o755)
    state = tmp_path / "state"
    state.write_text("")

    def deploy(target, profiles="", compose_profiles=""):
        subprocess.run(
            [
                "make",
                "-f",
                str(DEPLOY.parent / "Makefile"),
                "-o",
                "env",
                target,
                f"PROFILES={profiles}",
            ],
            cwd=tmp_path,
            check=True,
            env={
                **os.environ,
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "COMPOSE_PROFILES": compose_profiles,
            },
        )
        return (tmp_path / "selection").read_text().strip()

    assert deploy("up") == "disabled"
    assert deploy("up", "telegram-bot") == "enabled"
    for target in ("up", "up-dev", "up-panel", "up-panel-over-ssh"):
        assert deploy(target) == "enabled"
    assert (tmp_path / "launches").read_text().splitlines() == ["started"]
    state.write_text("restarting\n")
    assert deploy("up-panel") == "enabled"
    state.write_text("exited\n")
    assert deploy("up-panel") == "disabled"
    assert deploy("up-panel", compose_profiles="telegram-bot") == "enabled"
