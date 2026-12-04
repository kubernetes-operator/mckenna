"""Phase 6 Report Studio: build from approved data, locked facts, revisions, approve/publish, public views."""
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from makenna.api.app import create_app
from makenna.api.auth import Principal
from makenna.config import Settings
from makenna.db.models import Advisory, Base, Product, ProductVersion, Publication
from makenna.lifecycle.history import Observation, approve as approve_eos, record_observation
from makenna.reports import studio as rs
from tests.integration.test_pdf_one_page import CHROME

TODAY = date(2099, 3, 10)
H = {"editor": {"Authorization": "Bearer t-ed"}, "pub": {"Authorization": "Bearer t-pub"},
     "admin": {"Authorization": "Bearer t-admin"}}
SUMMARY = "가" * 100


@pytest.fixture()
def c(monkeypatch, tmp_path):
    monkeypatch.delenv("MAKENNA_LIFECYCLE_SOURCES", raising=False)
    monkeypatch.delenv("MAKENNA_CHROMIUM", raising=False)
    monkeypatch.setenv("MAKENNA_OBJECT_DIR", str(tmp_path / "obj"))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: TODAY)
    app.state.token_verifier = {"t-ed": Principal("ed", "editor"), "t-pub": Principal("pub", "publisher"),
                                "t-admin": Principal("admin-1", "admin")}.get
    with Session(engine) as s:
        k8s = Product(slug="kubernetes", name="Kubernetes", category="platform", enabled=True)
        cil = Product(slug="cilium", name="Cilium", category="cni", enabled=True)
        s.add_all([k8s, cil])
        s.flush()
        now = datetime(2099, 3, 1, tzinfo=timezone.utc)
        for prod, ver, rel, ok in ((k8s, "9.2.1", datetime(2099, 3, 8, tzinfo=timezone.utc), True),
                                   (cil, "9.20.2", datetime(2099, 3, 9, tzinfo=timezone.utc), True),
                                   (cil, "9.20.3", datetime(2099, 3, 9, tzinfo=timezone.utc), False),  # not approved
                                   (k8s, "9.1.0", datetime(2099, 1, 1, tzinfo=timezone.utc), True)):  # outside week
            s.add(ProductVersion(product_id=prod.id, raw_version=ver, normalized_version=ver, branch=ver[:3], channel="stable",
                                 release_at=rel, source_url=f"https://github.com/x/y/releases/tag/v{ver}",
                                 approved_at=now if ok else None))
        snap = {"issuer": "github:cilium/cilium", "advisory_id": "GHSA-aaaa-0001-0001", "product_slug": "cilium",
                "cves": ["CVE-2099-1001"], "title": "FIXTURE advisory", "severity": "high", "cvss_score": 7.5,
                "cvss_vector": None, "kev": True, "kev_added": None, "priority": "P0", "status": None,
                "affected": [{"package": "cilium", "range": ">= 9.20.0, < 9.20.2", "patched": "9.20.2"}],
                "published_at": "2099-03-07T00:00:00+00:00", "vendor_updated_at": None, "withdrawn": False,
                "source_url": "https://github.com/cilium/cilium/security/advisories/GHSA-aaaa-0001-0001", "verified_at": None}
        a = Advisory(issuer=snap["issuer"], advisory_id=snap["advisory_id"], product_id=cil.id, cves=snap["cves"],
                     title=snap["title"], severity="high", kev=True, priority="P0", affected=snap["affected"],
                     source_url=snap["source_url"], content_hash="h", approved_at=now, approved_hash="h", published_snapshot=snap)
        s.add(a)
        record_observation(s, Observation("kubernetes", "9.0", "eol", date(2099, 5, 1), "official", "planned",
                                          evidence_url="https://kubernetes.io/releases/"), today=TODAY)
        from makenna.db.models import LifecycleRecord
        approve_eos(s, [r.id for r in s.scalars(select(LifecycleRecord))], actor="fixture")
        s.commit()
        client = TestClient(app)
        client.engine, client.adv_id = engine, str(a.id)
    return client


def create(c, **body):
    r = c.post("/api/v1/admin/reports", headers=H["editor"], json={"kind": "weekly", **body})
    assert r.status_code == 201, r.text
    return r.json()


def blocks(rep):
    return {b["key"]: b for b in rep["manifest"]["blocks"]}


def test_weekly_draft_uses_approved_data_only(c):
    rep = create(c)
    b = blocks(rep)
    assert [r["cells"][1] for r in b["platform"]["rows"]] == ["9.2.1"]  # 9.1.0 outside the week
    assert [r["cells"][1] for r in b["components"]["rows"]] == ["9.20.2"]  # 9.20.3 not approved
    assert b["security"]["rows"][0]["cells"][:2] == ["P0", "GHSA-aaaa-0001-0001"]
    assert b["lifecycle"]["rows"][0]["cells"][-1] == "D-52"
    # topic is written automatically from the draft's own facts (2026-12-04 user request)
    t = b["topic"]
    assert t["auto"] is True and rep["problems"] == {"blocking": [], "warnings": []}
    assert "Kubernetes 9.2.1" in t["title"] and len(t["title"]) <= 60
    assert 90 <= len(t["summary"]) <= 110 and "9.2.1" in t["summary"]
    from makenna.ai import gateway as ai
    assert ai.check("topic", {"title": t["title"], "summary": t["summary"]}, ai.facts_for(rep["manifest"], "topic")) == []
    assert rep["issue_key"] == "weekly-2099-w11" and rep["revision_no"] == 1


def test_edit_locks_facts_and_revisions(c):
    rep = create(c)
    rid = rep["id"]
    edit = {"title": "FIXTURE 주간", "blocks": [
        {"key": "topic", "title": "이번 주 토픽", "summary": SUMMARY, "cells": ["HACK"]},
        {"key": "components", "include": [False], "rows": [{"cells": ["x", "0.0.0"]}]}],
        "order": ["topic", "security", "platform", "components", "lifecycle", "news", "foot"]}
    r = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={"base_revision_no": 1, "edits": edit})
    assert r.status_code == 200, r.text
    rep2 = r.json()
    b = blocks(rep2)
    assert rep2["revision_no"] == 2 and rep2["manifest"]["title"] == "FIXTURE 주간"
    assert b["components"]["rows"][0]["cells"][1] == "9.20.2" and b["components"]["rows"][0]["include"] is False  # fact kept
    assert [x["key"] for x in rep2["manifest"]["blocks"]][:2] == ["topic", "security"]
    # stale base revision -> conflict
    assert c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"],
                   json={"base_revision_no": 1, "edits": {}}).status_code == 409
    assert c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"],
                   json={"base_revision_no": 2, "edits": {"order": ["foot", "topic"]}}).status_code == 422
    r = c.post(f"/api/v1/admin/reports/{rid}/restore", headers=H["editor"], json={"revision_no": 1}).json()
    assert r["revision_no"] == 3 and r["manifest"]["title"] == "Infrastructure Weekly"
    assert [x["note"] for x in r["revisions"]][:1] == ["수정본 1 복원"]


def test_approve_publish_public_and_correction(c):
    rep = create(c)
    rid = rep["id"]
    rep = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": "topic", "title": "<b>토픽</b>", "summary": SUMMARY}]}}).json()
    assert c.post(f"/api/v1/admin/reports/{rid}/approve", headers=H["editor"], json={"revision_no": 2}).status_code == 403
    assert c.post(f"/api/v1/admin/reports/{rid}/publish", headers=H["pub"], json={"revision_no": 2}).status_code == 422  # not approved
    c.post(f"/api/v1/admin/reports/{rid}/approve", headers=H["pub"], json={"revision_no": 2})
    r = c.post(f"/api/v1/admin/reports/{rid}/publish", headers=H["pub"], json={"revision_no": 2})
    assert r.status_code == 200, r.text
    pub = r.json()["publications"][0]
    assert pub["slug"] == "weekly-2099-w11" and pub["pdf"] is False  # no Chromium configured
    assert c.post(f"/api/v1/admin/reports/{rid}/publish", headers=H["pub"], json={"revision_no": 2}).status_code == 409
    lst = c.get("/api/v1/public/reports").json()["items"]
    assert [x["slug"] for x in lst] == ["weekly-2099-w11"] and "published_by" not in lst[0]
    d = c.get("/api/v1/public/reports/weekly-2099-w11").json()
    assert blocks(d)["topic"]["title"] == "<b>토픽</b>"
    html = c.get("/api/v1/public/reports/weekly-2099-w11/html")
    assert "&lt;b&gt;토픽&lt;/b&gt;" in html.text and "<b>토픽" not in html.text  # escaped
    assert "default-src 'none'" in html.headers["content-security-policy"]
    assert 'rel="noopener noreferrer"' in html.text
    md = c.get("/api/v1/public/reports/weekly-2099-w11/md").text
    assert "| Kubernetes | 9\\.2\\.1 |" in md or "| Kubernetes | 9.2.1 |" in md
    assert c.get("/api/v1/public/reports/weekly-2099-w11/pdf").status_code == 404
    # 정정 발행: new approved revision replaces the old publication (history kept)
    rep = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 2, "edits": {"blocks": [{"key": "topic", "title": "정정된 토픽", "summary": SUMMARY}]}}).json()
    c.post(f"/api/v1/admin/reports/{rid}/approve", headers=H["pub"], json={"revision_no": 3})
    c.post(f"/api/v1/admin/reports/{rid}/publish", headers=H["pub"], json={"revision_no": 3})
    assert [x["slug"] for x in c.get("/api/v1/public/reports").json()["items"]] == ["weekly-2099-w11-r3"]
    assert c.get("/api/v1/public/reports/weekly-2099-w11").status_code == 404
    with Session(c.engine) as s:
        pubs = s.scalars(select(Publication)).all()
        assert len(pubs) == 2 and sum(1 for p in pubs if p.withdrawn_at) == 1
    adm = c.get("/api/v1/admin/publications", headers=H["editor"]).json()["items"]
    c.post(f"/api/v1/admin/publications/{adm[0]['id']}/withdraw", headers=H["pub"])
    assert c.get("/api/v1/public/reports").json()["items"] == []


def test_security_report_from_approved_advisory(c):
    r = c.post("/api/v1/admin/reports", headers=H["editor"], json={"kind": "security", "advisory_ids": [c.adv_id]})
    assert r.status_code == 201, r.text
    b = blocks(r.json())
    assert b["topic"]["badge"] == "P0" and b["impact"]["rows"][0]["cells"][2:] == [">= 9.20.0, < 9.20.2", "9.20.2"]
    bad = c.post("/api/v1/admin/reports", headers=H["editor"],
                 json={"kind": "security", "advisory_ids": ["00000000-0000-0000-0000-000000000000"]})
    assert bad.status_code == 422


@pytest.mark.skipif(not CHROME, reason="no Chromium available")
def test_publish_renders_one_page_pdf(c, monkeypatch):
    monkeypatch.setenv("MAKENNA_CHROMIUM", CHROME)
    rep = create(c)
    rid = rep["id"]
    c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": "topic", "title": "FIXTURE 토픽", "summary": SUMMARY}]}})
    c.post(f"/api/v1/admin/reports/{rid}/approve", headers=H["pub"], json={"revision_no": 2})
    r = c.post(f"/api/v1/admin/reports/{rid}/publish", headers=H["pub"], json={"revision_no": 2})
    assert r.status_code == 200, r.text
    assert r.json()["publications"][0]["pdf_pages"] == 1
    assert c.get("/api/v1/public/reports/weekly-2099-w11/pdf").content.startswith(b"%PDF")


def test_public_home_uses_published_data_only(c):
    h = c.get("/api/v1/public/home").json()
    assert h["latest_issue"] is None
    assert h["metrics"]["urgent_advisories"] == 1 and h["security_watch"][0]["advisory_id"] == "GHSA-aaaa-0001-0001"
    assert {v["version"] for v in h["recent_versions"]} == {"9.2.1", "9.20.2"}  # 9.20.3 unapproved
    assert h["metrics"]["eos_within_90d"] == 1
    rep = create(c)
    rid = rep["id"]
    c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": "topic", "title": "홈 토픽", "summary": SUMMARY}]}})
    c.post(f"/api/v1/admin/reports/{rid}/approve", headers=H["pub"], json={"revision_no": 2})
    c.post(f"/api/v1/admin/reports/{rid}/publish", headers=H["pub"], json={"revision_no": 2})
    assert c.get("/api/v1/public/home").json()["latest_issue"]["slug"] == "weekly-2099-w11"


def test_weekly_draft_automation_is_idempotent(c):
    from makenna.collect import weekly_draft
    from makenna.db.models import Notification, Report
    with Session(c.engine) as s:
        assert weekly_draft(s, TODAY) == "weekly-2099-w11"
        assert weekly_draft(s, TODAY) == "exists"
        s.commit()
        assert len(s.scalars(select(Report)).all()) == 1
        n = s.scalars(select(Notification)).one()
        assert n.kind == "weekly_draft" and n.link == "/admin/report-studio"
    rep = c.get("/api/v1/admin/reports", headers=H["editor"]).json()["items"][0]
    assert rep["status"] == "draft" and c.get("/api/v1/public/reports").json()["items"] == []  # never auto-published
