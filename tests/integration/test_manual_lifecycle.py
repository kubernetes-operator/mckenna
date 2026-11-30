"""Manual entry of official lifecycle dates (RHEL). Fictional FIXTURE values only."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from makenna.api.app import create_app
from makenna.api.auth import Principal
from makenna.config import Settings
from makenna.db.models import AuditLog, Base, LifecycleRecord
from makenna.lifecycle import manual as lm
from makenna.lifecycle.history import LifecycleError

TODAY = date(2050, 1, 1)
H = {"admin": {"Authorization": "Bearer t-admin"}, "editor": {"Authorization": "Bearer t-editor"}}
URL = "https://access.redhat.com/product-life-cycles/?product=Red%20Hat%20Enterprise%20Linux"


@pytest.fixture()
def api(monkeypatch):
    monkeypatch.delenv("MAKENNA_LIFECYCLE_SOURCES", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: TODAY)
    app.state.token_verifier = {"t-admin": Principal("admin-1", "admin"), "t-editor": Principal("ed", "editor")}.get
    return TestClient(app), engine


def body(**kw):
    b = {"product": "rhel", "branch": "99", "phase": "security", "end_date": "2099-05-31",
         "evidence_url": URL, "verified_on": "2049-12-30", "support_conditions": "Maintenance support"}
    b.update(kw)
    return b


def post(c, who="admin", **kw):
    return c.post("/api/v1/admin/lifecycle/manual", headers=H[who], json=body(**kw))


def test_meta_has_check_page_link(api):
    c, _ = api
    m = {x["product"]: x for x in c.get("/api/v1/admin/lifecycle/manual", headers=H["admin"]).json()["products"]}
    assert m["rhel"]["check_page"] == URL and "access.redhat.com" in m["rhel"]["evidence_hosts"]


def test_entry_shows_publicly_with_last_checked_and_link(api):
    c, engine = api
    r = post(c)
    assert r.status_code == 200, r.text
    assert r.json()["result"] == "added" and r.json()["date_kind"] == "planned"
    assert r.json()["approval"] == "pending"  # entered != published
    assert c.get("/api/v1/public/lifecycle", params={"product": "rhel"}).json()["items"] == []
    c.post("/api/v1/admin/lifecycle/approve", headers=H["admin"], json={"ids": [r.json()["id"]]})
    rows = c.get("/api/v1/public/lifecycle", params={"product": "rhel"}).json()["items"]
    assert len(rows) == 1
    row = rows[0]
    assert row["source_url"] == URL and row["provenance"] == "official" and row["entry_method"] == "manual"
    assert row["verified_at"].startswith("2049-12-29T15:00")  # 2049-12-30 00:00 KST
    assert not {"entered_by", "approved_by", "approval", "id"} & set(row)  # operator identity is not public
    with Session(engine) as s:
        rec = s.scalars(select(LifecycleRecord)).one()
        assert rec.entered_by == "admin-1" and rec.entry_method == "manual"
        a = s.scalars(select(AuditLog).where(AuditLog.action == "lifecycle.manual_entry")).one()
        assert a.meta["result"] == "added"


def test_reconfirm_updates_last_checked_only_forward(api):
    c, engine = api
    post(c)
    r = post(c, verified_on="2050-01-01")
    assert r.json()["result"] == "unchanged"
    r = post(c, verified_on="2049-06-01")  # older check never moves the date back
    assert r.json()["result"] == "unchanged" and r.json()["verified_at"][:10] >= "2049-12-31"
    with Session(engine) as s:
        assert len(s.scalars(select(LifecycleRecord)).all()) == 1


def test_changed_date_appends_revision(api):
    c, engine = api
    post(c)
    r = post(c, end_date="2099-06-30")
    assert r.json()["result"] == "revised"
    with Session(engine) as s:
        recs = s.scalars(select(LifecycleRecord)).all()
        assert len(recs) == 2 and sum(1 for x in recs if x.superseded_by_id is None) == 1


def test_month_precision(api):
    c, _ = api
    r = post(c, branch="98", end_date="2099-02-01", precision="month")
    assert r.json()["end_date"] == "2099-02-28" and r.json()["precision"] == "month"


@pytest.mark.parametrize("kw, msg", [
    ({"evidence_url": "http://access.redhat.com/x"}, "https"),
    ({"evidence_url": "https://example.com/rhel"}, "공식 사이트"),
    ({"evidence_url": "https://access.redhat.com.evil.example/"}, "공식 사이트"),
    ({"verified_on": "2050-01-03"}, "미래"),
    ({"branch": "9; drop"}, "버전"),
    ({"product": "debian"}, "unknown product"),
])
def test_validation(api, kw, msg):
    c, engine = api
    r = post(c, **kw)
    assert r.status_code == 422 and msg in r.text
    with Session(engine) as s:
        assert s.scalars(select(LifecycleRecord)).first() is None


def test_admin_only(api):
    c, _ = api
    assert post(c, who="editor").status_code == 403
    assert c.post("/api/v1/admin/lifecycle/manual", json=body()).status_code == 401


def test_control_chars_stripped():
    now = datetime(2050, 1, 1, 3, tzinfo=timezone.utc)
    o = lm.to_observation(lm.ManualEntry("rhel", "99", "general", date(2099, 1, 1), URL, date(2050, 1, 1),
                                         support_conditions="Full\x00 support‮"), actor="a", now=now)
    assert o.support_conditions == "Full support" and o.verified_at == now
    with pytest.raises(LifecycleError):
        lm.to_observation(lm.ManualEntry("rhel", "99", "general", date(2099, 1, 1), URL, date(2050, 1, 1),
                                         support_conditions="x" * 201), actor="a", now=now)
    assert now - timedelta(0) == now
