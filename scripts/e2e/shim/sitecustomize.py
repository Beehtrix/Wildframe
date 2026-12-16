"""Resolver shim for the E2E host stack (scripts/e2e-hoststack.sh).

Every Wildframe container listens on :8000 and the gateway hard-codes
``http://<service-name>:8000`` (AGENTS.md section 16). On the host each service
binds its own loopback address instead, and this shim maps the compose service
names to those addresses inside ``socket.getaddrinfo`` so gateway code,
``JWT_JWKS_URL``, ``CONTENT_SERVICE_URL`` etc. work unchanged and ``/etc/hosts``
is never edited.

The map comes from ``HS_HOSTMAP`` ("name=ip,name=ip"). It is only effective for
loops that go through ``socket.getaddrinfo``: uvloop does NOT, so the stack
runs uvicorn with ``--loop asyncio``. anyio hands in ``bytes`` hosts, which is
why bytes are decoded here.
"""

import os
import socket

_MAP = dict(p.split("=", 1) for p in os.environ.get("HS_HOSTMAP", "").split(",") if "=" in p)
_orig = socket.getaddrinfo


def _getaddrinfo(host, *args, **kwargs):
    name = host.decode("ascii", "ignore") if isinstance(host, (bytes, bytearray)) else host
    return _orig(_MAP.get(name, host), *args, **kwargs)


socket.getaddrinfo = _getaddrinfo
