"""The delivery endpoint keeps answering when an XHTTP route holds the port in front — M45.6.

WHAT: runs the product's own ``vless-xhttp`` server config in the stand's Caddy network
      namespace, with that Caddy's TLS listener as its decoy — the shape M45.3 gives an
      entry that shares its box with the control plane. Then asks the XHTTP port, holding
      no credential, for a real user's subscription, for the console and for the site
      root, and compares every answer with Caddy's own.
WHY:  the switch M45 makes puts an XHTTP route on 443 and Caddy behind it. A user
      refreshing their link at that moment reaches Caddy only through the route's
      fallback; if the fallback did not hand Caddy the connection whole, every refresh
      would fail while the panel looked fine. And the switch must not make the console
      public by accident: it stays on its own private listener, and the shared port says
      404 to it exactly as Caddy's public site always has.
HOW:  the route listens on ``XHTTP_PORT`` inside Caddy's namespace and its decoy is
      ``127.0.0.1:443`` there — Caddy itself. Requests are made from inside the same
      container with its own ``wget``, for the reason
      tests/e2e/infra/test_the_console_is_not_on_the_public_site.py gives: the stand does
      not publish Caddy. The probe names ``localhost``, the stand's public host, as its
      SNI; Reality hands any connection it does not authenticate to the decoy, known name
      or not, so the answer is Caddy's either way.

Boundary: real caddy + control + postgres and the pinned Xray image; nothing stubbed.
          NOT covered: a real 443 on a real host, or the owner's network. Whether the route
          holds from the owner's home is the field check M45 names and is never claimed
          from this run.
"""

import pathlib
import re
import subprocess
import time
import uuid

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from edge.bootstrap import node_stack
from edge.node import Credential, NodeView
from edge.registry import profile

REPO = pathlib.Path(__file__).resolve().parents[3]

OPERATOR = {"username": "owner", "password": "e2e-operator-password"}

XHTTP = "vless-xhttp"

# The port the route holds inside Caddy's namespace. On a node it is the placed value (443
# on the owner's entry); here 443 is Caddy's own, which is the point — the decoy.
XHTTP_PORT = 9443

# The stand's public host (deploy/docker-compose.e2e.yml). A single label, which the
# transport's own parameters refuse as a server name — so it is the probe's SNI only, and
# the route accepts a reserved example name it never sees. See this module's HOW.
PUBLIC = "localhost"

STARTUP_SECONDS = 4


def e2e_env(key: str) -> str:
    """One value out of the stack's own env file — never a second copy of it here."""
    match = re.search(rf"^{key}=(\S+)$", (REPO / "deploy" / "e2e.env").read_text(), re.M)
    assert match, f"deploy/e2e.env does not set {key}"
    return match.group(1)


def run(arguments: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(arguments, capture_output=True, text=True, timeout=timeout)


def reality_keypair() -> tuple[str, str]:
    """A real X25519 keypair in Reality's encoding: URL-safe base64 without padding."""
    import base64

    private = X25519PrivateKey.generate()
    raw = private.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return tuple(base64.urlsafe_b64encode(v).rstrip(b"=").decode() for v in (raw, public))


def ask(exec_in, url: str) -> tuple[str, str]:
    """(status line, body) of one request from inside the stand's Caddy."""
    result = exec_in(
        "caddy", "wget", "-O-", "--no-check-certificate", "--tries=1", "--timeout=5",
        "--server-response", url,
    )
    statuses = re.findall(r"HTTP/[\d.]+ (\d{3})", result.stderr)
    return (statuses[-1] if statuses else ""), result.stdout


@pytest.fixture
async def operator(client):
    response = await client.post("/panel/login", data=OPERATOR)
    assert response.status_code == 303, f"the operator could not log in ({response.status_code})"
    return client


@pytest.fixture
def route_in_front_of_caddy(compose, tmp_path):
    """The product's XHTTP server config, running in Caddy's namespace, Caddy its decoy."""
    caddy = compose("ps", "-q", "caddy").stdout.split()
    assert caddy, "the stand's caddy is not running"

    private_key, public_key = reality_keypair()
    transport = profile(XHTTP)
    params = transport.validate(
        {
            "port": XHTTP_PORT,
            "decoy_host": "127.0.0.1",
            "decoy_port": 443,
            "server_names": ["sub.example.com"],
            "private_key": private_key,
            "public_key": public_key,
            "short_id": uuid.uuid4().hex[:8],
            "xhttp_path_secret": uuid.uuid4().hex,
        }
    )
    node = NodeView(
        id=str(uuid.uuid4()),
        address="192.0.2.45",
        location_label="Testland",
        display_name="entry-xe",
        resolver=None,
    )
    config = transport.profile.render_server(
        node, params, [Credential(subject=str(uuid.uuid4()))]
    )
    service = node_stack.services_for({XHTTP: config})[0]
    (tmp_path / pathlib.PurePosixPath(service["config_path"]).name).write_text(config)

    name = f"hashi-e2e-xhttp-{uuid.uuid4().hex[:8]}"
    started = run(
        [
            "docker", "run", "-d", "--name", name,
            "--network", f"container:{caddy[0]}",
            # The data plane's own account (``DATA_PLANES``): the image's default user
            # cannot read a config in a directory pytest made 0700.
            *(["--user", service["user"]] if service["user"] else []),
            "-v", f"{tmp_path}:{node_stack.CONFIG_DIR}:ro",
            service["image"], *service["command"],
        ],
        timeout=900,
    )
    try:
        assert started.returncode == 0, started.stderr[:1000]
        time.sleep(STARTUP_SECONDS)
        running = run(["docker", "inspect", "-f", "{{.State.Running}}", name])
        assert running.stdout.strip() == "true", run(["docker", "logs", name]).stderr[-2000:]
        yield name
    finally:
        run(["docker", "rm", "-f", name])


async def a_users_token(operator) -> str:
    user = await operator.post("/api/users", json={"nickname": f"xe-{uuid.uuid4().hex[:8]}"})
    assert user.status_code < 300, user.text
    issued = await operator.get(f"/api/users/{user.json()['id']}/subscription")
    assert issued.status_code == 200, issued.text
    return issued.json()["url"].rsplit("/", 1)[-1]


async def test_a_subscription_is_fetched_through_the_xhttp_port(
    operator, route_in_front_of_caddy, exec_in
) -> None:
    """A user's refresh reaches Caddy through the route's fallback and gets the same body."""
    token = await a_users_token(operator)
    direct = ask(exec_in, f"https://{PUBLIC}/sub/{token}")
    behind = ask(exec_in, f"https://{PUBLIC}:{XHTTP_PORT}/sub/{token}")
    assert direct[0] == "200", f"Caddy itself did not deliver the subscription: {direct}"
    assert behind == direct, (
        "the subscription fetched through the XHTTP port is not the one Caddy delivers "
        f"directly: {behind[0]!r} against {direct[0]!r}"
    )


async def test_the_console_stays_off_the_shared_port_and_on_its_own(
    route_in_front_of_caddy, exec_in
) -> None:
    """The switch makes nothing of the console public, and leaves it where it was."""
    for path in ("/panel/login", "/api/nodes"):
        status, _ = ask(exec_in, f"https://{PUBLIC}:{XHTTP_PORT}{path}")
        assert status == "404", f"{path} through the XHTTP port answered {status!r}, not 404"
    private = f"https://127.0.0.1:{e2e_env('HASHI_PRIVATE_PORT')}/panel/login"
    status, _ = ask(exec_in, private)
    assert status == "200", f"the console on its own listener answered {status!r}"


async def test_a_probe_without_credentials_gets_caddys_own_answer(
    route_in_front_of_caddy, exec_in
) -> None:
    """The site root through the route is exactly what Caddy says to anyone."""
    direct = ask(exec_in, f"https://{PUBLIC}/")
    behind = ask(exec_in, f"https://{PUBLIC}:{XHTTP_PORT}/")
    assert direct[0], "Caddy itself did not answer the site root"
    assert behind == direct, f"the XHTTP port answered {behind!r}; Caddy answers {direct!r}"


async def test_the_route_writes_down_nothing_about_who_connected(
    operator, route_in_front_of_caddy, exec_in
) -> None:
    """After a refresh through it, the route's own log holds no path and no token."""
    token = await a_users_token(operator)
    ask(exec_in, f"https://{PUBLIC}:{XHTTP_PORT}/sub/{token}")
    logs = run(["docker", "logs", route_in_front_of_caddy])
    written = logs.stdout + logs.stderr
    assert token not in written, "the XHTTP route's log holds a subscription token"
    assert "/sub/" not in written, f"the XHTTP route's log holds a request path:\n{written}"
    assert "accepted" not in written, f"the XHTTP route logged a connection:\n{written}"
