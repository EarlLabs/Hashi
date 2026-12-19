"""M43 acceptance ownership and gate ordering. All engine calls use a shell double."""

import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("occupied", [True, False])
def test_failed_health_boot_releases_only_its_own_resources(tmp_path, occupied):
    """HW-19: an empty fault walk cannot adopt an existing stand."""
    script = tmp_path / "scripts/acceptance/health-watch.sh"
    script.parent.mkdir(parents=True)
    shutil.copy(ROOT / "scripts/acceptance/health-watch.sh", script)
    bin_dir = tmp_path / ".venv/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "python").symlink_to(sys.executable)
    (tmp_path / ".e2e").mkdir()
    (tmp_path / ".e2e/gen_egress_configs.py").write_text("")
    for name, body in {
        "docker": """
echo "$*" >> calls
case "$1" in
  create) echo fixture-id > "$3" ;;
  container) echo "$OCCUPIED" ;;
  compose) exit 7 ;;
esac
""",
        "make": 'echo "$*" >> calls',
    }.items():
        tool = bin_dir / name
        tool.write_text("#!/bin/sh\n" + body)
        tool.chmod(0o755)
    env = dict(
        os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", OCCUPIED="foreign" if occupied else ""
    )
    result = subprocess.run([script, "up"], env=env, capture_output=True)
    assert result.returncode != 0
    calls = (tmp_path / "calls").read_text().splitlines()
    assert "rm -v fixture-id" in calls
    assert not (tmp_path / ".e2e/artifacts/m43-owner").exists()
    downs = [line for line in calls if line.startswith("e2e-down ")]
    if occupied:
        assert not downs
    else:
        assert len(downs) == 1
        assert "-p hashi-m43-" in downs[0]
        assert "--profile health-nodes" in downs[0]
        assert "--profile browser" in downs[0]


def test_gate_runs_the_dedicated_scenario_after_teardown():
    """HW-19: the dedicated empty-stand scenario is an automatic Linux gate."""
    text = (ROOT / "Makefile").read_text().split("e2e-verify:\n", 1)[1].split("\n\n", 1)[0]
    assert text.index("test-e2e;") < text.index("e2e-down >/dev/null;") < text.index("$$stand up;")
    assert "M43_EMPTY_STAND=1" in text
    assert "tests/e2e/control/test_health_watch_on_an_empty_stand.py" in text


@pytest.mark.parametrize("browser_status", [0, 1])
def test_acceptance_health_boot_grants_truth_and_proves_browser(tmp_path, browser_status):
    """HW-24: acceptance readiness needs both its read-only role and a working browser."""
    scripts = tmp_path / "scripts/acceptance"
    scripts.mkdir(parents=True)
    stand = scripts / "stand.sh"
    shutil.copy(ROOT / "scripts/acceptance/stand.sh", stand)
    for path, body in {
        scripts / "health-watch.sh": """
echo "$1" >> calls
case "$1" in
  up) touch started ;;
  project) echo hashi-m43-fixture ;;
  psql) cat > grants ;;
esac
""",
        scripts / "drive.py": """
echo "$1" >> calls
if [ "$1" = open ]; then exit "$BROWSER_STATUS"; fi
""",
        tmp_path / "curl": "test -e started",
    }.items():
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)
    env = dict(
        os.environ,
        PATH=f"{tmp_path}:{os.environ['PATH']}",
        M43_HEALTH_WALK="1",
        BROWSER_STATUS=str(browser_status),
    )
    result = subprocess.run([stand, "up"], env=env, capture_output=True)
    assert (result.returncode != 0) == bool(browser_status)
    assert "GRANT SELECT" in (tmp_path / "grants").read_text()
    expected = ["up", "project", "psql", "begin", "open", "end"]
    if browser_status:
        expected.append("down")
    assert (tmp_path / "calls").read_text().splitlines() == expected


def test_no_build_nodes_use_the_prober_image_built_at_boot():
    """HW-4 HW-6: the two transports and both hop ends have a local image at setup."""
    import yaml

    overlay = yaml.safe_load((ROOT / "deploy/docker-compose.health-stand.yml").read_text())
    services = overlay["services"]
    base = yaml.safe_load((ROOT / "deploy/docker-compose.yml").read_text())["services"]["prober"]
    assert base["build"]["dockerfile"] == "deploy/docker/prober.Dockerfile"
    assert services["prober"]["pull_policy"] == "build"
    for role in ("m43-entry", "m43-leaf", "m43-hop-entry", "m43-hop-leaf"):
        assert services[role]["image"] == services["prober"]["image"]
        assert services[role]["pull_policy"] == "never"


def test_fixture_config_is_created_by_its_reader_with_private_permissions(tmp_path):
    """HW-4 HW-6: the transport and hop readers own their private fixture configs."""
    harness = (ROOT / "scripts/acceptance/health-watch.sh").read_text()
    helper = harness.split("copy_private() {", 1)[1].split("\n}", 1)[0]
    source = tmp_path / "source"
    source.write_bytes(b"fixture-only")
    destination = tmp_path / "destination"
    program = (
        """
set -euo pipefail
control=control target=target
docker() {
    if [[ "$2" == control ]]; then cat "$src"; return; fi
    [[ "$1 $2 $3" == "exec -i target" ]]
    shift 3
    sh -ec "$3" sh "$dst"
}
copy_private() {
"""
        + helper
        + "\n}\ncopy_private source destination"
    )
    env = dict(os.environ, src=str(source), dst=str(destination))
    first = subprocess.run(["bash", "-c", program], env=env, capture_output=True)
    assert first.returncode == 0
    assert first.stdout == first.stderr == b""
    assert destination.read_bytes() == source.read_bytes()
    assert destination.stat().st_uid == os.getuid()
    assert destination.stat().st_mode & 0o777 == 0o600
    source.write_bytes(b"replacement")
    second = subprocess.run(["bash", "-c", program], env=env, capture_output=True)
    assert second.returncode != 0
    assert destination.read_bytes() == b"fixture-only"
    assert b"replacement" not in second.stdout + second.stderr


def test_health_hop_parses_with_the_prober_images_python_grammar():
    """HW-6: the disposable hop helper must load under the prober image's Python 3.11."""
    helper = ROOT / ".e2e/health_hop.py"
    ast.parse(helper.read_text(), filename=str(helper), feature_version=(3, 11))


def test_reality_decoy_must_serve_http_over_tls_before_the_walk():
    """HW-4: decoy readiness requires a page from the SNI used by the transport records."""
    import yaml

    overlay = yaml.safe_load((ROOT / "deploy/docker-compose.health-stand.yml").read_text())
    services = overlay["services"]
    url = services["control"]["environment"]["M43_DECOY_URL"]
    decoy = services["m43-decoy"]
    assert url in decoy["command"][0]
    assert url in decoy["healthcheck"]["test"][1]
    assert "respond " in decoy["command"][0]
    assert "tls internal" in decoy["command"][0]


def test_dispatch_is_limited_to_the_synthetic_measurement():
    """HW-4 HW-6: the literal fetch target travels over the node's routing table."""
    import runpy
    from urllib.parse import urlsplit

    import yaml

    overlay = yaml.safe_load((ROOT / "deploy/docker-compose.health-stand.yml").read_text())
    url = urlsplit(overlay["services"]["control"]["environment"]["HASHI_PROBE_FETCH_URL"])
    build = runpy.run_path(str(ROOT / ".e2e/health_nodes.py"))["measurement_server"]
    config = build({"tag": "in"}, url.hostname, url.port)
    assert config["outbounds"] == [
        {"tag": "deny", "protocol": "blackhole"},
        {"tag": "measurement", "protocol": "freedom"},
    ]
    address, name = config["routing"]["rules"]
    assert address["ip"] == [f"{url.hostname}/32"]
    assert name["domain"] == [f"full:{url.hostname}"]
    for rule in (address, name):
        assert (rule["inboundTag"], rule["network"], rule["port"], rule["outboundTag"]) == (
            ["in"],
            "tcp",
            str(url.port),
            "measurement",
        )


def test_both_node_namespaces_reserve_the_measurement_before_xray_starts():
    """HW-4 HW-6: an absent hop cannot send the measurement via a default route."""
    import yaml

    overlay = yaml.safe_load((ROOT / "deploy/docker-compose.health-stand.yml").read_text())
    services = overlay["services"]
    url = services["control"]["environment"]["HASHI_PROBE_FETCH_URL"]
    for role in ("entry", "leaf"):
        hop = services[f"m43-hop-{role}"]
        assert hop["environment"]["M43_MEASUREMENT_URL"] == url
        startup = hop["entrypoint"][-1]
        assert startup.index("ip route add blackhole") < startup.index("touch /tmp/route-ready")
        assert "/tmp/route-ready" in hop["healthcheck"]["test"]
        assert services[f"m43-{role}"]["network_mode"] == f"service:m43-hop-{role}"
    harness = (ROOT / "scripts/acceptance/health-watch.sh").read_text()
    assert "up -d --wait --no-build m43-hop-entry m43-hop-leaf" in harness


OWNER = "hashi-m43-" + "a" * 32
LOCK = "hashi-m43-stand-lock:"
OWNED = LOCK + OWNER


@pytest.mark.parametrize(
    ("listing", "status", "caller", "allowed"),
    [
        ("", 0, "", True),
        (OWNED, 0, OWNER, True),
        (OWNED, 0, "", False),
        (OWNED, 0, "hashi-m43-" + "b" * 32, False),
        ("", 1, "", False),
        (OWNED, 1, OWNER, False),
        (LOCK, 0, "", False),
        (LOCK + "malformed", 0, "malformed", False),
        (LOCK + "hashi-m43-" + "g" * 32, 0, "hashi-m43-" + "g" * 32, False),
        (OWNED + "\n" + OWNED, 0, OWNER, False),
        ("other:" + OWNER, 0, OWNER, False),
    ],
)
def test_direct_e2e_checks_ownership_before_contacting_the_stand(
    tmp_path, listing, status, caller, allowed
):
    """HW-19: only a successful empty listing or a verified owner can reach the stand."""
    for name, body in {
        "docker": """
echo lookup >> calls
[ "$#" = 7 ] && [ "$1 $2 $3 $4" = 'container ls --all --filter' ] || exit 2
[ "$5" = 'name=^/hashi-m43-stand-lock$' ] || exit 2
[ "$6" = --format ] && [ "$7" = '{{.Names}}:{{.Label "io.hashi.owner"}}' ] || exit 2
[ "$DOCKER_CONTEXT" = fixture-context ] || exit 2
printf '%s' "$LISTING"
exit "$STATUS"
""",
        "curl": "echo healthz >> calls",
        "python": 'echo "$*" >> calls',
    }.items():
        tool = tmp_path / name
        tool.write_text("#!/bin/sh\n" + body + "\n")
        tool.chmod(0o755)
    result = subprocess.run(
        ["make", "-f", str(ROOT / "Makefile"), f"PY={tmp_path}/python", "test-e2e"],
        cwd=tmp_path,
        capture_output=True,
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "MAKEFLAGS": "",
            "LISTING": listing,
            "STATUS": str(status),
            "M43_GATE_PROJECT": caller,
            "DOCKER_CONTEXT": "fixture-context",
        },
    )
    assert (result.returncode == 0) == allowed
    expected = ["lookup", "healthz", "-m pytest tests/e2e -q"] if allowed else ["lookup"]
    assert (tmp_path / "calls").read_text().splitlines() == expected


@pytest.mark.parametrize("target", ["e2e-up", "e2e-down"])
def test_failed_lease_query_stops_compose_lifecycle(tmp_path, target):
    """HW-19: an inaccessible engine cannot authorize a build or teardown."""
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\necho "$1 $2" >> calls\nexit 1\n')
    docker.chmod(0o755)
    result = subprocess.run(
        ["make", "-f", str(ROOT / "Makefile"), "-o", "env", f"PY={sys.executable}", target],
        cwd=tmp_path,
        capture_output=True,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "MAKEFLAGS": ""},
    )
    assert result.returncode != 0
    assert (tmp_path / "calls").read_text().splitlines() == ["container ls"]
