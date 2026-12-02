"""Phase 4 security advisories. FIXTURE feeds only (fictional identifiers)."""
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from makenna.api.app import create_app
from makenna.api.auth import Principal
from makenna.config import Settings
from makenna.db.models import Advisory, AdvisoryRevision, AuditLog, Base
from makenna.lifecycle.official import Fetched, SourceError
from makenna.security import advisories as sa
from makenna.versions import releases as vr

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "security"
H = {"admin": {"Authorization": "Bearer t-admin"}, "editor": {"Authorization": "Bearer t-ed"}}
AT = datetime(2099, 3, 1, tzinfo=timezone.utc)


class Feeds:
    def __init__(self):
        self.ghsa_sev = "high"
        self.kev_fail = False
        self.calls = []

    def k8s(self, url):
        self.calls.append(url)
        return Fetched(url, url, 200, "application/json", (FIX / "k8s_feed.json").read_bytes(), AT)

    def gh(self, url):
        self.calls.append(url)
        repo = url.split("/repos/")[1].split("/security-advisories")[0]
        body = (FIX / "ghsa.json").read_text().replace("example-org/fixture", repo)
        data = json.loads(body)
        data[0]["severity"] = self.ghsa_sev
        return Fetched(url, url, 200, "application/json", json.dumps(data).encode(), AT)

    def kev(self, url):
        self.calls.append(url)
        if self.kev_fail:
            raise SourceError("HTTP 503")
        return Fetched(url, url, 200, "application/json", (FIX / "kev.json").read_bytes(), AT)


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.delenv("MAKENNA_LIFECYCLE_SOURCES", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: date(2099, 3, 1))
    app.state.token_verifier = {"t-admin": Principal("admin-1", "admin"), "t-ed": Principal("ed", "editor")}.get
    feeds = Feeds()
    app.state.security_fetch = {"k8s": feeds.k8s, "gh": feeds.gh, "kev": feeds.kev}
    return TestClient(app), engine, feeds


def collect(c, key, products=("kubernetes", "cilium")):
    r = c.post("/api/v1/admin/jobs", headers=H["admin"],
               json={"type": "security_collect", "idempotency_key": key, "products": list(products)})
    assert r.status_code == 202, r.text
    return r.json()


def admin(c, **params):
    return c.get("/api/v1/admin/security", headers=H["admin"], params=params).json()


def test_parsers():
    k = sa.parse_k8s_feed(Fetched("u", "u", 200, "", (FIX / "k8s_feed.json").read_bytes(), AT))
    assert [x["advisory_id"] for x in k] == ["CVE-2099-0001", "CVE-2099-0002", "CVE-2099-0003"]  # bad id / foreign link skipped
    assert (k[0]["severity"], k[0]["cvss_score"]) == ("critical", 9.8) and k[0]["cvss_vector"].startswith("CVSS:3.1/AV:N")
    assert (k[1]["severity"], k[1]["cvss_score"]) == ("medium", 4.3) and k[2]["severity"] is None
    g = sa.parse_ghsa(Fetched("u", "u", 200, "", (FIX / "ghsa.json").read_bytes().replace(b"example-org/fixture", b"cilium/cilium"), AT), "cilium")
    assert [x["advisory_id"] for x in g] == ["GHSA-aaaa-0001-0001", "GHSA-aaaa-0002-0002"]  # draft skipped
    assert g[0]["affected"] == [{"package": "fixture", "range": ">= 9.1.0, < 9.1.5", "patched": "9.1.5"}]
    assert sa.priority("low", True) == "P0" and sa.priority("critical", False) == "P1" and sa.priority(None, False) == "pending"


def test_collect_priorities_and_approval_snapshot(env):
    c, engine, feeds = env
    r = collect(c, "sec-000001")
    assert r["status"] == "succeeded" and r["added"] == 5
    assert all(u.startswith(("https://kubernetes.io/", "https://api.github.com/", "https://www.cisa.gov/")) for u in feeds.calls)
    items = {x["advisory_id"]: x for x in admin(c)["items"]}
    assert items["GHSA-aaaa-0001-0001"]["priority"] == "P0" and items["GHSA-aaaa-0001-0001"]["kev"]  # KEV listed
    assert items["CVE-2099-0001"]["priority"] == "P1" and items["CVE-2099-0003"]["priority"] == "pending"
    assert list(items)[0] == "GHSA-aaaa-0001-0001"  # P0 first
    assert c.get("/api/v1/public/security").json()["items"] == []  # nothing public before approval
    gid = items["GHSA-aaaa-0001-0001"]["id"]
    assert c.post("/api/v1/admin/security/approve", headers=H["admin"], json={"ids": [gid]}).json()["changed"] == 1
    pub = c.get("/api/v1/public/security").json()["items"]
    assert [x["advisory_id"] for x in pub] == ["GHSA-aaaa-0001-0001"] and "id" not in pub[0] and "approval" not in pub[0]
    assert pub[0]["source_url"] == "https://github.com/cilium/cilium/security/advisories/GHSA-aaaa-0001-0001"
    # vendor revises severity -> revision recorded, public keeps the approved snapshot until re-approval
    feeds.ghsa_sev = "critical"
    r2 = collect(c, "sec-000002")
    assert r2["revised"] == 1 and r2["added"] == 0
    row = next(x for x in admin(c, state="changed")["items"])
    assert row["advisory_id"] == "GHSA-aaaa-0001-0001" and row["severity"] == "critical" and row["changed_since_approval"]
    assert c.get("/api/v1/public/security").json()["items"][0]["severity"] == "high"
    c.post("/api/v1/admin/security/approve", headers=H["admin"], json={"ids": [gid]})
    assert c.get("/api/v1/public/security").json()["items"][0]["severity"] == "critical"
    with Session(engine) as s:
        a = s.scalars(select(Advisory).where(Advisory.advisory_id == "GHSA-aaaa-0001-0001")).one()
        revs = s.scalars(select(AdvisoryRevision).where(AdvisoryRevision.advisory_id == a.id)).all()
        assert [r.changed for r in revs] == [["created"], ["severity"]]
    # 공개 취소 + CSV
    c.post("/api/v1/admin/security/unpublish", headers=H["admin"], json={"ids": [gid]})
    assert c.get("/api/v1/public/security").json()["items"] == []
    assert "GHSA" not in c.get("/api/v1/public/security", params={"format": "csv"}).text


def test_kev_failure_is_reported_not_silent(env):
    c, _, feeds = env
    feeds.kev_fail = True
    r = collect(c, "sec-000003", ["kubernetes"])
    assert r["status"] == "partial" and r["products"]["cisa-kev"]["ok"] is False
    assert all(not x["kev"] for x in admin(c)["items"])


def test_watch_toggle_admin_only_and_dashboard(env):
    c, engine, _ = env
    assert c.put("/api/v1/admin/security/watch", headers=H["editor"], json={"enabled": True}).status_code == 403
    assert c.get("/api/v1/admin/jobs", headers=H["admin"]).json()["security_watch"]["enabled"] is False
    st = c.put("/api/v1/admin/security/watch", headers=H["admin"], json={"enabled": True}).json()
    assert st["enabled"] and st["interval_minutes"] == 15 and st["updated_by"] == "admin-1"
    collect(c, "sec-000004")
    d = c.get("/api/v1/admin/dashboard", headers=H["admin"]).json()
    assert d["pending"]["security"] == 5 and d["security_watch"]["enabled"]
    with Session(engine) as s:
        assert s.scalars(select(AuditLog).where(AuditLog.action == "security.watch")).first() is not None


def test_cli_watch_off_exits_without_fetching(monkeypatch, tmp_path):
    from makenna import collect as cl
    url = f"sqlite:///{tmp_path / 'w.db'}"
    eng = create_engine(url)
    Base.metadata.create_all(eng)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr("sys.argv", ["collect", "--watch", "--triggered-by", "scheduler"])
    monkeypatch.setattr(sa, "collect", lambda *a, **k: pytest.fail("must not collect while watch is off"))
    assert cl.main() == 0


@pytest.mark.skipif(__import__("os").environ.get("MAKENNA_LIVE_SOURCES") != "1",
                    reason="live security feeds check is opt-in (MAKENNA_LIVE_SOURCES=1)")
@pytest.mark.parametrize("src", ["kubernetes", "cisa-kev", *sa.GHSA_PROJECTS])
def test_live_security_sources(src):
    if src == "kubernetes":
        assert sa.parse_k8s_feed(sa.lo.fetch_official(sa.K8S_FEED))
    elif src == "cisa-kev":
        assert len(sa.parse_kev(sa.fetch_kev(sa.KEV_URL))) > 100
    else:
        sa.parse_ghsa(vr.fetch_github(sa.ghsa_url(src)), src)  # may be empty for some projects


def test_urgent_advisories_raise_one_alert_each(env):
    c, engine, feeds = env
    collect(c, "sec-000010")
    items = c.get("/api/v1/admin/notifications", headers=H["admin"]).json()["items"]
    urgent = [x for x in items if x["kind"] == "security_urgent"]
    assert {x["title"].split()[0] for x in urgent} == {"P0", "P1"} and len(urgent) == 2  # GHSA (KEV) + CVE-2099-0001
    assert all(x["link"].startswith("/admin/security?q=") for x in urgent)
    collect(c, "sec-000011")  # same content again -> no duplicate alerts
    assert len([x for x in c.get("/api/v1/admin/notifications", headers=H["admin"]).json()["items"]
                if x["kind"] == "security_urgent"]) == 2
    feeds.ghsa_sev = "critical"  # revision of an urgent advisory -> new alert
    collect(c, "sec-000012")
    items = c.get("/api/v1/admin/notifications", headers=H["admin"]).json()["items"]
    assert any("변경" in x["title"] for x in items)
    r = c.post("/api/v1/admin/notifications/read", headers=H["admin"], json={"ids": [x["id"] for x in items]})
    assert r.json()["read"] == len(items)
    assert c.get("/api/v1/admin/notifications", headers=H["admin"]).json()["items"] == []
    assert c.get("/api/v1/admin/dashboard", headers=H["admin"]).json()["notifications"] == []
