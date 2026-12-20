"""Measure only the disposable endpoint through the supplied synthetic link."""

import sys
import time

sys.path.insert(0, "/opt/prober")
from prober import NotAsked, Refused, through_xray  # noqa: E402

EXPECTED = {"shared": "192.88.99.12", "private": "192.88.99.13", "closed": None}


def check(expected):
    uri = sys.stdin.read()
    for _ in range(3):
        reached, exit_address = through_xray(uri, "http://192.88.99.20:18044/", timeout=4)
        if reached:
            return None if expected is not None and exit_address == expected else "M44_EXIT_CHECK"
        time.sleep(0.5)
    return None if expected is None else "M44_TRANSFER"


if __name__ == "__main__":
    try:
        category = check(EXPECTED[sys.argv[1]])
    except NotAsked:
        category = "M44_CLIENT_START"
    except Refused:
        category = "M44_CLIENT_CONFIG"
    except Exception:
        category = "M44_CLIENT_RUNTIME"
    if category:
        sys.exit(category)
