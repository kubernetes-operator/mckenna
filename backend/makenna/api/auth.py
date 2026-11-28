"""Server-enforced RBAC skeleton.

The real OIDC verifier (Phase 1) plugs in via `app.state.token_verifier`. There is
deliberately NO built-in demo/bypass verifier: without one, every admin call is 401.
The mockup's demo login must never become real authentication (AGENTS.md).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

from fastapi import Depends, HTTPException, Request, status

ROLE_RANK = {"viewer": 0, "editor": 1, "publisher": 2, "admin": 3}


@dataclass(frozen=True)
class Principal:
    subject: str
    role: str


class TokenVerifier(Protocol):
    def __call__(self, token: str) -> Principal | None: ...


def current_principal(request: Request) -> Principal:
    verifier: TokenVerifier | None = getattr(request.app.state, "token_verifier", None)
    header = request.headers.get("authorization", "")
    if verifier is None or not header.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required",
                            headers={"WWW-Authenticate": "Bearer"})
    principal = verifier(header[7:].strip())
    if principal is None or principal.role not in ROLE_RANK:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token", headers={"WWW-Authenticate": "Bearer"})
    return principal


def require(role: str) -> Callable[..., Principal]:
    def dep(p: Principal = Depends(current_principal)) -> Principal:
        if ROLE_RANK[p.role] < ROLE_RANK[role]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"{role} role required")
        return p
    return dep
