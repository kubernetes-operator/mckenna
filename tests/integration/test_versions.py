"""Phase 2 version tracking: GitHub releases parser, collection, approval, public view. FIXTURE data only."""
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
from makenna.db.models import AuditLog, Base, JobRun, ProductVersion
from makenna.lifecycle.official import Fetched, SourceError
from makenna.versions import releases as vr

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "github" / "releases.json"
TODAY = date(2099, 3, 5)
H = {"admin": {"Authorization": "Bearer t-admin"}, "editor": {"Authorization": "Bearer t-ed"}}


def body_for(repo: str) -> bytes:
    return FIX.read_text().replace("example-org/fixture", repo).encode()


def fake_fetch(calls, fail=()):
    def f(url):
        calls.append(url)
        repo = url.split("/repos/")[1].split("/releases")[0]
        slug = next(s for s, p in vr.CATALOG.items() if p.repo == repo)
        if slug in fail:
            raise SourceError("HTTP 503")
        return Fetched(url, url, 200, "application/json", body_for(repo), datetime(2099, 3, 5, tzinfo=timezone.utc))
    return f


@pytest.fixture()
def api(monkeypatch):
    monkeypatch.delenv("MAKENNA_LIFECYCLE_SOURCES", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: TODAY)
    app.state.token_verifier = {"t-admin": Principal("admin-1", "admin"), "t-ed": Principal("ed", "editor")}.get
    calls = []
    app.state.versions_fetch = fake_fetch(calls)
    return TestClient(app), engine, calls, app


def collect(c, key, products=()):
    r = c.post("/api/v1/admin/jobs", headers=H["admin"],
               json={"type": "versions_collect", "idempotency_key": key, "products": list(products)})
    assert r.status_code == 202, r.text
    return r.json()


def test_parse_releases_rules():
    p = vr.CATALOG["helm"]
    f = Fetched("u", "u", 200, "", body_for(p.repo), datetime(2099, 3, 5, tzinfo=timezone.utc))
    rels = {r.version: r for r in vr.parse_releases(f, p)}
    # draft, non-semver tag and a foreign evidence URL are skipped
    assert set(rels) == {"9.3.0-rc.1", "9.2.1", "9.2.0", "9.1.5", "9.1.4", "9.0.9", "8.9.9", "8.8.0"}
    assert rels["9.3.0-rc.1"].channel == "prerelease" and rels["9.2.1"].channel == "stable"
    assert rels["9.2.1"].url == "https://github.com/helm/helm/releases/tag/v9.2.1"
    with pytest.raises(vr.SourceFormatError):
        vr.parse_releases(Fetched("u", "u", 200, "", b'{"message":"x"}', f.retrieved_at), p)


def test_collect_approve_and_public_view(api):
    c, engine, calls, _ = api
    r = collect(c, "versions-0001", ["kubernetes", "helm"])
    assert r["status"] == "succeeded" and r["added"] == 16
    assert all(u.startswith("https://api.github.com/repos/") for u in calls) and len(calls) == 2
    assert c.get("/api/v1/public/versions").json()["items"] == []  # not public before approval
    adm = c.get("/api/v1/admin/versions", headers=H["admin"]).json()
    k8s = next(i for i in adm["items"] if i["product_slug"] == "kubernetes")
    assert [(x["kind"], x["version"]) for x in k8s["rows"]] == [
        ("latest", "9.2.1"), ("minor", "9.1.5"), ("minor", "9.0.9"), ("minor", "8.9.9"), ("prerelease", "9.3.0-rc.1")]
    assert adm["pending_approval"] == 10
    ids = [x["id"] for x in k8s["rows"]]
    assert c.post("/api/v1/admin/versions/approve", headers=H["admin"], json={"ids": ids}).json()["changed"] == 5
    pub = c.get("/api/v1/public/versions").json()["items"]
    assert [i["product_slug"] for i in pub] == ["kubernetes"]
    row = pub[0]["rows"][0]
    assert row["version"] == "9.2.1" and row["source_url"].startswith("https://github.com/kubernetes/kubernetes/releases/")
    assert "approval" not in row and "id" not in row
    csv = c.get("/api/v1/public/versions", params={"format": "csv"}).text
    assert "9.2.1" in csv and "helm" not in csv.lower()
    # 공개 취소
    c.post("/api/v1/admin/versions/unpublish", headers=H["admin"], json={"ids": [ids[0]]})
    assert pub != c.get("/api/v1/public/versions").json()["items"]
    with Session(engine) as s:
        assert s.scalars(select(AuditLog).where(AuditLog.action == "versions.approve")).first() is not None


def test_rerun_is_idempotent_and_partial_failure(api):
    c, engine, calls, app = api
    first = collect(c, "versions-0002", ["etcd"])
    again = collect(c, "versions-0003", ["etcd"])
    assert again["added"] == 0 and again["unchanged"] == first["added"]
    assert collect(c, "versions-0002", ["etcd"])["job_id"] == first["job_id"]  # same key -> same run
    app.state.versions_fetch = fake_fetch(calls, fail={"runc"})
    r = collect(c, "versions-0004", ["runc", "etcd"])
    assert r["status"] == "partial" and r["products"]["runc"]["ok"] is False
    with Session(engine) as s:
        assert len(s.scalars(select(JobRun)).all()) == 3
        etcd = s.scalars(select(ProductVersion)).all()
        assert len({(v.normalized_version, v.channel) for v in etcd}) == len(etcd)
    jobs = c.get("/api/v1/admin/jobs", headers=H["admin"]).json()
    assert {j["type"] for j in jobs["jobs"]} == {"lifecycle_backfill", "versions_collect", "security_collect", "kubespray_collect", "news_collect"}
    assert jobs["runs"][0]["job"] == "versions" and jobs["runs"][0]["status"] == "partial"


def test_admin_only_and_unknown_product(api):
    c, *_ = api
    assert c.get("/api/v1/admin/versions", headers=H["editor"]).status_code == 403
    r = c.post("/api/v1/admin/jobs", headers=H["admin"],
               json={"type": "versions_collect", "idempotency_key": "versions-0009", "products": ["nope"]})
    assert r.status_code == 422


def test_github_token_header_from_env(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert "Authorization" not in vr.github_headers()
    monkeypatch.setenv("GITHUB_TOKEN", "x" * 20)
    assert vr.github_headers()["Authorization"].startswith("Bearer ")
    with pytest.raises(SourceError):
        vr.fetch_github("https://evil.example/repos/a/b/releases")


@pytest.mark.skipif(__import__("os").environ.get("MAKENNA_LIVE_SOURCES") != "1",
                    reason="live GitHub check is opt-in (MAKENNA_LIVE_SOURCES=1)")
@pytest.mark.parametrize("slug", list(vr.CATALOG))
def test_live_github_releases(slug):
    p = vr.CATALOG[slug]
    rels = vr.parse_releases(vr.fetch_github(vr.releases_url(p)), p)
    assert any(r.channel == "stable" for r in rels)
