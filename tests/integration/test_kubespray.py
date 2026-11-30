"""Phase 3 Kubespray compatibility. FIXTURE files only (fictional versions)."""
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
from makenna.compat import kubespray as ks
from makenna.config import Settings
from makenna.db.models import Base, CompatEntry
from makenna.lifecycle.official import Fetched, SourceError

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "kubespray"
AT = datetime(2099, 3, 1, tzinfo=timezone.utc)
H = {"admin": {"Authorization": "Bearer t-admin"}, "editor": {"Authorization": "Bearer t-ed"}}
SHA = {"v2.99.1": "a" * 40, "v2.99.0": "b" * 40, "v2.98.0": "c" * 40}
NEW = {"roles/kubespray_defaults/defaults/main/main.yml": "new_main.yml",
       "roles/kubespray_defaults/defaults/main/download.yml": "new_download.yml",
       "roles/kubespray_defaults/vars/main/main.yml": "new_vars_main.yml",
       "roles/kubespray_defaults/vars/main/checksums.yml": "new_checksums.yml"}
OLD = {"roles/kubespray-defaults/defaults/main/main.yml": "old_main.yml",
       "roles/kubespray-defaults/defaults/main/download.yml": "old_download.yml"}


def f(url, body):
    return Fetched(url, url, 200, "", body if isinstance(body, bytes) else body.encode(), AT)


def fake_api(url):
    if "/releases" in url:
        rels = [{"tag_name": t, "prerelease": False, "draft": False, "published_at": "2099-02-01T00:00:00Z",
                 "html_url": f"https://github.com/kubernetes-sigs/kubespray/releases/tag/{t}"} for t in SHA]
        rels.append({"tag_name": "v3.0.0-rc.1", "prerelease": True, "draft": False, "published_at": None,
                     "html_url": "https://github.com/kubernetes-sigs/kubespray/releases/tag/v3.0.0-rc.1"})
        return f(url, json.dumps(rels))
    tag = url.rsplit("/", 1)[1]
    return f(url, json.dumps({"sha": SHA[tag]}))


def fake_raw(url):
    sha, path = url.split("/kubespray/", 1)[1].split("/", 1)
    table = NEW if sha == SHA["v2.99.1"] else OLD if sha == SHA["v2.99.0"] else {}
    if path not in table:
        raise SourceError("HTTP 404")
    return f(url, (FIX / table[path]).read_bytes())


@pytest.fixture()
def c(monkeypatch):
    monkeypatch.delenv("MAKENNA_LIFECYCLE_SOURCES", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    app = create_app(engine, settings=Settings.from_env(), today=lambda: date(2099, 3, 1))
    app.state.token_verifier = {"t-admin": Principal("admin-1", "admin"), "t-ed": Principal("ed", "editor")}.get
    app.state.kubespray_fetch = {"api": fake_api, "raw": fake_raw}
    client = TestClient(app)
    client.engine = engine
    return client


def collect(c, key):
    r = c.post("/api/v1/admin/jobs", headers=H["admin"], json={"type": "kubespray_collect", "idempotency_key": key})
    assert r.status_code == 202, r.text
    return r.json()


def test_collect_resolves_with_line_evidence(c):
    r = collect(c, "ks-000001")
    assert r["status"] == "partial" and r["products"]["v2.98.0"]["ok"] is False  # no defaults files -> reported
    m = c.get("/api/v1/admin/compatibility", headers=H["admin"]).json()
    assert [x["tag"] for x in m["releases"]] == ["v2.99.1", "v2.99.0"]  # prerelease not used
    new = m["releases"][0]
    comp = {k: (v or {}).get("version") for k, v in new["components"].items()}
    assert comp == {"kubernetes": "9.36.4", "etcd": "9.6.14", "containerd": "9.3.5", "runc": "9.4.3", "coredns": "9.14.2",
                    "cilium": "9.20.2", "calico": "9.31.7", "flannel": "9.28.9", "cni-plugins": "9.9.1", "helm": "9.22.0",
                    "gateway-api": "9.6.2", "metrics-server": "9.9.0", "cert-manager": None}
    assert new["components"]["cert-manager"]["expression"].startswith("{{ lookup")  # Unknown keeps the expression
    assert new["components"]["etcd"]["source_url"] == (
        f"https://github.com/kubernetes-sigs/kubespray/blob/{'a' * 40}/roles/kubespray_defaults/vars/main/checksums.yml#L28")
    assert new["kubernetes_supported"]["min"] == "9.34.0" and new["kubernetes_supported"]["max"] == "9.36.4"
    assert "cert-manager: 값을 해석할 수 없어 미확인" in new["gaps"]
    old = m["releases"][1]
    assert old["components"]["kubernetes"]["version"] == "9.30.6" and old["components"]["coredns"]["version"] is None
    assert old["kubernetes_supported"] == {"min": "9.28.0", "max": "9.30.6", "source_url": old["kubernetes_supported"]["source_url"]}
    # rerun: same tag+sha -> nothing duplicated
    r2 = collect(c, "ks-000002")
    assert r2["added"] == 0
    with Session(c.engine) as s:
        assert len(s.scalars(select(CompatEntry)).all()) == 2 * (len(ks.COMPONENTS) + 1)


def test_approval_validation_and_public(c):
    collect(c, "ks-000003")
    assert c.get("/api/v1/public/compatibility").json()["releases"] == []
    rel = c.get("/api/v1/admin/compatibility", headers=H["admin"]).json()["releases"][0]
    assert rel["approval"] == "pending" and rel["validated"] is False
    assert c.post("/api/v1/admin/compatibility/approve", headers=H["editor"], json={"ids": [rel["id"]]}).status_code == 403
    c.post("/api/v1/admin/compatibility/approve", headers=H["admin"], json={"ids": [rel["id"]]})
    c.post("/api/v1/admin/compatibility/validate", headers=H["admin"], json={"ids": [rel["id"]], "note": "FIXTURE 랩 검증"})
    pub = c.get("/api/v1/public/compatibility").json()
    assert [x["tag"] for x in pub["releases"]] == ["v2.99.1"] and pub["releases"][0]["validated"]
    assert pub["releases"][0]["validation_note"] == "FIXTURE 랩 검증" and "id" not in pub["releases"][0]
    assert "모든 OS" in pub["notice"]
    c.post("/api/v1/admin/compatibility/unpublish", headers=H["admin"], json={"ids": [rel["id"]]})
    assert c.get("/api/v1/public/compatibility").json()["releases"] == []
    d = c.get("/api/v1/admin/dashboard", headers=H["admin"]).json()
    assert d["pending"]["compatibility"] == 1


def test_resolver_unknown_forms():
    files = ks.Files({"x.yml": ["a_version: \"{{ foo | bar }}\"", "b_version: latest", "c_version: \"{{ a_version }}\""]})
    assert ks.resolve(files, "a_version").version is None
    assert ks.resolve(files, "b_version").version is None and ks.resolve(files, "b_version").expression == "latest"
    assert ks.resolve(files, "c_version").version is None
    assert ks.resolve(files, "missing").expression == "(not defined)"


@pytest.mark.skipif(__import__("os").environ.get("MAKENNA_LIVE_SOURCES") != "1",
                    reason="live Kubespray check is opt-in (MAKENNA_LIVE_SOURCES=1)")
def test_live_kubespray_latest():
    from makenna.versions import releases as vr
    rels = vr.parse_releases(vr.fetch_github(vr.releases_url(vr.CATALOG["kubespray"])), vr.CATALOG["kubespray"])
    tag = "v" + max((r for r in rels if r.channel == "stable"), key=lambda r: r.sort_key()).version
    files, _ = ks.load_files(ks.fetch_sha(tag, vr.fetch_github), ks.fetch_raw)
    assert ks.resolve(files, "kube_version").version and ks.resolve(files, "containerd_version").version
