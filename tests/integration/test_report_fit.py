"""2026-12-04 user requests: automatic topic on draft creation, 표시 개수 (table display limits),
A4에 맞추기, approval refuses a revision that would not publish on one A4 page, and the security
admin list never hides items waiting for approval."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from makenna.db.models import Advisory, Product
from makenna.reports import compose
from makenna.reports import studio as rs
from makenna.security import advisories as sec
from tests.integration.test_pdf_one_page import CHROME
from tests.integration.test_reports import H, blocks, c, create  # noqa: F401  (fixture)


def add_advisories(c, n, *, approved=True, priority="P2", start=datetime(2099, 3, 5, tzinfo=timezone.utc)):
    with Session(c.engine) as s:
        prod = s.query(Product).filter_by(slug="cilium").one()
        for i in range(n):
            aid = f"GHSA-fit{priority.lower()}-{i:04d}-{'a' if approved else 'p'}"
            snap = {"issuer": "github:cilium/cilium", "advisory_id": aid, "product_slug": "cilium", "cves": [],
                    "title": f"FIXTURE advisory {i} with a reasonably long description line", "severity": "high",
                    "cvss_score": None, "cvss_vector": None, "kev": False, "kev_added": None, "priority": priority,
                    "status": None, "affected": [], "published_at": (start + timedelta(minutes=i)).isoformat(),
                    "vendor_updated_at": None, "withdrawn": False, "verified_at": None,
                    "source_url": f"https://github.com/cilium/cilium/security/advisories/{aid}"}
            s.add(Advisory(issuer=snap["issuer"], advisory_id=aid, product_id=prod.id, cves=[], title=snap["title"],
                           severity="high", kev=False, priority=priority, affected=[], source_url=snap["source_url"],
                           published_at=start + timedelta(minutes=i), content_hash=f"h{i}",
                           approved_at=start if approved else None, approved_hash=f"h{i}" if approved else None,
                           published_snapshot=snap if approved else None))
        s.commit()


def test_compose_is_fact_only_and_sized():
    m = {"kind": "weekly", "blocks": [
        {"key": "topic", "type": "topic", "title": "", "summary": ""},
        {"key": "platform", "type": "table", "rows": [{"cells": ["Kubernetes", "1.36.2", "2026-12-01"], "include": True}]},
        {"key": "components", "type": "table", "rows": [{"cells": [n, v, "2026-12-02"], "include": True}
                                                        for n, v in (("containerd", "2.4.3"), ("runc", "1.6.0"))]},
        {"key": "security", "type": "table", "rows": [{"cells": [p, "X", "y", "z"], "include": True} for p in ("P1", "P1", "P2")]},
        {"key": "lifecycle", "type": "table", "rows": [{"cells": ["Kubernetes", "1.35", "2027-02-28", "D-86"], "include": True},
                                                       {"cells": ["Ubuntu", "22.04", "2027-05", "D-178"], "include": True}]},
        {"key": "foot", "type": "foot"}]}
    compose.fill_topic(m)
    t = m["blocks"][0]
    assert t["title"].startswith("긴급 보안 권고 2건, Kubernetes 1.36.2 릴리스 외 2건") and len(t["title"]) <= 60
    assert 90 <= len(t["summary"]) <= 110, t["summary"]
    assert t["summary"].startswith(("보안 권고 3건 중 긴급 2건", "긴급 보안 권고 2건")) and "Kubernetes 1.35" in t["summary"]
    from makenna.ai import gateway as ai
    facts = {"tables": [{"rows": [r["cells"] for r in b.get("rows", [])]} for b in m["blocks"]]}
    assert ai.check("topic", {"title": t["title"], "summary": t["summary"]}, facts) == []
    # a person's wording is never overwritten
    m["blocks"][0].update(title="직접 쓴 제목", summary="직접 쓴 평")
    compose.fill_topic(m)
    assert m["blocks"][0]["title"] == "직접 쓴 제목" and m["blocks"][0]["summary"] == "직접 쓴 평"
    assert compose._josa("Kubernetes 1.30", ("은", "는")) == "은" and compose._josa("Rocky Linux 9", ("은", "는")) == "는"


def test_empty_week_still_gets_a_topic():
    m = {"kind": "weekly", "blocks": [{"key": "topic", "type": "topic", "title": "", "summary": ""}, {"key": "foot", "type": "foot"}]}
    compose.fill_topic(m)
    assert m["blocks"][0]["title"] and 90 <= len(m["blocks"][0]["summary"]) <= 110


def test_security_report_gets_a_summary(c):
    r = c.post("/api/v1/admin/reports", headers=H["editor"], json={"kind": "security", "advisory_ids": [c.adv_id]}).json()
    s = blocks(r)["topic"]["summary"]
    assert s.startswith("GHSA-aaaa-0001-0001 보안 권고입니다.") and "CISA KEV" in s


def test_display_limit_edit_and_render(c):
    add_advisories(c, 6)
    rep = create(c)
    rid = rep["id"]
    assert len(blocks(rep)["security"]["rows"]) == 7  # all kept in the draft (no hidden truncation)
    bad = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": "security", "limit": 99}]}})
    assert bad.status_code == 422
    rep = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": "security", "limit": 3}]}}).json()
    assert blocks(rep)["security"]["limit"] == 3
    html = c.get(f"/api/v1/admin/reports/{rid}/preview.html", headers=H["editor"]).text
    assert "외 4건 생략" in html and html.count(">GHSA-fitp2-") == 2  # P0 fixture row first, then 2 of 6
    body, text, md = rs.render_body(rep["manifest"])
    assert "_외 4건 생략_" in md
    rep = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 2, "edits": {"blocks": [{"key": "security", "limit": None}]}}).json()
    assert "limit" not in blocks(rep)["security"]


def test_security_admin_never_hides_pending(c):
    add_advisories(c, 12, approved=True, priority="P2")
    add_advisories(c, 3, approved=False, priority="pending")
    with Session(c.engine) as s:
        rows = sec.admin_list(s, limit=5)
        assert [r["approval"] for r in rows[:3]] == ["pending"] * 3
        assert sec.summary(s, datetime(2000, 1, 1, tzinfo=timezone.utc))["pending"] == 3
    d = c.get("/api/v1/admin/security", headers=H["admin"]).json()
    assert d["matching"] == 16 and d["summary"]["pending"] == 3


@pytest.mark.skipif(not CHROME, reason="no Chromium available")
def test_long_week_is_fitted_and_approval_checks_a4(c, monkeypatch):
    add_advisories(c, 25)
    # without a renderer the draft keeps every row -> would not fit
    rep = create(c)
    rid = rep["id"]
    assert "limit" not in blocks(rep)["security"]
    monkeypatch.setenv("MAKENNA_CHROMIUM", CHROME)
    assert c.post(f"/api/v1/admin/reports/{rid}/a4-check", headers=H["editor"]).json()["pages"] > 1
    r = c.post(f"/api/v1/admin/reports/{rid}/approve", headers=H["pub"], json={"revision_no": 1})
    assert r.status_code == 422 and "A4" in r.json()["detail"]  # refused at approval, not at publish
    fit = c.post(f"/api/v1/admin/reports/{rid}/a4-fit", headers=H["editor"]).json()
    assert fit["ok"] is True and 1 <= fit["limits"]["security"] < 26
    rep = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": k, "limit": v} for k, v in fit["limits"].items()]}}).json()
    assert c.post(f"/api/v1/admin/reports/{rid}/approve", headers=H["pub"], json={"revision_no": 2}).status_code == 200
    assert c.post(f"/api/v1/admin/reports/{rid}/publish", headers=H["pub"], json={"revision_no": 2}).status_code == 200
    # a new draft created with the renderer available starts on one page
    rep2 = create(c)
    assert blocks(rep2)["security"].get("limit") is not None
    assert c.post(f"/api/v1/admin/reports/{rep2['id']}/a4-check", headers=H["editor"]).json()["pages"] == 1
    assert "A4 맞춤" in rep2["revisions"][0]["note"]


def test_empty_version_tables_say_no_version_this_week(c):
    rep = create(c)
    rid = rep["id"]
    rep = c.patch(f"/api/v1/admin/reports/{rid}/draft", headers=H["editor"], json={
        "base_revision_no": 1, "edits": {"blocks": [{"key": "platform", "include": [False]},
                                                    {"key": "lifecycle", "include": [False]}]}}).json()
    html = c.get(f"/api/v1/admin/reports/{rid}/preview.html", headers=H["editor"]).text
    assert html.count("금주에 발표된 버전 정보는 없습니다.") == 1  # platform only (components still has a row)
    assert "해당 기간에 승인된 항목이 없습니다." in html  # other tables keep the general wording
    _, text, md = rs.render_body(rep["manifest"])
    assert "금주에 발표된 버전 정보는 없습니다." in text and "_금주에 발표된 버전 정보는 없습니다._" in md
    m = {"kind": "weekly", "blocks": [{"key": "topic", "type": "topic", "title": "", "summary": ""}, {"key": "foot", "type": "foot"}]}
    assert compose.fill_topic(m)["blocks"][0]["summary"].startswith("금주에 발표된 버전 정보는 없습니다.")
