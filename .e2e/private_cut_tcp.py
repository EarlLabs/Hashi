"""Stop the one deployed Xray process serving the fixture's TCP hop port."""

import json
import os
import signal
from pathlib import Path


def candidate_pid(processes, config_dir):
    matches = []
    for proc in processes.glob("[0-9]*"):
        try:
            args = (proc / "cmdline").read_bytes().split(b"\0")
        except FileNotFoundError:
            continue
        if args[:3] != [b"xray", b"run", b"-config"]:
            continue
        path = Path(os.fsdecode(args[3]))
        if path.parent != config_dir:
            continue
        inbounds = json.loads(path.read_bytes())["inbounds"]
        if len(inbounds) == 1 and inbounds[0]["port"] == 18447:
            matches.append(int(proc.name))
    (pid,) = matches
    return pid


if __name__ == "__main__":
    if not any(os.path.ismount(f"/run/m44-jobs/{role}") for role in ("shared", "private")):
        raise SystemExit("Private stand operation refused.")
    pid = candidate_pid(Path("/proc"), Path("/run/private-stand"))
    os.kill(pid, signal.SIGKILL)
