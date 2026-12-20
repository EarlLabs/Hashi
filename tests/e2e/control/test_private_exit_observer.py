"""Exercise the stand's measurement endpoint without starting a network service."""

import asyncio
import runpy
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

OBSERVER = Path(__file__).resolve().parents[3] / ".e2e" / "private_exit_observer.py"


@pytest.mark.parametrize("target", [b"/", b"/unexpected"])
async def test_pn_12_observer_returns_only_the_peer_and_emits_nothing(target, capsys):
    """PN-12: the observer discards request headers and produces no access log."""
    observe = runpy.run_path(str(OBSERVER))["observe"]
    reader = asyncio.StreamReader()
    reader.feed_data(b"GET " + target + b" HTTP/1.0\r\nHost: fixture.invalid\r\n\r\n")
    reader.feed_eof()
    writer = Mock()
    writer.get_extra_info.return_value = ("192.0.2.2", 12345)
    writer.drain = AsyncMock()

    await observe(reader, writer)

    writer.close.assert_called_once_with()
    if target == b"/":
        response = writer.write.call_args.args[0]
        assert response.split(b"\r\n\r\n", 1)[1] == b"192.0.2.2"
    else:
        writer.write.assert_not_called()
    assert capsys.readouterr() == ("", "")
