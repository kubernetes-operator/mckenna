"""Client IP resolution + a simple per-IP API rate limit.

Behind the Next.js rewrite proxy every request arrives from the proxy (loopback) address.
Verified 2026-11-29: Next.js rewrites do NOT add X-Forwarded-For; they pass through whatever
the client sent, so that header is spoofable unless a front proxy overwrites it.

- MAKENNA_TRUSTED_PROXIES (default empty): peers whose X-Forwarded-For is honoured. Set it
  only when a front proxy/ingress overwrites X-Forwarded-For (and include the Next.js host).
  The client is the right-most address that is not itself a trusted proxy.
- If the peer is loopback and not trusted, the real client is unknown ("unreliable"): per-IP
  limits are skipped (one shared bucket would let one attacker lock everyone out). Login then
  relies on the per-username throttle; rate limiting belongs on the front proxy/ingress.

The limiter is in-process (single API process). Multi-process deployments need Redis.
"""
from __future__ import annotations

import ipaddress
import threading
import time

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse


def _parse_networks(raw: str) -> list:
    nets = []
    for part in raw.split(","):
        part = part.strip()
        if part:
            nets.append(ipaddress.ip_network(part, strict=False))
    return nets


class ClientIpResolver:
    def __init__(self, trusted: str = ""):
        self.trusted = _parse_networks(trusted)

    @staticmethod
    def _loopback(ip: str) -> bool:
        try:
            return ipaddress.ip_address(ip).is_loopback
        except ValueError:
            return False

    def resolve(self, request: Request) -> tuple[str, bool]:
        """(client_ip, reliable). Unreliable = arrived via an untrusted local proxy."""
        ip = self(request)
        peer = request.client.host if request.client else "unknown"
        if ip == peer and self._loopback(peer) and not self._is_trusted(peer):
            return ip, False
        return ip, True

    def _is_trusted(self, ip: str) -> bool:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(addr in n for n in self.trusted)

    def __call__(self, request: Request) -> str:
        peer = request.client.host if request.client else "unknown"
        if not self._is_trusted(peer):
            return peer
        chain = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        for ip in reversed(chain):
            if not self._is_trusted(ip):
                try:
                    return str(ipaddress.ip_address(ip))
                except ValueError:
                    return "invalid"
        return peer


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_seconds: int = 60, max_keys: int = 100_000):
        self.limit, self.window, self.max_keys = limit, window_seconds, max_keys
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, now: float | None = None) -> tuple[bool, int]:
        """Record a request. Returns (allowed, retry_after_seconds)."""
        now = now if now is not None else time.monotonic()
        with self._lock:
            if len(self._hits) > self.max_keys:  # bound memory under address spraying
                self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < self.window}
            xs = [t for t in self._hits.get(key, []) if now - t < self.window]
            if len(xs) >= self.limit:
                self._hits[key] = xs
                return False, max(1, int(self.window - (now - xs[0])) + 1)
            xs.append(now)
            self._hits[key] = xs
            return True, 0


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-client-IP limit on /api/ paths. 0 disables. Health checks are not limited."""

    def __init__(self, app, *, limiter: SlidingWindowLimiter, resolver: ClientIpResolver):
        super().__init__(app)
        self.limiter, self.resolver = limiter, resolver

    async def dispatch(self, request, call_next):
        if request.url.path.startswith("/api/") and self.limiter.limit > 0:
            ip, reliable = self.resolver.resolve(request)
            ok, retry = self.limiter.hit(ip) if reliable else (True, 0)
            if not ok:
                return JSONResponse({"detail": "too many requests"}, status_code=429,
                                    headers={"Retry-After": str(retry)})
        return await call_next(request)
