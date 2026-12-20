"""Validate the selected, merged stand services before starting any containers."""

import json
import sys


def isolated(model, selected):
    services = model["services"]
    return set(services) == set(selected) and all(
        volume.get("type") == "volume"
        for service in services.values()
        for volume in service.get("volumes", [])
    )


if __name__ == "__main__":
    try:
        valid = isolated(json.load(sys.stdin), sys.argv[1:])
    except (ValueError, KeyError, TypeError, AttributeError):
        valid = False
    sys.exit(0 if valid else 1)
