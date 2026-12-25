"""Hardening HTTP, CSRF, Origin/Referer, Trusted Proxies, Rate Limit e Cotas (Marco 11).

100% stdlib Python — zero dependências externas.
"""
from __future__ import annotations

import hmac
import ipaddress
import math
import os
import threading
import time
from collections import OrderedDict, deque
from typing import Any
from urllib.parse import urlparse

DEFAULT_TRUSTED_PROXIES = "127.0.0.1,::1"
MUTATION_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Rotas de auth que são chamadas SEM sessão prévia (ainda passam por Origin/Referer e rate limit)
CSRF_EXEMPT_AUTH_PATHS = frozenset({
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/bootstrap",
    "/api/auth/reset-password",
})

CSP_HEADER_VALUE = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "worker-src 'self' blob:; "
    "child-src 'self' blob:; "
    "img-src 'self' data: blob: https://tile.openstreetmap.org https://*.tile.openstreetmap.org https://*.tile.opentopomap.org https://server.arcgisonline.com https://*.basemaps.cartocdn.com; "
    "connect-src 'self' blob: https://tile.openstreetmap.org https://*.tile.openstreetmap.org https://*.tile.opentopomap.org https://server.arcgisonline.com https://*.basemaps.cartocdn.com; "
    "font-src 'self' data:; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)

_LOCKOUT_THRESHOLD = 5
_LOCKOUT_BACKOFF_S = (30, 60, 120, 300, 900)

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        return max(minimum, val)
    except ValueError:
        return default


def resolve_rate_limit_enabled(auth_mode: str) -> bool:
    raw = (os.environ.get("RADIOPLAN_RATE_LIMIT_ENABLED") or "").strip().lower()
    if not raw:
        return auth_mode == "multiuser"
    return raw in ("1", "true", "yes", "on")


def resolve_auth_rate_limit() -> tuple[int, int]:
    return (
        _env_int("RADIOPLAN_AUTH_RATE_LIMIT_MAX", 10, minimum=1),
        _env_int("RADIOPLAN_AUTH_RATE_LIMIT_WINDOW_S", 900, minimum=1),
    )


def resolve_heavy_rate_limit() -> tuple[int, int]:
    return (
        _env_int("RADIOPLAN_HEAVY_RATE_LIMIT_MAX", 30, minimum=1),
        _env_int("RADIOPLAN_HEAVY_RATE_LIMIT_WINDOW_S", 60, minimum=1),
    )


def resolve_job_limits() -> tuple[int, int]:
    return (
        _env_int("RADIOPLAN_MAX_ACTIVE_JOBS_PER_USER", 1, minimum=1),
        _env_int("RADIOPLAN_MAX_GLOBAL_ACTIVE_JOBS", 2, minimum=1),
    )


def resolve_user_quotas() -> dict[str, int]:
    return {
        "sites": _env_int("RADIOPLAN_USER_MAX_SITES", 100, minimum=1),
        "links": _env_int("RADIOPLAN_USER_MAX_LINKS", 100, minimum=1),
        "coverages": _env_int("RADIOPLAN_USER_MAX_COVERAGES", 30, minimum=1),
        "combined": _env_int("RADIOPLAN_USER_MAX_COMBINED", 20, minimum=1),
        "antennas": _env_int("RADIOPLAN_USER_MAX_ANTENNAS", 30, minimum=1),
    }


def parse_trusted_proxies(raw: str | None = None) -> tuple[IPNetwork, ...]:
    src = raw if raw is not None else os.environ.get("RADIOPLAN_TRUSTED_PROXIES", DEFAULT_TRUSTED_PROXIES)
    nets: list[IPNetwork] = []
    for part in (src or "").split(","):
        item = part.strip()
        if not item:
            continue
        try:
            nets.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            continue
    return tuple(nets)


def is_trusted_proxy(ip_str: str | None, networks: tuple[IPNetwork, ...]) -> bool:
    if not ip_str or not networks:
        return False
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return False
    return any(addr in net for net in networks)


def extract_client_ip(
    remote_host: str | None,
    x_forwarded_for: str | None,
    trusted_proxies: tuple[IPNetwork, ...],
) -> str:
    """Extrai IP real do cliente percorrendo X-Forwarded-For right-to-left (C4).

    Se remote_host não estiver em trusted_proxies, ignora completamente XFF.
    """
    host = (remote_host or "").strip()
    if not host or not is_trusted_proxy(host, trusted_proxies) or not x_forwarded_for:
        return host

    hops: list[str] = []
    for part in x_forwarded_for.split(","):
        cand = part.strip()
        if not cand:
            continue
        try:
            ipaddress.ip_address(cand)
            hops.append(cand)
        except ValueError:
            continue

    if not hops:
        return host

    # Percorre right-to-left e para no 1º IP fora da lista de proxies confiáveis
    for ip_cand in reversed(hops):
        if not is_trusted_proxy(ip_cand, trusted_proxies):
            return ip_cand
    return hops[0]


def is_https_request(
    scheme: str | None,
    remote_host: str | None,
    x_forwarded_proto: str | None,
    trusted_proxies: tuple[IPNetwork, ...],
    cookie_secure: bool = False,
) -> bool:
    """Determina se a resposta deve incluir HSTS (C4)."""
    if cookie_secure:
        return True
    if (scheme or "").lower() == "https":
        return True
    if x_forwarded_proto and is_trusted_proxy(remote_host, trusted_proxies):
        first_proto = x_forwarded_proto.split(",")[0].strip().lower()
        if first_proto == "https":
            return True
    return False


def normalize_origin(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip()
    if not s or s.lower() == "null":
        return None
    try:
        parsed = urlparse(s)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def parse_allowed_origins(raw: str | None = None) -> frozenset[str]:
    src = raw if raw is not None else (os.environ.get("RADIOPLAN_ALLOWED_ORIGINS") or "")
    out: set[str] = set()
    for part in src.split(","):
        norm = normalize_origin(part)
        if norm:
            out.add(norm)
    return frozenset(out)


def check_origin_or_referer(
    origin: str | None,
    referer: str | None,
    allowed_origins: frozenset[str],
) -> bool:
    """Valida Origin (preferencial) ou Referer (fallback) contra allowed_origins (C1)."""
    if not allowed_origins:
        return True
    if origin is not None and origin.strip() != "":
        norm = normalize_origin(origin)
        return norm is not None and norm in allowed_origins
    if referer is not None and referer.strip() != "":
        norm = normalize_origin(referer)
        return norm is not None and norm in allowed_origins
    return False


def verify_csrf_token(expected: str | None, provided: str | None) -> bool:
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected, provided)


def build_security_headers(include_hsts: bool) -> dict[str, str]:
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
        "Content-Security-Policy": CSP_HEADER_VALUE,
    }
    if include_hsts:
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return headers


class BoundedRateLimiter:
    """Rate limiter sliding-window em memória, thread-safe e com limite rígido de chaves (C3)."""

    def __init__(self, max_keys: int = 10_000) -> None:
        self.max_keys = max(1, int(max_keys))
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    def _evict_if_needed(self, now: float, window_s: float) -> None:
        if len(self._buckets) < self.max_keys:
            return
        cutoff = now - window_s
        expired = [k for k, dq in self._buckets.items() if not dq or dq[-1] <= cutoff]
        for k in expired:
            self._buckets.pop(k, None)
        while len(self._buckets) >= self.max_keys:
            self._buckets.popitem(last=False)

    def check(self, key: str, limit: int, window_s: float) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_s
        with self._lock:
            dq = self._buckets.get(key)
            if dq is None:
                self._evict_if_needed(now, window_s)
                dq = deque()
                self._buckets[key] = dq
            else:
                self._buckets.move_to_end(key)
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(math.ceil(dq[0] + window_s - now)))
                return False, retry_after
            dq.append(now)
            return True, 0

    def key_count(self) -> int:
        with self._lock:
            return len(self._buckets)


class UsernameLockoutTracker:
    """Lockout progressivo por username após falhas consecutivas de login (C3)."""

    def __init__(self, max_keys: int = 10_000) -> None:
        self.max_keys = max(1, int(max_keys))
        self._lock = threading.Lock()
        # username -> (consecutive_failures, locked_until_monotonic, last_seen_monotonic)
        self._state: OrderedDict[str, tuple[int, float, float]] = OrderedDict()

    def _evict_if_needed(self, now: float) -> None:
        if len(self._state) < self.max_keys:
            return
        # Remove registros expirados há mais de 1h
        stale = [k for k, (_, until, seen) in self._state.items() if until <= now and (now - seen) > 3600]
        for k in stale:
            self._state.pop(k, None)
        while len(self._state) >= self.max_keys:
            self._state.popitem(last=False)

    def check_locked(self, username: str) -> int:
        u = (username or "").strip().lower()
        if not u:
            return 0
        now = time.monotonic()
        with self._lock:
            entry = self._state.get(u)
            if not entry:
                return 0
            _, locked_until, _ = entry
            if locked_until > now:
                return max(1, int(math.ceil(locked_until - now)))
            return 0

    def record_failure(self, username: str) -> int:
        u = (username or "").strip().lower()
        if not u:
            return 0
        now = time.monotonic()
        with self._lock:
            entry = self._state.get(u)
            fails = (entry[0] + 1) if entry else 1
            if entry is None:
                self._evict_if_needed(now)
            locked_until = 0.0
            retry_after = 0
            if fails >= _LOCKOUT_THRESHOLD:
                idx = min(fails - _LOCKOUT_THRESHOLD, len(_LOCKOUT_BACKOFF_S) - 1)
                retry_after = _LOCKOUT_BACKOFF_S[idx]
                locked_until = now + retry_after
            self._state[u] = (fails, locked_until, now)
            self._state.move_to_end(u)
            return retry_after

    def record_success(self, username: str) -> None:
        u = (username or "").strip().lower()
        if not u:
            return
        with self._lock:
            self._state.pop(u, None)
