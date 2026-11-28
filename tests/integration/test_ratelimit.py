"""Client IP behind trusted proxies, API rate limit, lifecycle summary cards."""
import secrets

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from makenna import auth_file as af
from makenna.api.app import create_app
from makenna.api.ratelimit import ClientIpResolver, SlidingWindowLimiter
from makenna.config import Settings
from makenna.db.models import Base
from tests.integration.test_api import env  # noqa: F401  (fixture)


def req(peer, xff=None):
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "client": (peer, 1234), "headers": headers, "method": "GET", "path": "/"})


def test_client_ip_resolution():
    r = ClientIpResolver("127.0.0.1,::1,10.0.0.0/8")
    assert r(req("203.0.113.9", "198.51.100.1")) == "203.0.113.9"  # untrusted peer: XFF ignored
    assert r(req("127.0.0.1", "198.51.100.1")) == "198.51.100.1"
    assert r(req("127.0.0.1", "6.6.6.6, 198.51.100.1, 10.1.2.3")) == "198.51.100.1"  # spoofed left entry ignored
    assert r(req("127.0.0.1")) == "127.0.0.1"
    assert r(req("127.0.0.1", "not-an-ip")) == "invalid"


def test_sliding_window():
    lim = SlidingWindowLimiter(2, 60)
    assert lim.hit("a", 0)[0] and lim.hit("a", 1)[0]
    ok, retry = lim.hit("a", 2)
    assert not ok and 1 <= retry <= 60
    assert lim.hit("b", 2)[0] and lim.hit("a", 61)[0]


def _app(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return create_app(engine, settings=Settings.from_env())


def test_api_rate_limit_429_and_health_exempt(monkeypatch):
    c = TestClient(_app(monkeypatch, MAKENNA_API_RATE_PER_MINUTE="3"))
    codes = [c.get("/api/v1/public/lifecycle").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    r = c.get("/api/v1/public/lifecycle")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert c.get("/healthz").status_code == 200


def test_rate_limit_is_per_forwarded_client(monkeypatch):
    app = _app(monkeypatch, MAKENNA_API_RATE_PER_MINUTE="2", MAKENNA_TRUSTED_PROXIES="127.0.0.1")
    c = TestClient(app, client=("127.0.0.1", 50000))  # via a proxy explicitly trusted to set XFF
    a, b = {"X-Forwarded-For": "198.51.100.1"}, {"X-Forwarded-For": "198.51.100.2"}
    assert [c.get("/api/v1/public/lifecycle", headers=a).status_code for _ in range(3)] == [200, 200, 429]
    assert c.get("/api/v1/public/lifecycle", headers=b).status_code == 200  # other client unaffected


def test_default_ignores_spoofed_xff_and_skips_unknown_loopback_clients(monkeypatch):
    app = _app(monkeypatch, MAKENNA_API_RATE_PER_MINUTE="2")
    assert app.state.client_ip.resolve(req("127.0.0.1", "6.6.6.6")) == ("127.0.0.1", False)
    assert app.state.client_ip.resolve(req("203.0.113.5", "6.6.6.6")) == ("203.0.113.5", True)
    via_proxy = TestClient(app, client=("127.0.0.1", 50000))
    assert {via_proxy.get("/api/v1/public/lifecycle").status_code for _ in range(4)} == {200}
    direct = TestClient(app, client=("203.0.113.5", 50000))
    codes = [direct.get("/api/v1/public/lifecycle", headers={"X-Forwarded-For": f"6.6.6.{i}"}).status_code
             for i in range(3)]
    assert codes == [200, 200, 429]  # rotating a spoofed XFF does not evade the limit


def _login_app(monkeypatch, tmp_path, **env):
    users = tmp_path / "users"
    pw = secrets.token_urlsafe(16)
    users.write_text(f"kim:admin:{af.hash_password(pw)}\nlee:viewer:{af.hash_password(pw)}\n")
    users.chmod(0o600)
    app = _app(monkeypatch, MAKENNA_USERS_FILE=str(users), MAKENNA_SESSION_SECRET=secrets.token_hex(32), **env)
    return app, pw


def test_login_via_untrusted_local_proxy_does_not_lock_out_everyone(monkeypatch, tmp_path):
    app, pw = _login_app(monkeypatch, tmp_path)
    c = TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000))
    for i in range(6):  # attacker sprays usernames through the shared proxy address
        c.post("/api/v1/auth/login", json={"username": f"u{i}", "password": "wrong-password!"})
    assert c.post("/api/v1/auth/login", json={"username": "lee", "password": pw}).status_code == 200
    for _ in range(5):  # per-username throttle still protects each account
        c.post("/api/v1/auth/login", json={"username": "kim", "password": "wrong-password!"})
    assert c.post("/api/v1/auth/login", json={"username": "kim", "password": pw}).status_code == 429


def test_login_ip_throttle_with_trusted_front_proxy(monkeypatch, tmp_path):
    app, pw = _login_app(monkeypatch, tmp_path, MAKENNA_TRUSTED_PROXIES="127.0.0.1")
    c = TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000))
    bad, good = {"X-Forwarded-For": "203.0.113.66"}, {"X-Forwarded-For": "198.51.100.10"}
    for i in range(5):
        c.post("/api/v1/auth/login", json={"username": f"u{i}", "password": "wrong-password!"}, headers=bad)
    assert c.post("/api/v1/auth/login", json={"username": "kim", "password": pw}, headers=bad).status_code == 429
    assert c.post("/api/v1/auth/login", json={"username": "lee", "password": pw}, headers=good).status_code == 200


def test_lifecycle_summary_cards_ignore_filters(env):  # noqa: F811
    c, *_ = env
    for q in ("", "?status=expired", "?status=unknown&q=zzz"):
        s = c.get(f"/api/v1/public/lifecycle{q}").json()["summary"]
        assert s == {"tracked_products": 1, "supported": 1, "needs_review": 1, "expired_in_window": 1}
