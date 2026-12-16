"""API Gateway - routing, load balancing, authentication, request hardening."""

import asyncio
import ipaddress
import logging
import time
import uuid
import zlib
from collections.abc import Awaitable
from contextlib import asynccontextmanager
from types import MappingProxyType
from typing import Any, cast

import httpx
import redis.asyncio as redis
from fastapi import HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from wildframe_auth import JWKSUnavailableError, JWTError, verify_token_with_jwks
from starlette.middleware.base import BaseHTTPMiddleware
from wildframe_observability.httpx_tracing import TracingTransport

logger = logging.getLogger(__name__)

# Header names whose values must never appear in logs. Matched
# case-insensitively against any field attached to a LogRecord (covers both
# the formatted message and `extra={...}` payloads).
_REDACTED_HEADERS = frozenset({"authorization", "cookie", "set-cookie"})
_REDACTED_VALUE = "[REDACTED]"
_CONTROL_CHARS = (
    "".join(chr(c) for c in range(32) if c not in (9,)) + "\x7f"  # keep tab, drop the rest
)
_CONTROL_TRANSLATION = str.maketrans({c: "?" for c in _CONTROL_CHARS})

# Headers that must not be forwarded upstream (host is re-set by httpx/ASGI
# servers; the client would otherwise get the gateway's own responses).
_PROXY_AGENT_HEADERS = frozenset({"host", "content-length"})

# Hop-by-hop headers that are connection-scoped and must never be relayed when
# a downstream response is re-wrapped with a byte budget (#466). Mirrors
# _HOP_BY_HOP_HEADERS in app/api/gateway_routes.py (same RFC 9110 set, plus
# "trailer"). "content-length" is added at the call site: the re-wrapped body is
# counted while it streams, so any inherited length would be a lie.
_HOP_BY_HOP_HEADERS = frozenset(
    {
        "transfer-encoding",
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "trailers",
        "upgrade",
    }
)

# Headers whose duplicate occurrences would create auth/routing ambiguity
# (#520): they are rejected outright rather than comma-merged by h11.
_SECURITY_SENSITIVE_HEADERS = frozenset(
    {
        b"authorization",
        b"cookie",
        b"x-request-id",
        b"x-correlation-id",
        b"x-forwarded-for",
        b"x-forwarded-proto",
        b"x-user-id",
    }
)

# Client-supplied headers to strip/rewrite at the edge (#314, #522, #625).
# X-Forwarded-For / X-Real-IP are replaced with trusted values.
# X-User-* identity headers are dropped entirely.
# X-Correlation-ID / X-Request-ID are always regenerated server-side.
#
# X-Age-Verified / X-Is-Minor (#1023): these are the values the age gate reads,
# so a client able to send them is a client that can age-gate itself open. They
# are stripped here and re-asserted by AgeGateMiddleware from the verified
# bearer token, which is the only source the gate accepts.
_STRIP_HEADERS = frozenset(
    {
        "x-forwarded-for",
        "x-real-ip",
        "x-user-id",
        "x-user-email",
        "x-user-roles",
        "x-correlation-id",
        "x-request-id",
        "x-age-verified",
        "x-is-minor",
    }
)


def _sanitize_message(message: str) -> str:
    """Escape log-injection vectors (CR, LF, NUL, control bytes)."""
    if not message:
        return message
    return message.replace("\r", "?").replace("\n", "?").translate(_CONTROL_TRANSLATION)


class HeaderRedactionFilter(logging.Filter):
    """Mask Authorization/Cookie/Set-Cookie values and sanitize messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if msg:
            record.msg = _sanitize_message(msg)
            record.args = ()
        for attr in list(vars(record)):
            if attr.startswith("_"):
                continue
            value = getattr(record, attr, None)
            if isinstance(value, str) and attr.lower() in _REDACTED_HEADERS:
                setattr(record, attr, _REDACTED_VALUE)
        return True


def install_header_redaction() -> None:
    """Attach HeaderRedactionFilter to every existing handler on the root logger.

    Idempotent — safe to call repeatedly (e.g. on app startup).
    """
    filt = HeaderRedactionFilter()
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, HeaderRedactionFilter) for f in handler.filters):
            handler.addFilter(filt)


# Module-level shared AsyncClient for upstream requests (#123).
# Initialized on startup, closed on shutdown. Limits honor settings.
_shared_client: httpx.AsyncClient | None = None

_GLOBAL_BODY_LOCK = asyncio.Lock()
_GLOBAL_BODY_CURRENT = 0
_GLOBAL_STREAM_COUNT = 0


async def _acquire_global_budget(reserve: int) -> bool:
    global _GLOBAL_BODY_CURRENT, _GLOBAL_STREAM_COUNT
    from app.core.settings import settings

    max_bytes = getattr(settings, "GATEWAY_GLOBAL_BODY_BUDGET_BYTES", 50 * 1024 * 1024)
    max_streams = getattr(settings, "GATEWAY_MAX_CONCURRENT_BODIES", 20)
    async with _GLOBAL_BODY_LOCK:
        if _GLOBAL_BODY_CURRENT + reserve > max_bytes:
            return False
        if _GLOBAL_STREAM_COUNT + 1 > max_streams:
            return False
        _GLOBAL_BODY_CURRENT += reserve
        _GLOBAL_STREAM_COUNT += 1
        return True


async def _release_global_budget(reserve: int) -> None:
    global _GLOBAL_BODY_CURRENT, _GLOBAL_STREAM_COUNT
    async with _GLOBAL_BODY_LOCK:
        _GLOBAL_BODY_CURRENT = max(0, _GLOBAL_BODY_CURRENT - reserve)
        _GLOBAL_STREAM_COUNT = max(0, _GLOBAL_STREAM_COUNT - 1)


@asynccontextmanager
async def shared_client_lifespan():
    """Lifespan context for the shared httpx.AsyncClient.

    Creates a single client with connection pooling limits derived from
    settings (UPSTREAM_MAX_CONNECTIONS, UPSTREAM_MAX_KEEPALIVE) and
    timeouts from settings (UPSTREAM_CONNECT_TIMEOUT, UPSTREAM_READ_TIMEOUT,
    UPSTREAM_WRITE_TIMEOUT, UPSTREAM_POOL_TIMEOUT).
    """
    global _shared_client
    from app.core.settings import settings

    limits = httpx.Limits(
        max_connections=settings.UPSTREAM_MAX_CONNECTIONS,
        max_keepalive_connections=settings.UPSTREAM_MAX_KEEPALIVE,
    )
    timeout = httpx.Timeout(
        connect=settings.UPSTREAM_CONNECT_TIMEOUT,
        read=settings.UPSTREAM_READ_TIMEOUT,
        write=settings.UPSTREAM_WRITE_TIMEOUT,
        pool=settings.UPSTREAM_POOL_TIMEOUT,
    )
    # TracingTransport runs each upstream call in a CLIENT span and sends a W3C
    # `traceparent`, so a backend's server span joins the gateway's trace.
    _shared_client = httpx.AsyncClient(
        timeout=timeout,
        transport=TracingTransport(httpx.AsyncHTTPTransport(limits=limits)),
    )
    logger.info(
        "Shared AsyncClient initialized: max_connections=%d, max_keepalive=%d",
        settings.UPSTREAM_MAX_CONNECTIONS,
        settings.UPSTREAM_MAX_KEEPALIVE,
    )
    try:
        yield
    finally:
        if _shared_client:
            await _shared_client.aclose()
            _shared_client = None
            logger.info("Shared AsyncClient closed")


def get_shared_client() -> httpx.AsyncClient:
    """Get the shared AsyncClient instance.

    Raises RuntimeError if called outside of lifespan (client not initialized).
    """
    if _shared_client is None:
        raise RuntimeError("Shared AsyncClient not initialized — call within lifespan")
    return _shared_client


async def _eval_script(client: redis.Redis, script: str, numkeys: int, *args: str) -> Any:
    """Run a Lua script on an async Redis client and return its reply.

    redis-py types ``eval`` as ``Awaitable[str] | str`` because a single command
    mixin backs both the sync and the asyncio client; on ``redis.asyncio.Redis``
    the call always returns a coroutine, so the union is narrowed once here
    instead of at every call site. Values are passed as strings because that is
    the contract redis-py encodes them to anyway (its encoder stringifies ints).
    """
    return await cast("Awaitable[Any]", client.eval(script, numkeys, *args))


class RateLimiter:
    """Independent IP and account limits with burst and concurrency.

    Dimensions:
    global: not enforced at gateway (downstream services handle global caps)
    tenant: single-tenant deployment, no tenant key
    user/account: per JWT sub when authenticated
    IP: per derived real IP always enforced
    device: per X-Device-Id header when present
    """

    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        from app.core.settings import settings

        self.limits = {
            "auth": settings.RATE_LIMIT_AUTH,
            "search": settings.RATE_LIMIT_SEARCH,
            "uploads": settings.RATE_LIMIT_UPLOAD_CREATE,
            "reindex": settings.RATE_LIMIT_REINDEX,
            "default": settings.RATE_LIMIT_DEFAULT,
        }
        self._upload_finalize_limit = settings.RATE_LIMIT_UPLOAD_FINALIZE
        self.burst_limits = {
            "auth": settings.RATE_LIMIT_BURST_AUTH,
            "search": settings.RATE_LIMIT_BURST_SEARCH,
            "uploads": settings.RATE_LIMIT_BURST_UPLOAD_CREATE,
            "reindex": settings.RATE_LIMIT_BURST_REINDEX,
            "default": settings.RATE_LIMIT_BURST_DEFAULT,
        }
        self._burst_upload_finalize = settings.RATE_LIMIT_BURST_UPLOAD_FINALIZE
        self._burst_window = settings.RATE_LIMIT_BURST_WINDOW
        self.concurrency_limits = {
            "auth": settings.RATE_LIMIT_CONCURRENCY_AUTH,
            "search": settings.RATE_LIMIT_CONCURRENCY_SEARCH,
            "uploads": settings.RATE_LIMIT_CONCURRENCY_UPLOAD_CREATE,
            "reindex": settings.RATE_LIMIT_CONCURRENCY_REINDEX,
            "default": settings.RATE_LIMIT_CONCURRENCY_DEFAULT,
        }
        self._concurrency_upload_finalize = settings.RATE_LIMIT_CONCURRENCY_UPLOAD_FINALIZE
        self._lease_ttl_seconds = settings.RATE_LIMIT_LEASE_TTL_SECONDS
        self._window = 60

    _ACQUIRE_LEASE_SCRIPT = """
local key = KEYS[1]
local member = ARGV[1]
local now = tonumber(ARGV[2])
local expiry = tonumber(ARGV[3])
local limit = tonumber(ARGV[4])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now)
if redis.call('ZCARD', key) >= limit then return 0 end
redis.call('ZADD', key, expiry, member)
redis.call('PEXPIRE', key, math.max(1, (expiry - now) * 1000))
return 1
"""
    _RELEASE_LEASE_SCRIPT = "return redis.call('ZREM', KEYS[1], ARGV[1])"

    # Fixed-window increment + TTL in one atomic step (#1116). The previous
    # INCR-then-EXPIRE pair could leave a TTL-less key when the process died
    # between the two commands; such a key 429s that identity forever because
    # the window never resets. EXPIRE NX only sets the TTL when none exists,
    # so renewals mid-window are impossible and a pre-existing TTL-less key
    # (the exact crash artifact) is repaired on the next request.
    _INCREMENT_WINDOW_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if redis.call('TTL', KEYS[1]) < 0 then
  redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
return count
"""

    def _get_limit(self, service: str, path: str = "") -> int:
        if service == "uploads" and path.endswith(("/complete", "/abort")):
            return self._upload_finalize_limit
        if path.endswith("/reindex"):
            from app.core.settings import settings

            return self.limits.get("reindex", settings.RATE_LIMIT_REINDEX)
        return self.limits.get(service, self.limits["default"])

    def _get_burst_limit(self, service: str, path: str = "") -> int | None:
        if service == "uploads" and path.endswith(("/complete", "/abort")):
            return self._burst_upload_finalize
        if path.endswith("/reindex"):
            return self.burst_limits.get("reindex")
        if service in ("search", "uploads", "auth"):
            return self.burst_limits.get(service)
        return None

    def _get_concurrency_limit(self, service: str, path: str = "") -> int | None:
        if service == "uploads" and path.endswith(("/complete", "/abort")):
            return self._concurrency_upload_finalize
        if path.endswith("/reindex"):
            return self.concurrency_limits.get("reindex")
        if service in ("search", "uploads", "auth"):
            return self.concurrency_limits.get(service)
        return None

    async def _check_key(self, key: str, limit: int, window: int, service: str) -> bool:
        try:
            # Atomic INCR + TTL guarantee (#1116): a crash between the old
            # INCR and EXPIRE pair left a TTL-less key, permanently 429ing
            # that identity. The script also repairs any TTL-less key that
            # already exists (EXPIRE runs whenever TTL < 0).
            count = int(
                await _eval_script(self.redis, self._INCREMENT_WINDOW_SCRIPT, 1, key, str(window))
            )
        except Exception:  # noqa: BLE001
            if service == "auth":
                logger.warning("Rate limiter Redis error for %s; denying request", service)
                return False
            logger.warning("Rate limiter Redis error for %s; allowing request", service)
            return True
        return count <= limit

    async def _check_dual(
        self,
        ip: str,
        service: str,
        path: str = "",
        account_id: str | None = None,
        device_id: str | None = None,
    ) -> bool:
        limit = self._get_limit(service, path)
        if not await self._check_key(f"rate_limit:ip:{ip}:{service}", limit, self._window, service):
            return False
        if account_id and not await self._check_key(
            f"rate_limit:account:{account_id}:{service}",
            limit,
            self._window,
            service,
        ):
            return False
        if device_id and not await self._check_key(
            f"rate_limit:device:{device_id}:{service}", limit, self._window, service
        ):
            return False
        burst_limit = self._get_burst_limit(service, path)
        if burst_limit is not None:
            if not await self._check_key(
                f"rate_limit:burst:ip:{ip}:{service}",
                burst_limit,
                self._burst_window,
                service,
            ):
                return False
            if account_id and not await self._check_key(
                f"rate_limit:burst:account:{account_id}:{service}",
                burst_limit,
                self._burst_window,
                service,
            ):
                return False
            if device_id and not await self._check_key(
                f"rate_limit:burst:device:{device_id}:{service}",
                burst_limit,
                self._burst_window,
                service,
            ):
                return False
        return True

    def _concurrency_keys(
        self,
        ip: str,
        service: str,
        path: str,
        account_id: str | None,
        device_id: str | None,
    ) -> tuple[int | None, list[str]]:
        limit = self._get_concurrency_limit(service, path)
        if limit is None:
            return None, []
        keys = [f"rate_limit:inflight:ip:{ip}:{service}"]
        if account_id:
            keys.append(f"rate_limit:inflight:account:{account_id}:{service}")
        if device_id:
            keys.append(f"rate_limit:inflight:device:{device_id}:{service}")
        return limit, keys

    async def acquire_rate_limits(
        self,
        ip: str,
        service: str,
        path: str = "",
        account_id: str | None = None,
        device_id: str | None = None,
    ) -> tuple[bool, str | None]:
        if not await self._check_dual(ip, service, path, account_id, device_id):
            return False, None
        limit, keys = self._concurrency_keys(ip, service, path, account_id, device_id)
        if limit is None:
            return True, None
        lease_id = uuid.uuid4().hex
        now = int(time.time())
        # Was max(60, RATE_LIMIT_CONCURRENCY_WINDOW * 12), which described a
        # window but produced a TTL. At the default window of 5 that is 60s, so
        # this is behaviour-preserving; the setting is now named for what it is.
        lease_seconds = self._lease_ttl_seconds
        expiry = now + lease_seconds
        acquired: list[str] = []
        try:
            for key in keys:
                result = await _eval_script(
                    self.redis,
                    self._ACQUIRE_LEASE_SCRIPT,
                    1,
                    key,
                    lease_id,
                    str(now),
                    str(expiry),
                    str(limit),
                )
                if not result:
                    await self.release_concurrency_lease(lease_id, acquired)
                    return False, None
                acquired.append(key)
        except Exception:  # noqa: BLE001
            await self.release_concurrency_lease(lease_id, acquired)
            if service == "auth":
                logger.warning("Rate limiter Redis lease error for %s; denying request", service)
                return False, None
            logger.warning("Rate limiter Redis lease error for %s; allowing request", service)
            return True, None
        return True, lease_id

    async def release_concurrency_lease(self, lease_id: str, keys: list[str]) -> None:
        for key in keys:
            try:
                await _eval_script(self.redis, self._RELEASE_LEASE_SCRIPT, 1, key, lease_id)
            except Exception:  # noqa: BLE001
                logger.warning("Failed to release in-flight rate-limit lease")

    async def release_rate_limits(
        self,
        lease_id: str,
        ip: str,
        service: str,
        path: str = "",
        account_id: str | None = None,
        device_id: str | None = None,
    ) -> None:
        _, keys = self._concurrency_keys(ip, service, path, account_id, device_id)
        await self.release_concurrency_lease(lease_id, keys)

    async def check_rate_limits(
        self,
        ip: str,
        service: str,
        path: str = "",
        account_id: str | None = None,
        device_id: str | None = None,
    ) -> bool:
        return await self._check_dual(ip, service, path, account_id, device_id)

    async def check_rate_limit(self, *args, **kwargs) -> bool:
        ip = kwargs.pop("ip", None)
        account_id = kwargs.pop("account_id", None)
        device_id = kwargs.pop("device_id", None)
        user_id_kw = kwargs.pop("user_id", None)
        if account_id is None and user_id_kw is not None:
            account_id = user_id_kw
        service_kw = kwargs.pop("service", None)
        path_kw = kwargs.pop("path", "")

        if ip is not None or account_id is not None or device_id is not None:
            if service_kw is not None:
                service = service_kw
            elif len(args) >= 1:
                service = args[0]
            else:
                raise TypeError("service required")
            if path_kw != "" or "path" in kwargs:
                path = path_kw
            elif len(args) >= 2:
                path = args[1]
            else:
                path = ""
            if ip is None:
                ip = "unknown"
            return await self._check_dual(ip, service, path, account_id, device_id)
        user_id = None
        service = None
        path = ""
        if len(args) >= 1:
            user_id = args[0]
        if len(args) >= 2:
            service = args[1]
        if len(args) >= 3:
            path = args[2]
        if service_kw is not None:
            service = service_kw
        if path_kw != "":
            path = path_kw
        if user_id is None or service is None:
            return True
        limit = self._get_limit(service, path)
        key = f"rate_limit:{user_id}:{service}"
        return await self._check_key(key, limit, self._window, service)


def _trusted_proxies() -> list[str]:
    from app.core.settings import settings

    raw = getattr(settings, "TRUSTED_PROXIES", "") or ""
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str):
        return [p.strip() for p in raw.split(",") if p.strip()]
    return []


def _is_trusted_ip(ip_str: str, trusted: list[str]) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    for entry in trusted:
        entry = entry.strip()
        if not entry:
            continue
        if "/" in entry:
            try:
                net = ipaddress.ip_network(entry, strict=False)
                if ip in net:
                    return True
            except ValueError:
                continue
        else:
            try:
                if ip == ipaddress.ip_address(entry):
                    return True
            except ValueError:
                # A malformed entry is skipped, exactly like a malformed CIDR
                # above. This branch used to fall back to a literal `ip_str ==
                # entry` comparison, but that is unreachable: reaching here
                # means `entry` failed to parse, and `ip_str` is only in scope
                # because it already parsed at the top of the function, so
                # `entry == ip_str` would have parsed too (#886).
                continue
    return False


def _derive_real_ip(socket_ip: str, xff_header: str | None) -> str:
    from app.core.settings import settings

    trust_proxy = bool(getattr(settings, "TRUST_PROXY", False))
    if not trust_proxy:
        return socket_ip
    trusted = _trusted_proxies()
    is_peer_trusted = True if not trusted else _is_trusted_ip(socket_ip, trusted)
    if not is_peer_trusted:
        return socket_ip
    if not xff_header:
        return socket_ip
    parts = [p.strip() for p in xff_header.split(",") if p.strip()]
    if not parts:
        return socket_ip
    for ip in reversed(parts):
        if not trusted:
            try:
                ipaddress.ip_address(ip)
                return ip
            except ValueError:
                continue
        else:
            if not _is_trusted_ip(ip, trusted):
                try:
                    ipaddress.ip_address(ip)
                    return ip
                except ValueError:
                    continue
    return socket_ip


class HeaderSanitizerMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        socket_ip = request.client.host if request.client else "unknown"
        existing_xff = request.headers.get("x-forwarded-for")
        real_ip = _derive_real_ip(socket_ip, existing_xff)
        new_headers = {}
        for key, value in request.headers.items():
            if key.lower() in _STRIP_HEADERS:
                continue
            new_headers[key] = value
        new_headers["x-forwarded-for"] = real_ip
        new_headers["x-real-ip"] = real_ip
        scope = dict(request.scope)
        scope["headers"] = [(k.lower().encode(), v.encode()) for k, v in new_headers.items()]
        if hasattr(request, "_headers"):
            del request._headers
        request.scope = scope
        response = await call_next(request)
        return response


class _DeflateDecompressor:
    def __init__(self) -> None:
        self._obj = zlib.decompressobj()
        self._tried_raw = False

    def decompress(self, data: bytes, max_length: int = 2**31 - 1) -> bytes:
        if self._obj.eof:
            raise ValueError("Trailing data after compressed stream")
        try:
            result = self._obj.decompress(data, max_length)
        except zlib.error as exc:
            if not self._tried_raw and "incorrect header" in str(exc).lower():
                self._tried_raw = True
                self._obj = zlib.decompressobj(-15)
                result = self._obj.decompress(data, max_length)
            else:
                raise
        if self._obj.unused_data:
            raise ValueError("Trailing data after compressed stream")
        return result

    @property
    def unconsumed_tail(self) -> bytes:
        return self._obj.unconsumed_tail

    @property
    def unused_data(self) -> bytes:
        return self._obj.unused_data

    @property
    def eof(self) -> bool:
        return self._obj.eof

    def flush(self) -> bytes:
        try:
            return self._obj.flush()
        except Exception:
            return b""


def _create_decompressor(encoding: str):
    enc = encoding.strip().lower()
    if enc == "gzip":
        return zlib.decompressobj(31)
    if enc == "deflate":
        return _DeflateDecompressor()
    if enc == "br":
        return None
    return None


def _decompress_chunk(decompressor, chunk: bytes, max_output_bytes: int | None = None) -> bytes:
    if decompressor is None:
        return b""
    if max_output_bytes is None:
        if hasattr(decompressor, "decompress"):
            return cast(bytes, decompressor.decompress(chunk))
        if hasattr(decompressor, "process"):
            return cast(bytes, decompressor.process(chunk))
        return b""
    if not hasattr(decompressor, "unconsumed_tail") or not hasattr(decompressor, "eof"):
        raise ValueError("Compressed encoding does not support bounded decompression")
    if decompressor.eof:
        raise ValueError("Trailing data after compressed stream")

    output: list[bytes] = []
    produced = 0
    pending = chunk
    while pending:
        remaining = max_output_bytes - produced
        decoded = decompressor.decompress(pending, max(1, remaining + 1))
        if len(decoded) > remaining:
            raise ValueError("Decompressed body exceeds limit")
        output.append(decoded)
        produced += len(decoded)
        next_pending = decompressor.unconsumed_tail
        if not next_pending:
            break
        if next_pending == pending and not decoded:
            raise ValueError("Compressed stream made no progress")
        pending = next_pending
    if getattr(decompressor, "unused_data", b""):
        raise ValueError("Trailing data after compressed stream")
    return b"".join(output)


def _validate_decompressor_complete(decompressor) -> None:
    if decompressor is not None and not decompressor.eof:
        raise ValueError("Incomplete compressed stream")


class BodyLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        from app.core.settings import settings

        self.max_request_body = settings.MAX_REQUEST_BODY_SIZE
        self.max_response_body = settings.MAX_RESPONSE_BODY_SIZE
        self.max_header_count = settings.MAX_HEADER_COUNT
        self.max_header_field_size = settings.MAX_HEADER_FIELD_SIZE
        self.max_header_total_size = settings.MAX_HEADER_TOTAL_SIZE
        self.max_multipart_body = settings.MAX_REQUEST_BODY_SIZE * 2
        self.chunk_size = getattr(settings, "GATEWAY_BODY_STREAM_CHUNK_SIZE", 65536)

    async def dispatch(self, request: Request, call_next):
        header_count = len(request.headers)
        if header_count > self.max_header_count:
            return Response(
                content=f"Too many headers: {header_count} > {self.max_header_count}",
                status_code=431,
                headers={"X-Request-ID": request.headers.get("x-request-id", "")},
            )
        total_header_size = 0
        for k, v in request.headers.items():
            if len(k) > self.max_header_field_size or len(v) > self.max_header_field_size:
                return Response(
                    content=f"Header field too large (max {self.max_header_field_size})",
                    status_code=431,
                    headers={"X-Request-ID": request.headers.get("x-request-id", "")},
                )
            total_header_size += len(k) + len(v)
            if total_header_size > self.max_header_total_size:
                return Response(
                    content=f"Total header size too large (max {self.max_header_total_size})",
                    status_code=431,
                    headers={"X-Request-ID": request.headers.get("x-request-id", "")},
                )
        _seen: dict[bytes, int] = {}
        for raw_k, _ in request.headers.raw:
            lowered = raw_k.lower()
            if lowered in _SECURITY_SENSITIVE_HEADERS:
                _seen[lowered] = _seen.get(lowered, 0) + 1
                if _seen[lowered] > 1:
                    return Response(
                        content=f"Duplicate header not allowed: {lowered.decode('latin-1')}",
                        status_code=400,
                        headers={"X-Request-ID": request.headers.get("x-request-id", "")},
                    )
        content_type = request.headers.get("content-type", "").lower()
        is_multipart = content_type.startswith("multipart/")
        service = request.url.path.strip("/").split("/")[0] if request.url.path.strip("/") else ""
        body_limit = (
            self.max_multipart_body
            if (is_multipart or service == "uploads")
            else self.max_request_body
        )
        content_length = request.headers.get("content-length")
        cl: int | None = None
        if content_length:
            try:
                cl = int(content_length)
                if cl > body_limit:
                    return Response(
                        content=f"Request body too large: {cl} > {body_limit}",
                        status_code=413,
                        headers={"X-Request-ID": request.headers.get("x-request-id", "")},
                    )
            except ValueError:
                cl = None
        raw_enc = request.headers.get("content-encoding", "")
        enc = ""
        is_compressed = False
        if raw_enc:
            low = raw_enc.strip().lower()
            parts = [part.strip() for part in low.split(",") if part.strip()]
            if len(parts) != 1:
                return Response("Stacked content encodings are not supported", status_code=415)
            enc = parts[0]
            if enc not in ("identity", "gzip", "deflate"):
                return Response("Content encoding is not supported", status_code=415)
            # "br" is not in this tuple because the allowlist above already
            # rejected it with 415 -- a brotli-encoded request can never reach
            # here, so naming it suggested a path that does not exist.
            is_compressed = enc != "identity"
        method = request.method
        has_body = method in ("POST", "PUT", "PATCH", "DELETE") or cl is not None
        if (
            has_body
            and request.headers.get("content-length") is None
            and method in ("POST", "PUT", "PATCH")
        ):
            has_body = True
        reserve = 0
        acquired = False
        if has_body:
            reserve = cl if cl is not None else body_limit
            if reserve:
                acquired = await _acquire_global_budget(reserve)
                if not acquired:
                    return Response(
                        content="Global body budget exceeded",
                        status_code=429,
                        headers={"X-Request-ID": request.headers.get("x-request-id", "")},
                    )
        try:
            original_stream = request.stream
            limit = body_limit
            decompressor = _create_decompressor(enc) if is_compressed else None
            decompressed_total = 0

            async def bounded_stream():
                nonlocal decompressed_total
                total = 0
                async for chunk in original_stream():
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > limit:
                        raise ValueError(f"Request body exceeds limit: {total} > {limit}")
                    if is_compressed:
                        if decompressor is not None:
                            try:
                                out = _decompress_chunk(
                                    decompressor, chunk, limit - decompressed_total
                                )
                            except Exception as exc:
                                raise ValueError(f"Invalid compressed body: {exc}") from exc
                            decompressed_total += len(out)
                            if decompressed_total > limit:
                                raise ValueError(
                                    f"Decompressed body exceeds limit: {decompressed_total} > {limit}"
                                )
                        else:
                            raise ValueError(
                                "Compressed encoding does not support bounded decompression"
                            )
                    yield chunk
                if is_compressed and decompressor is not None:
                    try:
                        _validate_decompressor_complete(decompressor)
                    except Exception as exc:
                        raise ValueError(f"Invalid compressed body: {exc}") from exc

            request.stream = bounded_stream  # type: ignore[method-assign]

            try:
                response = await call_next(request)
            except ValueError as exc:
                msg = str(exc)
                if (
                    "exceeds limit" in msg
                    or "decompression bomb" in msg
                    or "Decompressed body" in msg
                    or "Invalid compressed" in msg
                ):
                    return Response(
                        content=msg,
                        status_code=413,
                        headers={"X-Request-ID": request.headers.get("x-request-id", "")},
                    )
                raise
            try:
                if request.headers.get("authorization"):
                    response.headers["Cache-Control"] = "private, no-store"
            except Exception:  # noqa: BLE001, S110
                pass
            if isinstance(response, StreamingResponse):
                return self._stream_response_with_limit(response)
            if hasattr(response, "body") and response.body is not None:
                body_len = len(response.body)
                if body_len > self.max_response_body:
                    return Response(
                        content=f"Response body too large: {body_len} > {self.max_response_body}",
                        status_code=502,
                        headers={"X-Request-ID": request.headers.get("x-request-id", "")},
                    )
            # Passed through untouched, so the downstream response keeps its
            # exact raw headers (names, casing, duplicate fields) — rebuilding
            # it here is what used to collapse them.
            return response
        finally:
            if acquired and reserve:
                await _release_global_budget(reserve)

    def _stream_response_with_limit(self, response: StreamingResponse) -> StreamingResponse:
        max_body = self.max_response_body
        orig = response.body_iterator

        async def limited():
            total = 0
            async for chunk in orig:
                if isinstance(chunk, bytes):
                    chunk_bytes = chunk
                elif isinstance(chunk, str):
                    chunk_bytes = chunk.encode()
                else:
                    chunk_bytes = bytes(chunk)
                total += len(chunk_bytes)
                if total > max_body:
                    raise ValueError(f"Response body exceeds limit: {total} > {max_body}")
                yield chunk_bytes

        # Carry the original raw headers over verbatim so exact header names
        # and duplicate fields (e.g. repeated Set-Cookie) survive the re-wrap;
        # dict(response.headers) would collapse them. Hop-by-hop headers and
        # content-length are dropped: the body is re-counted as it streams and
        # the budget can abort it mid-flight, so any inherited length is a lie.
        excluded_headers = _HOP_BY_HOP_HEADERS | {"content-length"}
        limited_response = StreamingResponse(
            content=limited(),
            status_code=response.status_code,
            media_type=response.media_type,
            background=response.background,
        )
        limited_response.raw_headers = [
            (name, value)
            for name, value in response.raw_headers
            if name.decode("latin-1").lower() not in excluded_headers
        ]
        return limited_response


class ServiceRegistry:
    """Registry of backend services."""

    # Inside the Docker network each service is reachable on the port its
    # container actually listens on. The dev compose files map host
    # ports 8003/8004 to the content/streaming containers, but inside the
    # network every service's uvicorn binds 8000 (the Dockerfile CMD or the
    # compose command override with no --port flag).
    SERVICES: MappingProxyType[str, str] = MappingProxyType(
        {
            "auth": "http://auth-service:8000",
            "users": "http://user-service:8000",
            "content": "http://content-service:8000",
            "streaming": "http://streaming-service:8000",
            "search": "http://search-service:8000",
            "recommendations": "http://recommendation-service:8000",
            "billing": "http://billing-service:8000",
            "analytics": "http://analytics-service:8000",
            "notifications": "http://notification-service:8000",
            "media": "http://media-pipeline:8000",
            "admin": "http://admin-service:8000",
            "creators": "http://creators-service:8000",
            "moderation": "http://moderation-service:8000",
            "uploads": "http://uploads-service:8000",
        }
    )

    @classmethod
    def get_service_url(cls, service: str) -> str | None:
        """Get service URL by name."""
        return cls.SERVICES.get(service)

    @classmethod
    def route_request(cls, path: str) -> tuple[str | None, str]:
        """Route request path to appropriate service."""
        # `str.split` always returns at least one element ("" -> [""]), so
        # `parts` is never empty and an emptiness guard here is unreachable.
        # An empty path yields parts == [""], which falls through to the
        # ordinary "unknown service" answer below (#886).
        parts = path.strip("/").split("/")

        service = parts[0]
        remaining_path = "/" + "/".join(parts[1:]) if len(parts) > 1 else "/"
        url = cls.get_service_url(service)

        return url, remaining_path


class AuthenticationMiddleware:
    """Authentication middleware for API Gateway."""

    PUBLIC_PATHS: frozenset[str] = frozenset(
        {
            "/auth/register",
            "/auth/login",
            "/health",
            "/ready",
            "/gateway/health",
            "/gateway/ready",
        }
    )

    def __init__(self, *, jwks_url: str, audience: str, issuer: str):
        self.jwks_url = jwks_url
        self.audience = audience
        self.issuer = issuer

    async def verify_token(self, request: Request) -> dict | None:
        """Verify a bearer JWT with the shared RS256/JWKS verifier."""
        auth_header = request.headers.get("Authorization")
        if not auth_header:
            return None

        try:
            scheme, token = auth_header.split()
            if scheme.lower() != "bearer":
                return None

            # The gateway only extracts optional identity for rate limiting and
            # routing context. The shared verifier enforces RS256, required claims,
            # and bounded JWKS rotation refreshes.
            return await verify_token_with_jwks(
                token,
                audience=self.audience,
                issuer=self.issuer,
                url=self.jwks_url,
                leeway=60,
            )
        except (JWTError, JWKSUnavailableError, ValueError, TypeError):
            # Invalid/expired tokens and temporary JWKS failures must not make the
            # transparent proxy itself reject downstream requests; upstream services
            # remain the authorization boundary.
            logger.warning("Token verification failed", exc_info=True)
            return None

    async def __call__(self, request: Request) -> dict | None:
        """Middleware to check authentication on protected routes."""
        request_path = request.url.path.rstrip("/") or "/"

        # Docs paths are deliberately absent from PUBLIC_PATHS, so they fall
        # through to the token check and are anonymous-unreachable in every
        # environment. A `if is_docs_path and ENVIRONMENT == "production":
        # pass` branch used to sit here: it read as a production exemption but
        # had no effect, so it was removed as dead code (#808). Note this
        # method is not installed via add_middleware() -- the control that
        # actually withholds docs from the production surface is the
        # docs_url=None wiring in app/main.py, asserted at the HTTP surface by
        # test_create_app_withholds_docs_in_production.
        if any(
            request_path == path or request_path.startswith(f"{path}/")
            for path in self.PUBLIC_PATHS
        ):
            return None

        # Verify token for protected routes.
        token_payload = await self.verify_token(request)
        if not token_payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing authentication token",
                headers={"WWW-Authenticate": "Bearer"},
            )

        return token_payload


class LoadBalancer:
    """Simple load balancer for service replicas."""

    async def get_healthy_instance(self, service: str) -> str | None:
        """Get healthy instance of a service."""
        url = ServiceRegistry.get_service_url(service)
        if not url:
            return None

        # Check health
        async with httpx.AsyncClient(timeout=2.0) as client:
            try:
                response = await client.get(f"{url}/health")
                if response.status_code == 200:
                    return url
            except Exception:  # noqa: BLE001
                logger.warning("Health check failed for %s", service)

        return None


async def get_current_user(request: Request) -> dict:
    """Dependency to get current authenticated user.

    Reads the bearer token from the Authorization header and validates it.
    Used by gateway routes that need to know the caller. For routes that
    should bypass auth (public paths) use a different dependency.
    """
    from .main import auth_middleware  # late import: set in startup

    assert auth_middleware is not None, "auth_middleware initialised on startup"

    token_payload = await auth_middleware.verify_token(request)
    if not token_payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    return token_payload


async def get_optional_user(request: Request) -> dict | None:
    """Optional auth dependency.

    Returns the verified token payload when a valid bearer token is present,
    otherwise None. Never raises - used by the transparent gateway proxy so
    public catalog reads work without a token while authenticated services
    upstream enforce their own auth.
    """
    from .main import auth_middleware  # late import: set in startup

    assert auth_middleware is not None, "auth_middleware initialised on startup"

    return await auth_middleware.verify_token(request)


class AgeGateMiddleware(BaseHTTPMiddleware):
    """The age gate, on the request path (#1023).

    Replaces `age_middleware`, which was a pass-through that set `Vary` and
    never called `check_age_gate` -- and was not registered in `create_app`
    either. So `/maturity/*`, `/purchase` and `/content/restricted` were not
    age-gated at runtime while 16 unit tests called `check_age_gate` directly
    and passed. A unit test cannot see that; see test_age_gate_wiring.py.

    The claim comes from the **verified bearer token** and nowhere else. The
    JWT decode is real (the docstring's "in prod" deferral was stale): it uses
    the same shared JWKS verifier as `AuthenticationMiddleware`, so it adds no
    crypto of its own.

    Policy chosen for the two questions the owner left open -- both are
    deliberately the conservative reading and both are reversible in one place:

    1. **Absent claim -> refused.** An unknown age is treated as a gate hit.
    2. **Client-asserted claim -> refused.** `X-Age-Verified` is stripped at
       the edge, so a forged header is not proof and cannot be forwarded to an
       upstream that might trust it. What the upstream finally receives is the
       value derived from the token, which replaces any client value.

    Consequence, stated plainly: auth-service does not currently put
    `age_verified` / `is_minor` in the access token (POST /age/verify returns
    them in a response body that nothing mints into a token), so until it does,
    every age-restricted request is refused. That is the fail-closed default,
    not an accident; relaxing it is a one-line change to
    `age_claim_from_token` once the owner decides the policy.
    """

    def __init__(self, app):
        super().__init__(app)
        from app.core.settings import settings

        self._jwks_url = settings.JWT_JWKS_URL
        self._audience = settings.JWT_AUDIENCE
        self._issuer = settings.JWT_ISSUER

    async def _verified_claims(self, request: Request) -> dict | None:
        """Verify the bearer token, or return None.

        None means "no usable claim", for every reason: no header, a non-bearer
        scheme, a bad token, or JWKS being unreachable. All of them fail
        closed at the gate below; none of them raise into the request path.
        """
        auth_header = request.headers.get("Authorization")
        if not auth_header:
            return None
        try:
            scheme, token = auth_header.split()
            if scheme.lower() != "bearer":
                return None
            return await verify_token_with_jwks(
                token,
                audience=self._audience,
                issuer=self._issuer,
                url=self._jwks_url,
                leeway=60,
            )
        except (JWTError, JWKSUnavailableError, ValueError, TypeError):
            # Same posture as AuthenticationMiddleware.verify_token: an
            # unverifiable token is not an error here, it is an absent claim.
            logger.warning("Age gate token verification failed", exc_info=True)
            return None

    async def dispatch(self, request: Request, call_next):
        from app.core.age_gate import age_claim_from_token, check_age_gate, is_age_restricted

        if not is_age_restricted(request.url.path):
            return await call_next(request)

        claims = await self._verified_claims(request)
        x_age_verified, x_is_minor = age_claim_from_token(claims)
        try:
            check_age_gate(
                request,
                x_age_verified=x_age_verified,
                x_is_minor=x_is_minor,
                # Jurisdiction is a caller hint: it only reaches a log line
                # today (see the KNOWN GAP on JURISDICTION_MINOR_AGE) and is
                # not used to grant or refuse access.
                x_jurisdiction=request.headers.get("X-Jurisdiction"),
            )
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

        # check_age_gate has already refused everything that is not exactly
        # "true", so reaching here means the token carried a verified claim.
        # A missing minor claim is stated explicitly ("false") rather than left
        # as a silent "unknown" downstream, and the value the upstream finally
        # sees is the one derived here -- never the client's, which the edge
        # has already stripped.
        self._assert_claim_upstream(
            request, cast(str, x_age_verified), x_is_minor if x_is_minor is not None else "false"
        )

        response = await call_next(request)
        # Only where it means something: a response to an age-restricted path
        # varies by jurisdiction and age claim.
        response.headers["Vary"] = "X-Jurisdiction, X-Age-Verified"
        return response

    @staticmethod
    def _assert_claim_upstream(request: Request, verified: str, is_minor: str) -> None:
        """Replace any age headers on the request with the gateway's own.

        HeaderSanitizerMiddleware already removed the client's copies (it runs
        outside this middleware); the filter here makes the "whatever arrives
        upstream is ours" property local to the gate as well.
        """
        headers = [
            (k, v)
            for k, v in request.scope["headers"]
            if k.lower() not in (b"x-age-verified", b"x-is-minor")
        ]
        headers.append((b"x-age-verified", verified.encode()))
        headers.append((b"x-is-minor", is_minor.encode()))
        request.scope["headers"] = headers
        if hasattr(request, "_headers"):
            del request._headers
