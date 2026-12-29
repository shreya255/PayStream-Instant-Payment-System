"""Device fingerprints for the fraud check.

The web app keeps a random id in the browser and sends it as X-Device-Id. Without one,
the browser's user agent and its network (/24 for IPv4, /48 for IPv6) stand in. Either
way only a keyed hash is stored, never the raw values, so a stored fingerprint can be
compared with a later one but not turned back into an address or a browser.
"""

import hashlib
import hmac
import ipaddress
import re

from fastapi import Request

from app.config import settings
from app.services.audit import client_ip

_DEVICE_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def _network(ip: str | None) -> str:
    if not ip:
        return "unknown"
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return "unknown"
    prefix = 24 if address.version == 4 else 48
    return str(ipaddress.ip_network(f"{address}/{prefix}", strict=False))


def fingerprint(request: Request | None) -> str | None:
    if request is None:
        return None
    sent = request.headers.get("x-device-id", "")
    if _DEVICE_ID.match(sent):
        source = f"id:{sent}"
    else:
        agent = request.headers.get("user-agent", "")[:300]
        source = f"agent:{agent}|net:{_network(client_ip(request))}"
    key = settings.device_hash_key.encode()
    return hmac.new(key, source.encode(), hashlib.sha256).hexdigest()[:32]
