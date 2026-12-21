"""Disposable M44 observer. Return the peer address without retaining request data."""

import asyncio
import ipaddress
import sys
from pathlib import Path

REQUEST_ERRORS = (TimeoutError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError)


async def observe(reader, writer):
    """PN-12: answer the stand's fixed measurement request without access logs."""
    try:
        headers = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=3)
        if headers.split(b"\r\n", 1)[0] not in (b"GET / HTTP/1.0", b"GET / HTTP/1.1"):
            return
        if Path("/run/private-stand/watch").exists():
            Path("/run/private-stand/received").touch()
        body = str(ipaddress.ip_address(writer.get_extra_info("peername")[0])).encode()
        writer.write(
            b"HTTP/1.0 200 OK\r\nConnection: close\r\nContent-Length: "
            + str(len(body)).encode()
            + b"\r\n\r\n"
            + body
        )
        await writer.drain()
    except REQUEST_ERRORS:
        pass
    finally:
        writer.close()


async def serve(host, port):
    server = await asyncio.start_server(observe, str(ipaddress.ip_address(host)), port, limit=4096)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(serve(sys.argv[1], int(sys.argv[2])))
