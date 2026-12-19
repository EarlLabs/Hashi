"""M43.1 — what the transports declare for the health watch, and the I/O under it.

WHAT: ``HopQuestion`` of the AmneziaWG package, ``TlsHandshake`` of the TLS-shaped ones, and
      ``edge.health.reach``.
WHY:  HW-3 (what "the handshake completes" means is the transport's own declaration), HW-6
      (the hop's latest handshake and counters) and HW-7 (only the interface's aggregate is
      read; nothing is recorded per person).
HOW:  the readers are pure and are fed canned ``awg show`` output; the sockets are
      loopback servers this file opens.
"""

import asyncio

import pytest

from edge.health import reach
from edge.registry import HopReading, ServingAnswer, discover

KEY_A = "A" * 43 + "="
KEY_B = "B" * 43 + "="


def answer(output: str, status: int = 0) -> ServingAnswer:
    return ServingAnswer(exit_status=status, output=output)


def hop():
    return discover()["amneziawg"].hop_question


def test_the_hop_reading_is_the_newest_handshake_and_the_summed_counters() -> None:
    """HW-6/HW-7: three aggregate numbers, whichever peers there are."""
    shaken = answer(f"{KEY_A}\t1700000000\n{KEY_B}\t1700000500\n")
    moved = answer(f"{KEY_A}\t100\t200\n{KEY_B}\t10\t20\n")

    assert hop().reads(shaken, moved) == HopReading(
        latest_handshake=1700000500, received_bytes=110, sent_bytes=220
    )


def test_a_reading_carries_no_peer_key_or_endpoint() -> None:
    """HW-7: nothing in the value that leaves the transport's package names a peer."""
    reading = hop().reads(answer(f"{KEY_A}\t1700000000\n"), answer(f"{KEY_A}\t1\t2\n"))

    assert KEY_A not in repr(reading)
    assert set(HopReading.__dataclass_fields__) == {
        "latest_handshake",
        "received_bytes",
        "sent_bytes",
    }


def test_a_peer_that_never_handshook_reads_as_no_handshake() -> None:
    """HW-6: epoch 0 is the daemon's way of saying never."""
    reading = hop().reads(answer(f"{KEY_A}\t0\n"), answer(f"{KEY_A}\t0\t0\n"))

    assert reading == HopReading(latest_handshake=None, received_bytes=0, sent_bytes=0)


@pytest.mark.parametrize(
    "shaken, moved",
    [
        (answer("", status=1), answer("")),
        (answer(""), answer("", status=1)),
        (answer(f"{KEY_A}\tnot-a-number\n"), answer(f"{KEY_A}\t1\t2\n")),
        (answer(f"{KEY_A}\t1\n"), answer(f"{KEY_A}\t1\n")),
    ],
)
def test_an_answer_that_cannot_be_read_is_no_reading_not_a_zero(shaken, moved) -> None:
    """HW-9: could not ask is not the same as a dead hop."""
    assert hop().reads(shaken, moved) is None


def test_the_hop_asks_only_for_the_two_aggregate_subcommands() -> None:
    """HW-7: never ``dump``, which prints each peer's endpoint."""
    question = hop()
    assert question.handshakes[-1] == "latest-handshakes"
    assert question.transfer[-1] == "transfer"
    assert "dump" not in question.handshakes + question.transfer


@pytest.mark.parametrize("name", ["vless-reality", "vless-xhttp", "vless-ws-tls"])
def test_a_tls_shaped_transport_declares_the_name_its_handshake_presents(name) -> None:
    """HW-3: the name comes from the transport's own package, from the row's parameters."""
    handshake = discover()[name].handshake
    assert handshake is not None
    assert handshake.server_name({}) is None
    named = handshake.server_name(
        {
            "server_names": ["a.example.com"],
            "decoy_host": "d.example.com",
            "server_name": "w.example.com",
        }
    )
    assert named in {"a.example.com", "w.example.com"}


def test_a_transport_with_no_tls_declares_no_handshake() -> None:
    """HW-3: the watch asks only what a package declared."""
    assert discover()["amneziawg"].handshake is None


async def test_tcp_accepts_tells_an_open_port_from_a_closed_one() -> None:
    """HW-2: connect succeeds against a listener and fails once it is gone."""
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    assert await reach.tcp_accepts("127.0.0.1", port, timeout=2) is True
    server.close()
    await server.wait_closed()
    assert await reach.tcp_accepts("127.0.0.1", port, timeout=2) is False


async def test_a_port_that_accepts_and_speaks_no_tls_fails_the_handshake() -> None:
    """HW-3: an open port in front of something that is not a TLS server is not healthy."""

    async def say_nothing_useful(reader, writer):
        writer.write(b"HTTP/1.1 400 not tls\r\n\r\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(say_nothing_useful, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        assert await reach.tcp_accepts("127.0.0.1", port, timeout=2) is True
        assert (
            await reach.tls_handshake_completes(
                "127.0.0.1", port, server_name="www.example.com", timeout=2
            )
            is False
        )
    finally:
        server.close()
        await server.wait_closed()
