"""EOS publication approval (user decision 2026-11-30): public shows approved revisions only.
Fictional FIXTURE values only."""
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from makenna.api.app import create_app
from makenna.api.auth import Principal
from makenna.config import Settings
from makenna.db.models import AuditLog, Base, LifecycleRecord

TODAY = date(2050, 1, 1)
H = {"admin": {"Authorization": "Bearer t-admin"}, "editor": {"Authorization": "Bearer t-editor"}}
URL = "https://access.redhat.com/product-life-cycles/?product=Red%20Hat%20Enterprise%20Linux"


@pytest.fixture()
def c(monkeypatch):
    monkeypatch.delenv("MAKENNA_LIFECYCLE_SOURCES", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: TODAY)
    app.state.token_verifier = {"t-admin": Principal("admin-1", "admin"), "t-editor": Principal("ed", "editor")}.get
    client = TestClient(app)
    client.engine = engine
    return client


def enter(c, **kw):
    b = {"product": "rhel", "branch": "99", "phase": "security", "end_date": "2099-05-31",
         "evidence_url": URL, "verified_on": "2049-12-30"}
    b.update(kw)
    r = c.post("/api/v1/admin/lifecycle/manual", headers=H["admin"], json=b)
    assert r.status_code == 200, r.text
    return r.json()


def approve(c, ids, who="admin"):
    return c.post("/api/v1/admin/lifecycle/approve", headers=H[who], json={"ids": ids})


def public(c, **params):
    return c.get("/api/v1/public/lifecycle", params={"product": "rhel", **params}).json()


def admin(c, **params):
    return c.get("/api/v1/admin/lifecycle", headers=H["admin"], params={"product": "rhel", **params}).json()


def test_pending_until_approved_and_summary(c):
    e = enter(c)
    assert public(c)["items"] == [] and public(c)["summary"]["tracked_products"] == 0
    a = admin(c)
    assert [x["approval"] for x in a["items"]] == ["pending"] and a["summary"]["pending_approval"] == 1
    r = approve(c, [e["id"]]).json()
    assert r["approved"] == 1 and r["already"] == 0
    assert approve(c, [e["id"]]).json()["already"] == 1  # idempotent
    assert [x["branch"] for x in public(c)["items"]] == ["99"]
    assert admin(c)["items"][0]["approval"] == "approved" and admin(c)["summary"]["pending_approval"] == 0
    assert "pending_approval" not in public(c)["summary"]
    csv = c.get("/api/v1/public/lifecycle", params={"format": "csv"}).text
    assert "2099-05-31" in csv


def test_revision_keeps_last_approved_public(c):
    first = enter(c)
    approve(c, [first["id"]])
    second = enter(c, end_date="2099-08-31")  # vendor changed the date -> new revision, pending
    assert second["result"] == "revised" and second["approval"] == "pending"
    assert [x["end_date"] for x in public(c)["items"]] == ["2099-05-31"]  # old approved stays public
    row = admin(c)["items"][0]
    assert row["end_date"] == "2099-08-31" and row["approval"] == "pending"
    assert row["published_end_date"] == "2099-05-31"  # admin sees what the public currently shows
    assert approve(c, [first["id"]]).json()["refused"] == 1  # superseded revision cannot be approved
    approve(c, [second["id"]])
    assert [x["end_date"] for x in public(c)["items"]] == ["2099-08-31"]
    assert admin(c)["items"][0]["published_end_date"] is None
    # filters apply to the published revision, never to an older approved one
    assert public(c, status="active", end_to="2099-06-30")["items"] == []


def test_reconfirm_does_not_need_reapproval(c):
    e = enter(c)
    approve(c, [e["id"]])
    again = enter(c, verified_on="2050-01-01")
    assert again["result"] == "unchanged" and again["approval"] == "approved"
    assert public(c)["items"][0]["verified_at"].startswith("2049-12-31T15:00")  # 2050-01-01 KST


def test_admin_only_and_audited(c):
    e = enter(c)
    assert approve(c, [e["id"]], who="editor").status_code == 403
    assert c.get("/api/v1/admin/lifecycle", headers=H["editor"]).status_code == 403
    assert c.post("/api/v1/admin/lifecycle/approve", json={"ids": [e["id"]]}).status_code == 401
    assert c.post("/api/v1/admin/lifecycle/approve", headers=H["admin"], json={"ids": []}).status_code == 422
    assert approve(c, ["00000000-0000-0000-0000-000000000000"]).json()["refused"] == 1
    approve(c, [e["id"]])
    with Session(c.engine) as s:
        rec = s.scalars(select(LifecycleRecord)).one()
        assert rec.approved_by == "admin-1" and rec.approved_at is not None
        a = s.scalars(select(AuditLog).where(AuditLog.action == "lifecycle.approve")).all()
        assert a[-1].meta["approved"] == [e["id"]]


def unpublish(c, ids, who="admin"):
    return c.post("/api/v1/admin/lifecycle/unpublish", headers=H[who], json={"ids": ids, "reason": "FIXTURE 확인 필요"})


def test_unpublish_hides_key_and_reapprove_restores(c):
    first = enter(c)
    approve(c, [first["id"]])
    second = enter(c, end_date="2099-08-31")
    approve(c, [second["id"]])
    r = unpublish(c, [second["id"]]).json()
    assert r == {"unpublished": 1, "not_public": 0, "refused": 0}
    # nothing older resurfaces: the key is gone from the public page, API and CSV
    assert public(c)["items"] == []
    assert "2099-0" not in c.get("/api/v1/public/lifecycle", params={"format": "csv"}).text
    row = admin(c)["items"][0]
    assert row["approval"] == "unpublished" and row["public"] is False
    assert unpublish(c, [second["id"]]).json()["not_public"] == 1  # already hidden
    assert approve(c, [second["id"]]).json()["approved"] == 1  # 다시 승인 = 다시 공개
    assert [x["end_date"] for x in public(c)["items"]] == ["2099-08-31"]
    assert admin(c)["items"][0]["approval"] == "approved"


def test_unpublish_while_new_revision_pending(c):
    first = enter(c)
    approve(c, [first["id"]])
    second = enter(c, end_date="2099-08-31")  # pending; older approved date is public
    assert admin(c)["items"][0]["public"] is True
    unpublish(c, [second["id"]])
    assert public(c)["items"] == []
    row = admin(c)["items"][0]
    assert row["approval"] == "pending" and row["public"] is False and row["published_end_date"] is None


def test_unpublish_admin_only_and_audited(c):
    e = enter(c)
    approve(c, [e["id"]])
    assert unpublish(c, [e["id"]], who="editor").status_code == 403
    assert unpublish(c, ["00000000-0000-0000-0000-000000000000"]).json()["refused"] == 1
    unpublish(c, [e["id"]])
    with Session(c.engine) as s:
        rec = s.scalars(select(LifecycleRecord)).one()
        assert rec.unpublished_by == "admin-1" and rec.approved_at is not None  # approval history kept
        a = s.scalars(select(AuditLog).where(AuditLog.action == "lifecycle.unpublish")).all()[-1]
        assert a.meta["unpublished"] == [e["id"]] and a.meta["reason"] == "FIXTURE 확인 필요"
