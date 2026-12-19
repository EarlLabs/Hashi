"""Run a disposable AmneziaWG hop and expose its aggregate readings."""

import asyncio
import ipaddress
import json
import subprocess
import sys
from pathlib import Path

REQUEST_ERRORS = (OSError, ValueError, asyncio.IncompleteReadError)


async def run():
    role = sys.argv[1]
    config = Path("/tmp/m43hop.conf")
    while not config.exists():
        await asyncio.sleep(0.1)
    settings = json.loads(Path("/tmp/hop.json").read_text())
    subprocess.run(
        ["awg-quick", "up", str(config)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )

    measurement = str(ipaddress.IPv4Address(settings["measurement"]))
    prefix = f"{measurement}/32"
    if role == "entry":
        commands = [
            [
                "ip",
                "route",
                "add",
                prefix,
                "dev",
                "m43hop",
                "src",
                settings["entry_tunnel"],
                "metric",
                "10",
            ],
        ]
    else:
        commands = [["ip", "addr", "add", prefix, "dev", "lo"]]
    for command in commands:
        subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

    async def request(reader, writer):
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
            if role == "entry" and head.startswith(b"GET /reading "):
                values = []
                for field in ("latest-handshakes", "transfer"):
                    output = subprocess.check_output(
                        ["awg", "show", "m43hop", field], stderr=subprocess.DEVNULL
                    )
                    rows = [r.split()[1:] for r in output.splitlines()]
                    if field == "latest-handshakes":
                        values.append(max((int(r[0]) for r in rows), default=0))
                    else:
                        values.extend(sum(int(r[i]) for r in rows) for i in (0, 1))
                body = json.dumps(values).encode()
            elif role == "entry" and head.startswith(b"GET /warmup "):
                _, sender = await asyncio.wait_for(
                    asyncio.open_connection(measurement, settings["fetch_port"]), 2
                )
                sender.close()
                body = b"ready"
            elif role == "leaf":
                from_entry = writer.get_extra_info("peername")[0] == settings["entry_tunnel"]
                port = settings["fetch_port"] if from_entry else settings["leaf_target"]
                upstream, sender = await asyncio.open_connection("control", port)
                try:
                    sender.write(b"GET / HTTP/1.0\r\n\r\n")
                    await sender.drain()
                    await upstream.readuntil(b"\r\n\r\n")
                    body = str(ipaddress.ip_address((await upstream.read()).decode())).encode()
                finally:
                    sender.close()
            else:
                return
            writer.write(f"HTTP/1.0 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            await writer.drain()
        except REQUEST_ERRORS:
            return
        finally:
            writer.close()

    host = "m43-hop-entry" if role == "entry" else measurement
    server = await asyncio.start_server(request, host, settings["fetch_port"])
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except Exception as error:
        raise SystemExit(type(error).__name__) from None
