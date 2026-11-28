"""File-based login: users file parsing, session cookie, CSRF, throttling, revocation.

Passwords/hashes here are throwaway test fixtures generated at runtime (no real accounts).
"""
import os
import secrets
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from makenna import auth_file as af
from makenna.api.app import create_app
from makenna.config import Settings
from makenna.db.models import AuditLog, Base

PW_ADMIN = secrets.token_urlsafe(18)
PW_VIEWER = secrets.token_urlsafe(18)


@pytest.fixture(scope="module")
def hashes():
    return {"admin": af.hash_password(PW_ADMIN), "viewer": af.hash_password(PW_VIEWER)}


def write_users(path, hashes, extra=""):
    path.write_text(f"# test users\nkim.admin:admin:{hashes['admin']}\nlee:viewer:{hashes['viewer']}\n{extra}")
    os.chmod(path, 0o600)


@pytest.fixture()
def client(tmp_path, monkeypatch, hashes):
    users = tmp_path / "users"
    write_users(users, hashes)
    monkeypatch.setenv("MAKENNA_USERS_FILE", str(users))
    monkeypatch.setenv("MAKENNA_SESSION_SECRET", secrets.token_hex(32))
    for k in ("MAIL_ENABLED", "MAIL_TRANSPORT", "MAKENNA_ALLOW_REAL_MAIL", "MAKENNA_COOKIE_SECURE"):
        monkeypatch.delenv(k, raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env())
    return TestClient(app, base_url="https://testserver"), engine, users


def login(c, user="kim.admin", pw=PW_ADMIN):
    return c.post("/api/v1/auth/login", json={"username": user, "password": pw})


def csrf(c):
    return {"X-CSRF-Token": c.cookies.get(af.CSRF_COOKIE)}


# ------------------------------------------------------------------ unit
def test_hash_roundtrip_and_policy():
    h = af.hash_password("x" * 12)
    assert af._check_hash("x" * 12, h) and not af._check_hash("x" * 13, h)
    assert h != af.hash_password("x" * 12)  # salted
    with pytest.raises(ValueError):
        af.hash_password("short")


@pytest.mark.parametrize("line,err", [
    ("a:admin", "expected"), ("Bad Name:admin:scrypt$1$2$3$4$5", "username"),
    ("a:root:scrypt$1$2$3$4$5", "role"), ("a:admin:plaintext", "hash"),
    ("a:admin:scrypt$1$2$3$4$5\na:viewer:scrypt$1$2$3$4$5", "duplicate"),
])
def test_parse_users_rejects(line, err):
    with pytest.raises(af.UsersFileError, match=err):
        af.parse_users(line)


def test_group_writable_file_fails_closed(tmp_path, hashes):
    p = tmp_path / "users"
    write_users(p, hashes)
    os.chmod(p, 0o664)
    store = af.UserStore(p)
    assert store.get("kim.admin") is None and "writable" in store.error


def test_session_codec_tamper_and_expiry():
    codec = af.SessionCodec(b"k" * 32, ttl_seconds=60)
    u = af.FileUser("a.b", "admin", "scrypt$15$8$1$x$y")
    value, _ = codec.issue(u, now=1000)
    assert codec.decode(value, now=1001)["username"] == "a.b"
    assert codec.decode(value, now=1061) is None
    assert codec.decode(value[:-2] + "AA", now=1001) is None
    assert af.SessionCodec(b"z" * 32).decode(value, now=1001) is None
    with pytest.raises(ValueError):
        af.SessionCodec(b"short")


def test_throttle_window():
    t = af.LoginThrottle(max_failures=2, window_seconds=10)
    t.fail(["k"], now=0)
    t.fail(["k"], now=1)
    assert t.blocked(["k"], now=5) and not t.blocked(["k"], now=12)


# ------------------------------------------------------------------ API
def test_not_configured_is_503(tmp_path, monkeypatch):
    monkeypatch.delenv("MAKENNA_USERS_FILE", raising=False)
    monkeypatch.setenv("MAKENNA_SESSION_SECRET", "short")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    c = TestClient(create_app(engine, settings=Settings.from_env()), base_url="https://testserver")
    assert login(c).status_code == 503
    assert c.get("/api/v1/admin/branding").status_code == 401


def test_login_sets_hardened_cookies_and_audits(client):
    c, engine, _ = client
    r = login(c)
    assert r.status_code == 200 and r.json() == {"subject": "kim.admin", "role": "admin"}
    sc = [h for k, h in r.headers.multi_items() if k == "set-cookie"]
    sess = next(h for h in sc if h.startswith(af.SESSION_COOKIE))
    tok = next(h for h in sc if h.startswith(af.CSRF_COOKIE))
    assert "HttpOnly" in sess and "SameSite=strict" in sess and "Secure" in sess
    assert "HttpOnly" not in tok and "Secure" in tok
    assert PW_ADMIN not in r.text
    assert c.get("/api/v1/auth/me").json()["role"] == "admin"
    with Session(engine) as s:
        assert s.scalars(select(AuditLog.action).where(AuditLog.actor == "kim.admin")).all() == ["auth.login"]


def test_username_case_insensitive(client):
    c, *_ = client
    assert login(c, user="KIM.Admin").status_code == 200


def test_rbac_with_session(client):
    c, *_ = client
    assert login(c, "lee", PW_VIEWER).status_code == 200
    assert c.get("/api/v1/auth/me").json()["role"] == "viewer"
    assert c.get("/api/v1/admin/branding").status_code == 403  # editor+


def test_unsafe_requires_csrf(client):
    c, *_ = client
    login(c)
    body = {"company_name": "Example Co"}
    assert c.patch("/api/v1/admin/branding", json=body).status_code == 403
    assert c.patch("/api/v1/admin/branding", json=body, headers={"X-CSRF-Token": "forged"}).status_code == 403
    r = c.patch("/api/v1/admin/branding", json=body, headers=csrf(c))
    assert r.status_code == 200 and r.json()["company_name"] == "Example Co"


def test_wrong_password_and_throttle(client):
    c, engine, _ = client
    for _ in range(5):
        assert login(c, pw="wrong-password-123").status_code == 401
    assert login(c).status_code == 429  # blocked even with the right password
    with Session(engine) as s:
        assert len(s.scalars(select(AuditLog).where(AuditLog.action == "auth.login_failed")).all()) == 5
        assert all("wrong" not in str(a.meta) for a in s.scalars(select(AuditLog)))


def test_unknown_user_same_error(client):
    c, *_ = client
    r = login(c, user="nobody", pw="whatever-password")
    assert r.status_code == 401 and r.json()["detail"] == "invalid username or password"


def test_password_change_and_removal_revoke(client, hashes):
    c, _, users = client
    login(c)
    assert c.get("/api/v1/auth/me").status_code == 200
    new = af.hash_password(secrets.token_urlsafe(18))
    users.write_text(f"kim.admin:admin:{new}\n")
    os.chmod(users, 0o600)
    st = users.stat()
    os.utime(users, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert c.get("/api/v1/auth/me").status_code == 401  # fingerprint mismatch
    users.write_text("")
    os.utime(users, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000))
    assert login(c).status_code == 401


def test_role_change_takes_effect(client, hashes):
    c, _, users = client
    login(c)
    users.write_text(f"kim.admin:viewer:{hashes['admin']}\n")
    os.chmod(users, 0o600)
    st = users.stat()
    os.utime(users, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert c.get("/api/v1/auth/me").json()["role"] == "viewer"
    assert c.get("/api/v1/admin/branding").status_code == 403


def test_logout_clears_cookies(client):
    c, *_ = client
    login(c)
    assert c.post("/api/v1/auth/logout").status_code == 403  # CSRF enforced on logout too
    r = c.post("/api/v1/auth/logout", headers=csrf(c))
    assert r.status_code == 200
    assert c.get("/api/v1/auth/me").status_code == 401


def test_tampered_cookie_rejected(client):
    c, *_ = client
    login(c)
    v = c.cookies.get(af.SESSION_COOKIE)
    c.cookies.clear()
    c.cookies.set(af.SESSION_COOKIE, v)
    assert c.get("/api/v1/auth/me").status_code == 200  # the jar path works with the genuine value
    c.cookies.clear()
    c.cookies.set(af.SESSION_COOKIE, v.replace("v1.", "v1.x", 1))
    assert c.get("/api/v1/auth/me").status_code == 401


def test_cli_check_never_prints_hashes(tmp_path, hashes, capsys):
    p = tmp_path / "users"
    write_users(p, hashes)
    import sys
    argv = sys.argv
    sys.argv = ["x", "check", str(p)]
    try:
        assert af._cli() == 0
    finally:
        sys.argv = argv
    out = capsys.readouterr().out
    assert "kim.admin\tadmin" in out and "scrypt" not in out
