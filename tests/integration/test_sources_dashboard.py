"""출처 관리 + 대시보드. FIXTURE data only; network replaced by fakes."""
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from makenna.api.app import create_app
from makenna.api.auth import Principal
from makenna.config import Settings
from makenna.db.models import Base, Product
from makenna.lifecycle import official as o
from makenna.lifecycle.history import Observation, approve, record_observation
from makenna.lifecycle.official import Fetched, SourceError

FIXO = Path(__file__).resolve().parents[1] / "fixtures" / "official"
FIXG = Path(__file__).resolve().parents[1] / "fixtures" / "github" / "releases.json"
TODAY = date(2099, 3, 5)
ADMIN = {"Authorization": "Bearer t-admin"}
AT = datetime(2099, 3, 5, tzinfo=timezone.utc)


def eos_fetch(url):
    name = {o.K8S_URL: "kubernetes.html", o.UBUNTU_URL: "ubuntu.html", o.ROCKY_URL: "rocky.html"}[url]
    return Fetched(url, url, 200, "text/html", (FIXO / name).read_bytes(), AT)


def gh_fetch(url):
    if "runc" in url:
        raise SourceError("HTTP 503")
    repo = url.split("/repos/")[1].split("/releases")[0]
    return Fetched(url, url, 200, "application/json", FIXG.read_text().replace("example-org/fixture", repo).encode(), AT)


@pytest.fixture()
def c(monkeypatch):
    monkeypatch.setenv("MAKENNA_LIFECYCLE_SOURCES", "kubernetes,rocky")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: TODAY)
    app.state.token_verifier = {"t-admin": Principal("admin-1", "admin"), "t-ed": Principal("ed", "editor")}.get
    app.state.lifecycle_fetch, app.state.versions_fetch = eos_fetch, gh_fetch
    client = TestClient(app)
    client.engine = engine
    return client


def test_sources_list_and_safe_test(c):
    items = {i["key"]: i for i in c.get("/api/v1/admin/sources", headers=ADMIN).json()["items"]}
    assert items["eos:kubernetes"]["enabled"] and not items["eos:ubuntu"]["enabled"]
    assert items["manual:rhel"]["testable"] is False and items["manual:rhel"]["page"].startswith("https://access.redhat.com/")
    assert items["versions:helm"]["page"] == "https://github.com/helm/helm/releases"
    r = c.post("/api/v1/admin/sources/test", headers=ADMIN, json={"key": "eos:kubernetes"}).json()
    assert r["ok"] and r["parsed"] > 0
    assert c.post("/api/v1/admin/sources/test", headers=ADMIN, json={"key": "versions:runc"}).json()["ok"] is False
    # only catalog keys: no arbitrary URL can be tested
    assert c.post("/api/v1/admin/sources/test", headers=ADMIN, json={"key": "eos:https://169.254.169.254/"}).status_code == 404
    assert c.post("/api/v1/admin/sources/test", headers={"Authorization": "Bearer t-ed"}, json={"key": "eos:kubernetes"}).status_code == 403
    # after a collection, last success / snapshot / last error are shown
    c.post("/api/v1/admin/jobs", headers=ADMIN, json={"type": "versions_collect", "idempotency_key": "v-000001",
                                                      "products": ["helm", "runc"]})
    items = {i["key"]: i for i in c.get("/api/v1/admin/sources", headers=ADMIN).json()["items"]}
    assert items["versions:helm"]["last_success"] and items["versions:helm"]["last_snapshot"]["sha256"]
    assert "503" in items["versions:runc"]["last_error"] and items["versions:runc"]["last_success"] is None


def test_dashboard_counts_and_eos_buckets(c):
    with Session(c.engine) as s:
        s.add(Product(slug="fixture-os", name="FIXTURE OS", category="os", enabled=True))
        s.flush()
        for b, end in (("a", date(2099, 3, 20)), ("b", date(2099, 5, 30)), ("c", date(2099, 8, 1)), ("d", date(2100, 1, 1))):
            record_observation(s, Observation("fixture-os", b, "general", end, "official", "planned",
                                              evidence_url="https://vendor.example.test/lc"), today=TODAY)
        from sqlalchemy import select
        from makenna.db.models import LifecycleRecord
        recs = s.scalars(select(LifecycleRecord)).all()
        approve(s, [r.id for r in recs if r.branch != "c"], actor="fixture")
        s.commit()
    c.post("/api/v1/admin/jobs", headers=ADMIN, json={"type": "versions_collect", "idempotency_key": "v-000002",
                                                      "products": ["etcd"]})
    d = c.get("/api/v1/admin/dashboard", headers=ADMIN).json()
    assert [(e["branch"], e["bucket"]) for e in d["upcoming_eos"]] == [("a", 30), ("b", 90)]  # c pending, d > 180d
    assert d["metrics"]["eos_within_90d"] == 2 and d["pending"]["lifecycle"] == 1
    assert d["pending"]["versions"] == 5 and d["metrics"]["pending_approval"] == 6
    assert d["recent_runs"][0]["job"] == "versions"
