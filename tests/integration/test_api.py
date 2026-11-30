"""API + RBAC tests (TestClient; SQLite in-memory; mock transport only)."""
import io
from datetime import date

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from makenna.api.app import create_app
from makenna.api.auth import Principal
from makenna.config import Settings
from makenna.db.models import AuditLog, Base, LifecycleRecord, Product, Publication, Report, ReportRevision
from makenna.lifecycle.history import Observation, approve, record_observation
from makenna.mail import recipients as rc

TODAY = date(2026, 11, 28)
TOKENS = {"t-viewer": Principal("viewer-1", "viewer"), "t-editor": Principal("editor-1", "editor"),
          "t-pub-a": Principal("publisher-a", "publisher"), "t-pub-b": Principal("publisher-b", "publisher"),
          "t-admin": Principal("admin-1", "admin")}
H = {k: {"Authorization": f"Bearer {k}"} for k in TOKENS}
SECRET = "u" * 40


@pytest.fixture()
def env(monkeypatch):
    for k in ("MAIL_ENABLED", "MAIL_TRANSPORT", "MAKENNA_ALLOW_REAL_MAIL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MAIL_UNSUBSCRIBE_SECRET", SECRET)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: TODAY)
    app.state.token_verifier = TOKENS.get
    with Session(engine) as s:
        p = Product(slug="fixture-os", name="FIXTURE OS", category="os", enabled=True)
        s.add(p)
        rep = Report(kind="weekly", issue_key="w48")
        s.add(rep)
        s.flush()
        rev = ReportRevision(report_id=rep.id, revision_no=1, snapshot_manifest={}, status="approved",
                             author="e", content_hash="0" * 64)
        s.add(rev)
        s.flush()
        pub = Publication(report_id=rep.id, revision_id=rev.id, slug="w48")
        s.add(pub)
        for b, end in (("a", date(2023, 3, 31)), ("b", None), ("c", date(2028, 1, 31))):
            record_observation(s, Observation("fixture-os", b, "general", end, "official" if end else "unknown",
                                              "actual" if end else "unknown",
                                              evidence_url="https://vendor.example.test/lc" if end else None),
                               today=TODAY)
        approve(s, [r.id for r in s.scalars(select(LifecycleRecord))], actor="fixture-admin")  # published
        s.commit()
        pub_id = str(pub.id)
    return TestClient(app), engine, pub_id


def png():
    b = io.BytesIO()
    Image.new("RGB", (100, 30), "white").save(b, "PNG")
    return b.getvalue()


ADMIN_ROUTES = [("get", "/api/v1/admin/branding", None), ("patch", "/api/v1/admin/branding", {"company_name": "X"}),
                ("get", "/api/v1/admin/mail/settings", None), ("post", "/api/v1/admin/mail/test", {"to": "a@example.test"}),
                ("get", "/api/v1/admin/mail/recipients", None), ("get", "/api/v1/admin/mail/campaigns", None),
                ("post", "/api/v1/admin/jobs", {"type": "lifecycle_backfill", "idempotency_key": "kkkkkkkk"})]


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_unauthenticated_rejected(env, method, path, body):
    c, *_ = env
    r = getattr(c, method)(path, **({"json": body} if body else {}))
    assert r.status_code == 401


def test_no_verifier_means_no_access(env):
    c, *_ = env
    c.app.state.token_verifier = None
    assert c.get("/api/v1/admin/branding", headers=H["t-admin"]).status_code == 401


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_viewer_forbidden(env, method, path, body):
    c, *_ = env
    r = getattr(c, method)(path, headers=H["t-viewer"], **({"json": body} if body else {}))
    assert r.status_code == 403


def test_branding_flow(env):
    c, engine, _ = env
    assert c.get("/api/v1/admin/branding", headers=H["t-editor"]).json()["uses_default_header"] is True
    assert c.patch("/api/v1/admin/branding", headers=H["t-editor"], json={"company_name": "X"}).status_code == 403
    r = c.patch("/api/v1/admin/branding", headers=H["t-admin"], json={"company_name": "예시 회사"})
    assert r.json()["company_name"] == "예시 회사" and r.json()["has_logo"] is False
    r = c.post("/api/v1/admin/branding/logo", headers=H["t-admin"], files={"file": ("l.png", png(), "image/png")})
    assert r.json()["has_logo"] is True
    r = c.post("/api/v1/admin/branding/logo", headers=H["t-admin"],
               files={"file": ("l.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml")})
    assert r.status_code == 422
    r = c.patch("/api/v1/admin/branding", headers=H["t-admin"], json={"clear_company_name": True, "clear_logo": True})
    assert r.json()["uses_default_header"] is True
    with Session(engine) as s:
        assert s.scalar(select(AuditLog).where(AuditLog.action == "branding.logo")) is not None


def test_mail_defaults_off_and_no_secret_values(env, monkeypatch):
    c, *_ = env
    v = c.get("/api/v1/admin/mail/settings", headers=H["t-admin"]).json()
    assert (v["enabled"], v["auto_send"], v["transport"], v["real_delivery_possible"]) == (False, False, "mock", False)
    assert "password" not in str(v).lower()
    assert c.patch("/api/v1/admin/mail/settings", headers=H["t-admin"], json={"auto_send": True}).status_code == 409
    assert c.patch("/api/v1/admin/mail/settings", headers=H["t-admin"],
                   json={"sender_address": "a@b.test\r\nBcc: x@y.test"}).status_code == 422
    r = c.post("/api/v1/admin/mail/test", headers=H["t-admin"], json={"to": "qa@example.test"})
    assert r.json() == {"transport": "mock", "real": False, "outcome": "accepted", "error": None}


def test_real_test_mail_blocked_without_operator_flag(env):
    c, *_ = env
    c.patch("/api/v1/admin/mail/settings", headers=H["t-admin"],
            json={"transport": "smtp_relay", "host": "relay.example.test", "enabled": True})
    r = c.post("/api/v1/admin/mail/test", headers=H["t-admin"], json={"to": "qa@example.test"})
    assert r.status_code == 409


def test_campaign_flow_with_rbac(env):
    c, engine, pub_id = env
    c.post("/api/v1/admin/mail/groups", headers=H["t-admin"], json={"slug": "weekly", "name": "주간", "kind": "weekly"})
    csv = "email,name\nA@example.test,a\nb@example.test,b\nbad,x\n".encode()
    r = c.post("/api/v1/admin/mail/recipients/import?group=weekly&consent=subscribed", headers=H["t-admin"],
               files={"file": ("r.csv", csv, "text/csv")})
    assert r.json()["added"] == 2 and r.json()["invalid"] == [{"line": 4, "reason": "invalid address"}]
    body = {"publication_id": pub_id, "group": "weekly", "mode": "production", "idempotency_key": "camp-0001"}
    assert c.post("/api/v1/admin/mail/campaigns", headers=H["t-editor"], json=body).status_code == 403
    camp = c.post("/api/v1/admin/mail/campaigns", headers=H["t-pub-a"], json=body).json()
    assert camp["status"] == "pending_approval" and camp["expected_count"] == 2
    assert c.post("/api/v1/admin/mail/campaigns", headers=H["t-pub-a"], json=body).json()["id"] == camp["id"]
    url = f"/api/v1/admin/mail/campaigns/{camp['id']}/approve"
    assert c.post(url, headers=H["t-pub-a"], json={"confirmed_count": 2}).status_code == 409  # self approval
    assert c.post(url, headers=H["t-pub-b"], json={"confirmed_count": 3}).status_code == 409  # wrong count
    r = c.post(url, headers=H["t-pub-b"], json={"confirmed_count": 2})
    assert r.json()["status"] == "queued" and r.json()["by_status"] == {"queued": 2}
    d = c.get(f"/api/v1/admin/mail/campaigns/{camp['id']}", headers=H["t-pub-a"]).json()
    assert {o["email"] for o in d["outbox"]} == {"a@example.test", "b@example.test"}
    oid = d["outbox"][0]["id"]
    assert c.post(f"/api/v1/admin/mail/outbox/{oid}/retry", headers=H["t-pub-a"], json={}).status_code == 409


def test_production_approval_blocked_when_real_transport_disabled(env):
    c, _, pub_id = env
    c.post("/api/v1/admin/mail/groups", headers=H["t-admin"], json={"slug": "weekly", "name": "w", "kind": "weekly"})
    c.patch("/api/v1/admin/mail/settings", headers=H["t-admin"], json={"transport": "sendmail"})
    camp = c.post("/api/v1/admin/mail/campaigns", headers=H["t-pub-a"],
                  json={"publication_id": pub_id, "group": "weekly", "mode": "production",
                        "idempotency_key": "camp-0002"}).json()
    r = c.post(f"/api/v1/admin/mail/campaigns/{camp['id']}/approve", headers=H["t-pub-b"], json={"confirmed_count": 0})
    assert r.status_code == 409


def test_public_lifecycle_and_csv(env):
    c, *_ = env
    r = c.get("/api/v1/public/lifecycle?status=expired").json()
    assert r["default_window"] == ["2021-11-28", "2026-11-28"] and [i["branch"] for i in r["items"]] == ["a"]
    assert r["items"][0]["source_url"].startswith("https://") and "superseded" not in r["items"][0]
    assert [i["branch"] for i in c.get("/api/v1/public/lifecycle?status=unknown").json()["items"]] == ["b"]
    assert [i["branch"] for i in c.get("/api/v1/public/lifecycle").json()["items"]] == ["c", "a", "b"]
    csv = c.get("/api/v1/public/lifecycle?status=expired&format=csv")
    assert csv.headers["content-type"].startswith("text/csv") and csv.text.count("\n") == 2
    assert c.get("/api/v1/public/lifecycle?status=bogus").status_code == 422
    assert "recipient" not in c.get("/api/v1/public/lifecycle").text


def test_backfill_job_without_adapters_reports_gap(env):
    c, *_ = env
    r = c.post("/api/v1/admin/jobs", headers=H["t-admin"],
               json={"type": "lifecycle_backfill", "idempotency_key": "init-0001", "mode": "initial",
                     "products": ["fixture-os"]})
    j = r.json()
    assert r.status_code == 202 and j["status"] == "partial" and j["range"] == ["2021-11-28", "2026-11-28"]
    assert j["gaps"][0]["reason"] == "no official source adapter configured" and j["added"] == 0


def test_unsubscribe_get_confirms_post_applies(env):
    c, engine, _ = env
    with Session(engine) as s:
        rc.upsert_recipient(s, "x@example.test", consent="subscribed")
        s.commit()
    tok = rc.make_unsubscribe_token(SECRET.encode(), "x@example.test")
    g = c.get("/api/v1/public/unsubscribe", params={"token": tok})
    assert g.status_code == 200 and "<form" in g.text
    with Session(engine) as s:
        assert not rc.is_suppressed(s, "x@example.test")  # GET did not unsubscribe
    p = c.post("/api/v1/public/unsubscribe", data={"token": tok})
    assert p.json() == {"unsubscribed": True}
    with Session(engine) as s:
        assert rc.is_suppressed(s, "x@example.test")
    assert c.post("/api/v1/public/unsubscribe", data={"token": tok + "x"}).status_code == 400


def test_logo_preview_endpoint(env):
    c, *_ = env
    assert c.get("/api/v1/admin/branding/logo").status_code == 401
    assert c.get("/api/v1/admin/branding/logo", headers=H["t-viewer"]).status_code == 403
    assert c.get("/api/v1/admin/branding/logo", headers=H["t-editor"]).status_code == 404
    c.post("/api/v1/admin/branding/logo", headers=H["t-admin"], files={"file": ("l.jpg", png(), "image/png")})
    r = c.get("/api/v1/admin/branding/logo", headers=H["t-editor"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content.startswith(b"\x89PNG")
    assert r.headers["content-security-policy"] == "default-src 'none'"


def test_sendmail_path_allowlist_and_check(env, monkeypatch):
    c, *_ = env
    r = c.patch("/api/v1/admin/mail/settings", headers=H["t-admin"], json={"sendmail_path": "/bin/sh"})
    assert r.status_code == 422 and "SENDMAIL_PATH" in r.json()["detail"]
    assert c.patch("/api/v1/admin/mail/settings", headers=H["t-admin"],
                   json={"sendmail_path": "/usr/sbin/sendmail"}).status_code == 200
    assert c.get("/api/v1/admin/mail/sendmail/check", headers=H["t-editor"]).status_code == 403
    r = c.get("/api/v1/admin/mail/sendmail/check", headers=H["t-admin"])
    body = r.json()
    assert r.status_code == 200 and body["path"] == "/usr/sbin/sendmail" and body["allowed"] is True
    assert body["ready"] is (not body["problems"])
    assert body["real_delivery_gates"]["env MAIL_ENABLED"] is False


def test_admin_add_unsubscribe_and_queue_metrics(env):
    c, engine, pub_id = env
    c.post("/api/v1/admin/mail/groups", headers=H["t-admin"], json={"slug": "qa", "name": "QA", "kind": "test"})
    r = c.post("/api/v1/admin/mail/recipients", headers=H["t-admin"],
               json={"email": "One@Example.test", "consent": "subscribed", "groups": ["qa"]})
    rid = r.json()["id"]
    assert r.status_code == 201 and r.json()["email"] == "one@example.test"
    c.post("/api/v1/admin/mail/recipients", headers=H["t-admin"],
           json={"email": "two@example.test", "consent": "subscribed", "groups": ["qa"]})
    camp = c.post("/api/v1/admin/mail/campaigns", headers=H["t-pub-a"],
                  json={"publication_id": pub_id, "group": "qa", "mode": "test", "idempotency_key": "camp-q-01"}).json()
    c.post(f"/api/v1/admin/mail/campaigns/{camp['id']}/approve", headers=H["t-pub-b"], json={"confirmed_count": 2})
    assert c.post(f"/api/v1/admin/mail/recipients/{rid}/unsubscribe", headers=H["t-editor"]).status_code == 403
    u = c.post(f"/api/v1/admin/mail/recipients/{rid}/unsubscribe", headers=H["t-admin"]).json()
    assert u == {"id": rid, "consent": "unsubscribed", "suppressed": True}
    lst = {x["email"]: x for x in c.get("/api/v1/admin/mail/recipients", headers=H["t-admin"]).json()}
    assert lst["one@example.test"]["suppressed"] and not lst["two@example.test"]["suppressed"]
    assert c.get("/api/v1/admin/mail/queue", headers=H["t-editor"]).status_code == 403
    q = c.get("/api/v1/admin/mail/queue", headers=H["t-pub-a"]).json()
    assert q["by_status"] == {"queued": 2} and q["due_now"] == 2 and q["rate_budget_now"] == q["rate_per_minute"]
    assert q["oldest_queued_seconds"] is not None and "example.test" not in str(q)
    with Session(engine) as s:
        a = s.scalar(select(AuditLog).where(AuditLog.action == "mail.recipient.unsubscribe"))
        assert a is not None and "example.test" not in str(a.meta) + a.target
    assert c.post(f"/api/v1/admin/mail/recipients/{'0' * 8}-0000-0000-0000-{'0' * 12}/unsubscribe",
                  headers=H["t-admin"]).status_code == 404
