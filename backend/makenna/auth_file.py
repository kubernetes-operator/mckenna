"""File-based admin login (user decision 2026-11-29, replaces the planned OIDC verifier).

Users file (path from MAKENNA_USERS_FILE), one account per line, `#` comments allowed:

    username:role:scrypt$<log2n>$<r>$<p>$<salt_b64>$<hash_b64>[:must_change]

The operator creates the file (`python -m makenna.auth_file init-admin <path>` for the first
admin, `hash` for further lines). The password is always typed by the operator on the TTY;
this module never ships a default password and never stores plaintext.

`must_change` (user decision 2026-11-29: the operator sets a simple initial admin password and
changes it on first login): such an account can only call /auth/me, /auth/logout and
/auth/password until the password is changed. The change rewrites the users file atomically
(the API process needs write access to the file's directory).

Sessions are stateless HMAC-signed cookies (secret from MAKENNA_SESSION_SECRET, >= 32 bytes).
Each request re-reads the user from the file, so deleting a user, changing the role, or
changing the password takes effect immediately (the cookie carries a password fingerprint).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import math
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
MIN_PASSWORD = 8  # user decision 2026-11-30 (12 was too long); weak-list/username/repeat checks stay
MIN_INITIAL_PASSWORD = 8  # only for accounts flagged must_change
FLAGS = ("must_change",)
WEAK_PASSWORDS = {"password", "password1", "password123", "passw0rd", "12345678", "123456789", "1234567890",
                  "qwerty123", "admin123", "administrator", "changeme", "letmein", "welcome1"}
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


def hash_password(password: str, *, initial: bool = False) -> str:
    """Hash a password. `initial=True` (must_change accounts) allows a shorter temporary password."""
    lo = MIN_INITIAL_PASSWORD if initial else MIN_PASSWORD
    if not (lo <= len(password) <= MAX_PASSWORD):
        raise ValueError(f"password length must be {lo}..{MAX_PASSWORD}")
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
    must_change: bool = False

    def line(self) -> str:
        return f"{self.username}:{self.role}:{self.password_hash}" + (":must_change" if self.must_change else "")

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
        if len(parts) not in (3, 4):
            raise UsersFileError(f"line {lineno}: expected username:role:hash[:must_change]")
        name, role, h = parts[:3]
        flag = parts[3] if len(parts) == 4 else ""
        if flag and flag not in FLAGS:
            raise UsersFileError(f"line {lineno}: unknown flag")
        if not USERNAME_RE.match(name):
            raise UsersFileError(f"line {lineno}: invalid username")
        if role not in ROLES:
            raise UsersFileError(f"line {lineno}: invalid role")
        if not h.startswith("scrypt$") or h.count("$") != 5:
            raise UsersFileError(f"line {lineno}: unsupported hash format")
        if name in users:
            raise UsersFileError(f"line {lineno}: duplicate username")
        users[name] = FileUser(name, role, h, flag == "must_change")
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


    def set_password(self, username: str, new_password: str) -> FileUser:
        """Replace one user's hash (clearing must_change) by atomically rewriting the file.

        Comments and other lines are kept verbatim. Single API process: the in-process lock plus
        re-reading right before the write is the concurrency control (see docs/10-file-login.md).
        """
        if self.path is None:
            raise UsersFileError("MAKENNA_USERS_FILE not set")
        new_hash = hash_password(new_password)
        with self._lock:
            text = self.path.read_text(encoding="utf-8")
            users = parse_users(text)
            if username not in users:
                raise UsersFileError("user not found")
            updated = FileUser(username, users[username].role, new_hash, False)
            out = []
            for raw in text.splitlines():
                line = raw.strip()
                if line and not line.startswith("#") and line.split(":", 1)[0] == username:
                    out.append(updated.line())
                else:
                    out.append(raw)
            write_users_file(self.path, "\n".join(out) + "\n", replace=True)
            self._sig = None  # force reload
        return updated


def password_problems(username: str, new: str, current: str | None = None) -> list[str]:
    """Policy for a password chosen by the user (Korean messages shown in the UI)."""
    problems = []
    if len(new) < MIN_PASSWORD:
        problems.append(f"비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다.")
    if len(new) > MAX_PASSWORD:
        problems.append("비밀번호가 너무 깁니다.")
    if current is not None and hmac.compare_digest(new.encode(), current.encode()):
        problems.append("현재 비밀번호와 다른 비밀번호를 사용해야 합니다.")
    low = new.lower()
    if low in WEAK_PASSWORDS or username.lower() in low or len(set(new)) < 4:
        problems.append("추측하기 쉬운 비밀번호입니다(아이디 포함, 흔한 단어, 같은 문자 반복).")
    return problems


def write_users_file(path: Path, content: str, *, replace: bool) -> None:
    """Write with mode 0600. replace=False refuses to overwrite (O_EXCL); True swaps atomically."""
    path = Path(path)
    if not replace:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        return
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as e:
        raise UsersFileError("users file directory is not writable") from e
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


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
        return self.retry_after(keys, now) > 0

    def retry_after(self, keys: list[str], now: float | None = None) -> int:
        """Seconds until a login may be tried again (0 = not locked). Sliding window: the lock lifts
        when enough old failures age out. Attempts while locked are not counted, so this is exact."""
        now = now if now is not None else time.time()
        wait = 0.0
        with self._lock:
            for k in keys:
                xs = self._recent(k, now)
                if len(xs) >= self.max:
                    wait = max(wait, xs[len(xs) - self.max] + self.window - now)
        return int(math.ceil(wait)) if wait > 0 else 0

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
    h.add_argument("--must-change", action="store_true", help="force a password change on first login")
    i = sub.add_parser("init-admin", help="create a NEW users file with one admin that must change its password")
    i.add_argument("path")
    i.add_argument("--username", default="admin")
    c = sub.add_parser("check", help="validate a users file (prints usernames/roles, never hashes)")
    c.add_argument("path")
    a = ap.parse_args()
    if a.cmd == "init-admin":
        path = Path(a.path)
        if not USERNAME_RE.match(a.username):
            print("invalid username (lowercase letters, digits, . _ -)", file=sys.stderr)
            return 2
        if path.exists():
            print(f"{path} already exists; not overwriting (add users with the 'hash' command)", file=sys.stderr)
            return 2
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        pw = getpass.getpass(f"initial password for {a.username} (min {MIN_INITIAL_PASSWORD}, changed on first login): ")
        if pw != getpass.getpass("again: "):
            print("passwords do not match", file=sys.stderr)
            return 2
        try:
            user = FileUser(a.username, "admin", hash_password(pw, initial=True), True)
            write_users_file(path, "# Makenna users file (see docs/10-file-login.md)\n" + user.line() + "\n",
                             replace=False)
        except (ValueError, OSError) as e:
            print(str(e), file=sys.stderr)
            return 2
        print(f"created {path} (mode 600): {a.username} / admin / must change password on first login")
        return 0
    if a.cmd == "hash":
        if not USERNAME_RE.match(a.username):
            print("invalid username (lowercase letters, digits, . _ -)", file=sys.stderr)
            return 2
        pw = getpass.getpass("password: ")
        if pw != getpass.getpass("again: "):
            print("passwords do not match", file=sys.stderr)
            return 2
        try:
            u = FileUser(a.username, a.role, hash_password(pw, initial=a.must_change), a.must_change)
            print(u.line())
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
        print(f"{u.username}\t{u.role}" + ("\tmust_change" if u.must_change else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
