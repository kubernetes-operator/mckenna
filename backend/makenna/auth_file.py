"""File-based admin login (user decision 2026-11-29, replaces the planned OIDC verifier).

Users file (path from MAKENNA_USERS_FILE), one account per line, `#` comments allowed:

    username:role:scrypt$<log2n>$<r>$<p>$<salt_b64>$<hash_b64>

The operator creates this file and the hashes with `python -m makenna.auth_file hash`.
This module never creates accounts or stores plaintext passwords.

Sessions are stateless HMAC-signed cookies (secret from MAKENNA_SESSION_SECRET, >= 32 bytes).
Each request re-reads the user from the file, so deleting a user, changing the role, or
changing the password takes effect immediately (the cookie carries a password fingerprint).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import stat
import threading
import time
from dataclasses import dataclass
from pathlib import Path

ROLES = ("viewer", "editor", "publisher", "admin")
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
SCRYPT_LOG2N, SCRYPT_R, SCRYPT_P = 15, 8, 1
MAX_PASSWORD = 1024
MIN_PASSWORD = 12
MIN_SECRET_BYTES = 32


class UsersFileError(Exception):
    pass


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _scrypt(password: str, salt: bytes, log2n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** log2n, r=r, p=p, dklen=32,
                          maxmem=256 * 1024 * 1024)


def hash_password(password: str) -> str:
    if not (MIN_PASSWORD <= len(password) <= MAX_PASSWORD):
        raise ValueError(f"password length must be {MIN_PASSWORD}..{MAX_PASSWORD}")
    salt = secrets.token_bytes(16)
    dk = _scrypt(password, salt, SCRYPT_LOG2N, SCRYPT_R, SCRYPT_P)
    return f"scrypt${SCRYPT_LOG2N}${SCRYPT_R}${SCRYPT_P}${_b64e(salt)}${_b64e(dk)}"


def _check_hash(password: str, encoded: str) -> bool:
    try:
        scheme, log2n, r, p, salt, dk = encoded.split("$")
        if scheme != "scrypt" or not (14 <= int(log2n) <= 20):
            return False
        got = _scrypt(password[:MAX_PASSWORD], _b64d(salt), int(log2n), int(r), int(p))
        return hmac.compare_digest(got, _b64d(dk))
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = "scrypt$15$8$1$" + _b64e(b"\0" * 16) + "$" + _b64e(b"\0" * 32)


@dataclass(frozen=True)
class FileUser:
    username: str
    role: str
    password_hash: str

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.password_hash.encode()).hexdigest()[:16]


def parse_users(text: str) -> dict[str, FileUser]:
    users: dict[str, FileUser] = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) != 3:
            raise UsersFileError(f"line {lineno}: expected username:role:hash")
        name, role, h = parts
        if not USERNAME_RE.match(name):
            raise UsersFileError(f"line {lineno}: invalid username")
        if role not in ROLES:
            raise UsersFileError(f"line {lineno}: invalid role")
        if not h.startswith("scrypt$") or h.count("$") != 5:
            raise UsersFileError(f"line {lineno}: unsupported hash format")
        if name in users:
            raise UsersFileError(f"line {lineno}: duplicate username")
        users[name] = FileUser(name, role, h)
    return users


class UserStore:
    """Reads the users file, reloading when its mtime/size changes. Fails closed."""

    def __init__(self, path: str | os.PathLike | None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self._sig: tuple | None = None
        self._users: dict[str, FileUser] = {}
        self.error: str | None = None if path else "MAKENNA_USERS_FILE not set"

    def _load(self) -> dict[str, FileUser]:
        if self.path is None:
            return {}
        try:
            st = self.path.stat()
        except OSError:
            self._sig, self._users, self.error = None, {}, "users file not readable"
            return {}
        sig = (st.st_mtime_ns, st.st_size, st.st_ino)
        if sig == self._sig:
            return self._users
        if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            self._sig, self._users, self.error = sig, {}, "users file is group/world writable (chmod 600)"
            return {}
        try:
            self._users, self.error = parse_users(self.path.read_text(encoding="utf-8")), None
        except (UsersFileError, UnicodeDecodeError, OSError) as e:
            self._users, self.error = {}, f"users file invalid: {e}"
        self._sig = sig
        return self._users

    def get(self, username: str) -> FileUser | None:
        with self._lock:
            return self._load().get(username)

    def authenticate(self, username: str, password: str) -> FileUser | None:
        user = self.get(username)
        ok = _check_hash(password, user.password_hash if user else _DUMMY_HASH)  # equal work for unknown users
        return user if (user and ok) else None


# ---------------------------------------------------------------- sessions
SESSION_COOKIE = "makenna_session"
CSRF_COOKIE = "makenna_csrf"
CSRF_HEADER = "x-csrf-token"


class SessionCodec:
    def __init__(self, secret: bytes, ttl_seconds: int = 8 * 3600):
        if len(secret) < MIN_SECRET_BYTES:
            raise ValueError("session secret must be at least 32 bytes")
        self._key = hashlib.sha256(b"makenna-session|" + secret).digest()
        self._csrf_key = hashlib.sha256(b"makenna-csrf|" + secret).digest()
        self.ttl = ttl_seconds

    def _sig(self, payload: str) -> str:
        return _b64e(hmac.new(self._key, payload.encode(), hashlib.sha256).digest())

    def issue(self, user: FileUser, now: float | None = None) -> tuple[str, str]:
        now = int(now if now is not None else time.time())
        nonce = secrets.token_urlsafe(16)
        payload = f"v1.{_b64e(user.username.encode())}.{user.fingerprint}.{now}.{now + self.ttl}.{nonce}"
        return f"{payload}.{self._sig(payload)}", self.csrf_for(nonce)

    def csrf_for(self, nonce: str) -> str:
        return _b64e(hmac.new(self._csrf_key, nonce.encode(), hashlib.sha256).digest())

    def decode(self, cookie: str, now: float | None = None) -> dict | None:
        try:
            payload, sig = cookie.rsplit(".", 1)
            if not hmac.compare_digest(sig, self._sig(payload)):
                return None
            ver, user, fp, iat, exp, nonce = payload.split(".")
        except ValueError:
            return None
        now = now if now is not None else time.time()
        try:
            username = _b64d(user).decode()
            if ver != "v1" or not (int(iat) - 60 <= now < int(exp)):
                return None
        except (ValueError, UnicodeDecodeError):
            return None
        return {"username": username, "fingerprint": fp, "nonce": nonce, "exp": int(exp)}


class LoginThrottle:
    """In-process failure counter per username and per client IP (single API process)."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 900):
        self.max, self.window = max_failures, window_seconds
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        xs = [t for t in self._fails.get(key, []) if now - t < self.window]
        self._fails[key] = xs
        return xs

    def blocked(self, keys: list[str], now: float | None = None) -> bool:
        now = now if now is not None else time.time()
        with self._lock:
            return any(len(self._recent(k, now)) >= self.max for k in keys)

    def fail(self, keys: list[str], now: float | None = None) -> None:
        now = now if now is not None else time.time()
        with self._lock:
            for k in keys:
                self._recent(k, now).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


def _cli() -> int:
    import argparse
    import getpass
    import sys

    ap = argparse.ArgumentParser(prog="python -m makenna.auth_file",
                                 description="Print a users-file line. The password is read from the TTY only.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hash", help="hash a password and print 'username:role:hash'")
    h.add_argument("username")
    h.add_argument("role", choices=ROLES)
    c = sub.add_parser("check", help="validate a users file (prints usernames/roles, never hashes)")
    c.add_argument("path")
    a = ap.parse_args()
    if a.cmd == "hash":
        if not USERNAME_RE.match(a.username):
            print("invalid username (lowercase letters, digits, . _ -)", file=sys.stderr)
            return 2
        pw = getpass.getpass("password: ")
        if pw != getpass.getpass("again: "):
            print("passwords do not match", file=sys.stderr)
            return 2
        try:
            print(f"{a.username}:{a.role}:{hash_password(pw)}")
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
        return 0
    store = UserStore(a.path)
    users = store._load()
    if store.error:
        print(store.error, file=sys.stderr)
        return 1
    for u in users.values():
        print(f"{u.username}\t{u.role}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
