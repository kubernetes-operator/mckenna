"""Backfill through the API with official adapters; network replaced by FIXTURE pages."""
import os
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from makenna.api.app import create_app
from makenna.api.auth import Principal
from makenna.branding import FileObjectStore
from makenna.config import Settings
from makenna.db.models import Base, LifecycleRecord, Product, Source, SourceSnapshot
from makenna.lifecycle import official as o

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "official"
TODAY = date(2050, 1, 1)
ADMIN = {"Authorization": "Bearer t-admin"}
PAGES = {o.K8S_URL: "kubernetes.html", o.UBUNTU_URL: "ubuntu.html", o.ROCKY_URL: "rocky.html"}


def fake_fetch(calls):
    from datetime import datetime, timezone

    def f(url):
        calls.append(url)
        o.check_url(url)
        body = (FIX / PAGES[url]).read_bytes()
        return o.Fetched(url, url, 200, "text/html", body, datetime(2050, 1, 1, tzinfo=timezone.utc))
    return f


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("MAKENNA_LIFECYCLE_SOURCES", "all")
    monkeypatch.setenv("MAKENNA_OBJECT_DIR", str(tmp_path / "obj"))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: TODAY)
    app.state.token_verifier = {"t-admin": Principal("admin-1", "admin")}.get
    calls = []
    app.state.lifecycle_fetch = fake_fetch(calls)
    return TestClient(app), engine, calls, app


def job(c, key, products=()):
    r = c.post("/api/v1/admin/jobs", headers=ADMIN,
               json={"type": "lifecycle_backfill", "idempotency_key": key, "products": list(products)})
    assert r.status_code == 202, r.text
    return r.json()


def test_backfill_all_official_sources(api):
    c, engine, calls, app = api
    r = job(c, "official-0001")
    assert r["status"] == "succeeded", r
    assert set(r["coverage"]) == set(o.AUTO_SOURCES)
    assert {g["reason"] for g in r["gaps"]} == {g for gs in o.KNOWN_GAPS.values() for g in gs}
    assert len(calls) == 3
    with Session(engine) as s:
        assert {p.slug for p in s.scalars(select(Product))} == set(o.AUTO_SOURCES)
        recs = s.scalars(select(LifecycleRecord)).all()
        assert recs and all(x.provenance == "official" and x.evidence_url.startswith("https://") for x in recs)
        snaps = {x.id: x for x in s.scalars(select(SourceSnapshot))}
        assert all(x.evidence_id in snaps for x in recs)  # every fact links to the stored page
        # raw page copies only for openly licensed sources (terms review); others keep hash/URL/time only
        assert isinstance(app.state.store, FileObjectStore)
        for x in recs:
            snap, slug = snaps[x.evidence_id], s.get(Product, x.product_id).slug
            assert snap.hash and snap.retrieved_at
            if o.CATALOG[slug].open_license:
                assert app.state.store.get(snap.object_key)
            else:
                assert snap.object_key is None
        assert s.scalar(select(Source).where(Source.url == o.K8S_URL)).trust == "official"
    # nothing is public until an admin approves (auto publish OFF)
    assert c.get("/api/v1/public/lifecycle", params={"product": "ubuntu"}).json()["items"] == []
    pending = c.get("/api/v1/admin/lifecycle", headers=ADMIN, params={"product": "ubuntu"}).json()["items"]
    assert pending and {x["approval"] for x in pending} == {"pending"}
    a = c.post("/api/v1/admin/lifecycle/approve", headers=ADMIN, json={"ids": [x["id"] for x in pending]}).json()
    assert a["approved"] == len(pending)
    # public search shows them with month precision for Ubuntu
    rows = c.get("/api/v1/public/lifecycle", params={"product": "ubuntu"}).json()["items"]
    assert len(rows) == len(pending) and {x["precision"] for x in rows} == {"month"}
    # re-run: same facts -> unchanged, nothing duplicated
    r2 = job(c, "official-0002")
    assert r2["added"] == 0 and r2["revised"] == 0 and r2["unchanged"] == r["added"]


def test_source_failure_and_format_change_are_reported(api):
    c, engine, calls, app = api
    good = app.state.lifecycle_fetch

    def flaky(url):
        if url == o.UBUNTU_URL:
            raise o.SourceError("HTTP 503")
        f = good(url)
        if url == o.ROCKY_URL:  # page redesigned -> parser refuses instead of guessing
            return o.Fetched(f.url, f.final_url, 200, "", b"<html>redesigned</html>", f.retrieved_at)
        return f
    app.state.lifecycle_fetch = flaky
    r = job(c, "official-0003", ["ubuntu", "rocky", "kubernetes"])
    assert r["status"] == "partial"
    assert r["coverage"]["ubuntu"]["official:ubuntu"]["error"].startswith("SourceError")
    assert r["coverage"]["rocky"]["official:rocky"]["error"].startswith("SourceFormatError")
    assert r["coverage"]["kubernetes"]["official:kubernetes"]["added"] > 0
    with Session(engine) as s:
        slugs = {s.get(Product, x.product_id).slug for x in s.scalars(select(LifecycleRecord))}
    assert slugs == {"kubernetes"}  # nothing recorded for the failed sources


def test_listed_sources_only(tmp_path, monkeypatch):
    monkeypatch.setenv("MAKENNA_LIFECYCLE_SOURCES", "kubernetes,rocky")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: TODAY)
    app.state.token_verifier = {"t-admin": Principal("admin-1", "admin")}.get
    calls = []
    app.state.lifecycle_fetch = fake_fetch(calls)
    r = job(TestClient(app), "official-0005")
    assert set(r["coverage"]) == {"kubernetes", "rocky"}
    assert {h.split("/")[2] for h in calls} == {"kubernetes.io", "docs.rockylinux.org"}


def test_sources_off_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("MAKENNA_LIFECYCLE_SOURCES", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: TODAY)
    app.state.token_verifier = {"t-admin": Principal("admin-1", "admin")}.get
    app.state.lifecycle_fetch = lambda url: pytest.fail("must not fetch when sources are off")
    r = job(TestClient(app), "official-0004")
    assert r["status"] == "partial"


def test_manual_only_source_fails_fast(monkeypatch):
    monkeypatch.setenv("MAKENNA_LIFECYCLE_SOURCES", "ubuntu,windows-server")
    with pytest.raises(ValueError, match="windows-server"):
        create_app(create_engine("sqlite://"), settings=Settings.from_env())


def test_unknown_source_name_fails_fast(monkeypatch):
    monkeypatch.setenv("MAKENNA_LIFECYCLE_SOURCES", "ubuntu,debain")
    with pytest.raises(ValueError, match="debain"):
        create_app(create_engine("sqlite://"), settings=Settings.from_env())


@pytest.mark.skipif(os.environ.get("MAKENNA_LIVE_SOURCES") != "1",
                    reason="live official-site check is opt-in (MAKENNA_LIVE_SOURCES=1)")
@pytest.mark.parametrize("product", list(o.SOURCES))
def test_live_official_sources(product):
    urls, parser = o.SOURCES[product]
    for url in urls:
        obs = parser(o.fetch_official(url))
        assert obs
        for x in obs:
            x.validate()


def test_jobs_list_manual_and_scheduled(api, monkeypatch):
    c, engine, calls, app = api
    from makenna.lifecycle.history import run_backfill
    job(c, "manual-run-0001", ["kubernetes"])  # "지금 수집" button
    with Session(engine) as s:  # what the CronJob does (python -m makenna.lifecycle.official --triggered-by scheduler)
        adapters = o.build_adapters(s, ["rocky"], None, app.state.lifecycle_fetch)
        run_backfill(s, adapters=adapters, products=["rocky"], today=TODAY, mode="incremental",
                     triggered_by=o.SCHEDULER, idempotency_key="scheduler-0001")
        s.commit()
    r = c.get("/api/v1/admin/jobs", headers=ADMIN).json()
    assert r["sources"] == list(o.AUTO_SOURCES)
    assert [x["trigger"] for x in r["runs"]] == ["scheduled", "manual"]  # newest first
    manual = r["runs"][1]
    assert manual["triggered_by"] == "admin-1" and manual["status"] == "succeeded"
    assert manual["products"]["kubernetes"]["ok"] and manual["products"]["kubernetes"]["added"] > 0
    assert r["last_scheduled"]["products"].keys() == {"rocky"}
    assert r["security_watch"]["enabled"] is False


def test_jobs_list_admin_only_and_schedule_label(tmp_path, monkeypatch):
    monkeypatch.setenv("MAKENNA_COLLECT_SCHEDULE", "매일 06:00 (KST)")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: TODAY)
    app.state.token_verifier = {"t-admin": Principal("admin-1", "admin"), "t-ed": Principal("ed", "editor")}.get
    c = TestClient(app)
    assert c.get("/api/v1/admin/jobs", headers={"Authorization": "Bearer t-ed"}).status_code == 403
    r = c.get("/api/v1/admin/jobs", headers=ADMIN).json()
    assert r["schedule"] == "매일 06:00 (KST)" and r["runs"] == [] and r["last_scheduled"] is None


def test_empty_selection_targets_eos_sources_only(api):
    """Products added by version tracking (no EOS source) must not turn a good EOS run into 'partial'."""
    c, engine, calls, app = api
    with Session(engine) as s:
        s.add(Product(slug="cilium", name="Cilium", category="cni", enabled=True))
        s.commit()
    r = job(c, "official-0099")
    assert r["status"] == "succeeded", r["gaps"]
    assert "cilium" not in r["coverage"] and not any(g.get("product") == "cilium" for g in r["gaps"])
