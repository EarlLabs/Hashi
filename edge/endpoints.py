"""Validate bare endpoint addresses without consulting DNS.

WHAT: A dotted hostname pattern and a check for either a hostname or an IP.
WHY:  A dial address must stand alone because the listener port is placed separately.
HOW:  Accept IP literals or a complete lower-case DNS name with bounded labels.
"""

import ipaddress
import re

HOSTNAME = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
                      r"(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")


def is_bare_endpoint(address: str) -> bool:
    try:
        ipaddress.ip_address(address)
    except ValueError:
        return HOSTNAME.fullmatch(address) is not None
    return True
