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


def test_throttle_retry_after_is_exact():
    t = af.LoginThrottle(max_failures=3, window_seconds=900)
    assert t.retry_after(["u"], now=0) == 0
    for at in (0, 100, 200, 300):  # 4 failures: unlock when only 2 remain -> 2nd one (t=100) ages out
        t.fail(["u"], now=at)
    assert t.retry_after(["u"], now=300) == 700
    assert t.retry_after(["other", "u"], now=400) == 600  # longest lock among keys
    assert t.retry_after(["u"], now=999.5) == 1 and t.retry_after(["u"], now=1000) == 0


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
    assert r.status_code == 200 and r.json() == {"subject": "kim.admin", "role": "admin", "must_change": False}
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
    r = login(c)
    assert r.status_code == 429  # blocked even with the right password
    wait = r.json()["detail"]["retry_after"]
    assert 890 <= wait <= 900 and int(r.headers["retry-after"]) == wait  # shown on the login screen
    assert r.json()["detail"]["max_failures"] == 5 and r.json()["detail"]["window_seconds"] == 900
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


# ------------------------------------------------------------------ first-login password change
INITIAL = "initial-" + secrets.token_hex(2)  # runtime throwaway, short like an operator's temp password


def _bump(path):
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))


@pytest.fixture()
def first_login(client, hashes):
    c, engine, users = client
    u = af.FileUser("admin", "admin", af.hash_password(INITIAL, initial=True), True)
    users.write_text(f"# keep me\n{u.line()}\nlee:viewer:{hashes['viewer']}\n")
    os.chmod(users, 0o600)
    _bump(users)
    return c, engine, users


def test_parse_must_change_flag_and_reject_unknown_flag():
    h = af.hash_password("x" * 12)
    assert af.parse_users(f"a:admin:{h}:must_change")["a"].must_change
    assert not af.parse_users(f"a:admin:{h}")["a"].must_change
    with pytest.raises(af.UsersFileError):
        af.parse_users(f"a:admin:{h}:sudo")


def test_initial_password_length_rules():
    af.hash_password("x" * 8, initial=True)
    af.hash_password("x" * 8)  # 8+ for every account (user decision 2026-11-30)
    for initial in (True, False):
        with pytest.raises(ValueError):
            af.hash_password("x" * 7, initial=initial)


def test_must_change_blocks_everything_but_auth(first_login):
    c, *_ = first_login
    r = login(c, "admin", INITIAL)
    assert r.status_code == 200 and r.json()["must_change"] is True
    assert c.get("/api/v1/auth/me").json()["must_change"] is True
    r = c.get("/api/v1/admin/branding")
    assert r.status_code == 403 and r.json()["detail"] == "password change required"


def test_password_change_flow(first_login):
    c, engine, users = first_login
    login(c, "admin", INITIAL)
    old_cookie = c.cookies.get(af.SESSION_COOKIE)
    body = {"current_password": INITIAL, "new_password": "Correct-Horse-" + secrets.token_hex(4)}
    assert c.post("/api/v1/auth/password", json=body).status_code == 403  # CSRF required
    r = c.post("/api/v1/auth/password", json=body, headers=csrf(c))
    assert r.status_code == 200, r.text
    # new session cookie issued, flag cleared, admin APIs reachable
    assert c.get("/api/v1/auth/me").json()["must_change"] is False
    assert c.get("/api/v1/admin/branding").status_code == 200
    # file rewritten atomically: comments/other users kept, mode 600, flag gone, no plaintext
    text = users.read_text()
    assert text.startswith("# keep me\n") and "lee:viewer:" in text
    assert "must_change" not in text and body["new_password"] not in text
    assert (users.stat().st_mode & 0o777) == 0o600
    # the old session (old fingerprint) is revoked; old password no longer works
    c2 = TestClient(c.app, base_url="https://testserver")
    c2.cookies.set(af.SESSION_COOKIE, old_cookie)
    assert c2.get("/api/v1/auth/me").status_code == 401
    assert login(c2, "admin", INITIAL).status_code == 401
    assert login(c2, "admin", body["new_password"]).status_code == 200
    with Session(engine) as s:
        assert s.scalars(select(AuditLog).where(AuditLog.action == "auth.password_changed")).first() is not None


@pytest.mark.parametrize("new, msg", [
    ("short", "8자 이상"),
    ("Abc1234", "8자 이상"),
    ("password123", "추측하기 쉬운"),
    ("password", "추측하기 쉬운"),
    ("admin-admin-admin", "추측하기 쉬운"),
    ("aaaaaaaaaaaaaaa", "추측하기 쉬운"),
])
def test_password_policy(first_login, new, msg):
    c, *_ = first_login
    login(c, "admin", INITIAL)
    r = c.post("/api/v1/auth/password", json={"current_password": INITIAL, "new_password": new}, headers=csrf(c))
    assert r.status_code == 400 and any(msg in p for p in r.json()["detail"]["problems"])


def test_eight_character_password_accepted(first_login):
    c, *_ = first_login
    login(c, "admin", INITIAL)
    r = c.post("/api/v1/auth/password", json={"current_password": INITIAL, "new_password": "Mk8-dawn"},
               headers=csrf(c))
    assert r.status_code == 200, r.text


def test_password_change_wrong_current_is_throttled(first_login):
    c, *_ = first_login
    login(c, "admin", INITIAL)
    bad = {"current_password": "nope-nope-nope", "new_password": "Correct-Horse-Battery-9"}
    for _ in range(5):
        assert c.post("/api/v1/auth/password", json=bad, headers=csrf(c)).status_code == 400
    assert c.post("/api/v1/auth/password", json=bad, headers=csrf(c)).status_code == 429


def test_password_change_unwritable_dir_is_503(first_login, monkeypatch):
    c, _, users = first_login
    login(c, "admin", INITIAL)
    before = users.read_text()

    def deny(*a, **k):  # what os.open raises for a read-only directory (tests may run as root)
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(af.os, "open", deny)
    r = c.post("/api/v1/auth/password", headers=csrf(c),
               json={"current_password": INITIAL, "new_password": "Correct-Horse-Battery-9"})
    monkeypatch.undo()
    assert r.status_code == 503 and users.read_text() == before
    assert not [f for f in users.parent.iterdir() if f.name.endswith(".tmp")]


def test_cli_init_admin(tmp_path, monkeypatch, capsys):
    import getpass
    import sys
    p = tmp_path / "sub" / "users"
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": INITIAL)
    monkeypatch.setattr(sys, "argv", ["x", "init-admin", str(p)])
    assert af._cli() == 0
    assert (p.stat().st_mode & 0o777) == 0o600
    u = af.UserStore(p).authenticate("admin", INITIAL)
    assert u and u.role == "admin" and u.must_change
    assert INITIAL not in p.read_text() and INITIAL not in capsys.readouterr().out
    assert af._cli() == 2  # never overwrites an existing file
