"""Reaching a node from outside, and reading a hop interface — M43.1.

WHAT: three small I/O questions the health watch puts to a node: does a TCP port accept,
      does a TLS handshake complete under a given name, and what is this hop interface's
      latest handshake and byte count.
WHY:  the watch measures from the panel host, the way users' traffic reaches the fleet, so
      its questions are asked over the network by the control plane and never by an agent
      on the node. They live in ``edge`` beside the other probes because they recognise no
      protocol: the name to present and the argv to run are handed in, declared by the
      transport's own package.
HOW:  each question has two outcomes of its own and a third that is not an answer. Every
      failure to connect is a plain ``False``; the hop reading returns ``None`` when the
      question could not be put (SSH down, a tool missing from the image). The caller
      keeps those apart, because "could not ask" reported as "no" marks a fleet down on the
      day an image drops a tool.

      NO MODULE LOGGER AND NOTHING KEPT. The destinations here are node addresses read off
      the node record by the caller; a log line naming the host and port is a record of
      who was dialled, and the only verdict that leaves is a boolean or three numbers. No
      exception text is returned either — ``OSError`` messages quote addresses.
"""

import asyncio
import contextlib
import shlex
import ssl

from edge.bootstrap.node_stack import NODE_ROOT
from edge.bootstrap.ssh import NodeConnection
from edge.health.serving import COULD_NOT_ASK
from edge.registry import HopQuestion, HopReading, ServingAnswer


async def tcp_accepts(host: str, port: int, *, timeout: float) -> bool:
    """Whether a TCP connection to ``host:port`` completes within ``timeout`` seconds."""
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, TimeoutError):
        return False
    writer.close()
    with contextlib.suppress(OSError, TimeoutError):
        await asyncio.wait_for(writer.wait_closed(), timeout)
    return True


async def tls_handshake_completes(
    host: str, port: int, *, server_name: str, timeout: float
) -> bool:
    """Whether a TLS handshake presenting ``server_name`` completes against the port.

    The certificate is NOT verified, and that is the decision rather than a shortcut: what
    this establishes is that a TLS server answers for that name, and a Reality node hands
    an unauthenticated client its decoy's certificate, which verifies against nothing we
    hold. Rejected: verifying against the system store, which would report every healthy
    Reality node as dead.
    """
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=context, server_hostname=server_name),
            timeout,
        )
    except (OSError, TimeoutError, ssl.SSLError):
        return False
    writer.close()
    with contextlib.suppress(OSError, TimeoutError, ssl.SSLError):
        await asyncio.wait_for(writer.wait_closed(), timeout)
    return True


def _command(name: str, argv: tuple[str, ...]) -> str:
    """The shell line that runs one declared argv inside one placed config's container.

    The same ``docker compose exec -T`` shape ``edge.health.serving`` uses, for the same
    reasons; each part is quoted because the line runs in a root shell on the node.
    """
    quoted = " ".join(shlex.quote(part.format(name=name)) for part in argv)
    return f"cd {NODE_ROOT} && docker compose exec -T {shlex.quote(name)} {quoted}"


async def read_hop(
    connection: NodeConnection, *, name: str, question: HopQuestion
) -> HopReading | None:
    """One hop interface's aggregate reading, or ``None`` when it could not be taken.

    Two commands, one per reading. Only standard output is collected, as in
    ``edge.health.serving.ask``: standard error is where a daemon writes text that can
    name a host.
    """
    answers: list[ServingAnswer] = []
    for argv in (question.handshakes, question.transfer):
        result = await connection.run(_command(name, argv), check=False)
        if result.exit_status in COULD_NOT_ASK:
            return None
        answers.append(ServingAnswer(exit_status=result.exit_status, output=result.stdout))
    return question.reads(answers[0], answers[1])
