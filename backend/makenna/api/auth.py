"""Server-enforced RBAC.

Authentication sources, in order:
1. File-login session cookie (user decision 2026-11-29; see makenna.auth_file). Unsafe
   methods additionally require the X-CSRF-Token header bound to the session.
2. Optional injected bearer `app.state.token_verifier` (tests / future machine clients).

There is deliberately NO demo/bypass path: with neither configured, every admin call is 401.
The mockup's demo login must never become real authentication (AGENTS.md).
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Callable, Protocol

from fastapi import Depends, HTTPException, Request, status

from ..auth_file import CSRF_HEADER, SESSION_COOKIE, SessionCodec, UserStore

ROLE_RANK = {"viewer": 0, "editor": 1, "publisher": 2, "admin": 3}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
PASSWORD_CHANGE_REQUIRED = "password change required"


@dataclass(frozen=True)
class Principal:
    subject: str
    role: str
    via: str = "bearer"
    must_change: bool = False  # file-login account that must change its password first


class TokenVerifier(Protocol):
    def __call__(self, token: str) -> Principal | None: ...


def _unauthorized(msg: str = "authentication required") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, msg)


def session_principal(request: Request) -> Principal | None:
    """Return the principal for a valid session cookie, or None. Raises 403 on CSRF failure."""
    codec: SessionCodec | None = getattr(request.app.state, "session_codec", None)
    store: UserStore | None = getattr(request.app.state, "user_store", None)
    cookie = request.cookies.get(SESSION_COOKIE)
    if codec is None or store is None or not cookie:
        return None
    sess = codec.decode(cookie)
    if sess is None:
        return None
    user = store.get(sess["username"])
    if user is None or not hmac.compare_digest(user.fingerprint, sess["fingerprint"]):
        return None  # user removed or password changed -> session revoked
    if request.method not in SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not hmac.compare_digest(sent, codec.csrf_for(sess["nonce"])):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF token missing or invalid")
    return Principal(user.username, user.role, "session", user.must_change)


def current_principal(request: Request) -> Principal:
    header = request.headers.get("authorization", "")
    verifier: TokenVerifier | None = getattr(request.app.state, "token_verifier", None)
    if header.lower().startswith("bearer "):
        principal = verifier(header[7:].strip()) if verifier else None
        if principal is None or principal.role not in ROLE_RANK:
            raise _unauthorized("invalid token")
        return principal
    principal = session_principal(request)
    if principal is None:
        raise _unauthorized()
    return principal


def require(role: str) -> Callable[..., Principal]:
    def dep(p: Principal = Depends(current_principal)) -> Principal:
        if p.must_change:  # only /auth/me, /auth/logout, /auth/password are reachable
            raise HTTPException(status.HTTP_403_FORBIDDEN, PASSWORD_CHANGE_REQUIRED)
        if ROLE_RANK[p.role] < ROLE_RANK[role]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"{role} role required")
        return p
    return dep
