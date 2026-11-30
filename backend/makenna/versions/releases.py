"""Version tracking from official GitHub releases (Phase 2, docs/16-versions.md).

Each tracked project publishes its releases on its official GitHub repository; the GitHub REST API
(`api.github.com/repos/<repo>/releases`) is read once per project per run (no retry loop, 60 req/h
unauthenticated; an optional GITHUB_TOKEN from the environment raises the limit and is never logged).

Rules (AGENTS.md):
- Only tags that are plain semantic versions are recorded (v1.2.3 / v1.2.3-rc.1). Anything else is
  skipped, never guessed. Drafts are ignored. GitHub's prerelease flag or a semver suffix = prerelease.
- Every row keeps the release page URL (evidence), the snapshot hash and the check time.
- Rows are never deleted. Public views show approved rows only (auto publish OFF).
"""
from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import JobRun, Product, ProductVersion, Source, SourceSnapshot, utcnow
from ..lifecycle.official import Fetched, SourceError, SourceFormatError, fetch_official

API_HOST = "api.github.com"
ALLOWED = frozenset({API_HOST})
PARSER_VERSION = "github-releases-1"
PER_PAGE = 100


@dataclass(frozen=True)
class Project:
    slug: str
    name: str
    category: str
    repo: str  # owner/name on github.com (official repository)
    per_page: int = 100  # smaller for projects whose release notes are very large (5 MB response cap)


CATALOG: dict[str, Project] = {p.slug: p for p in [
    Project("kubernetes", "Kubernetes", "platform", "kubernetes/kubernetes"),
    Project("kubespray", "Kubespray", "platform", "kubernetes-sigs/kubespray"),
    Project("cilium", "Cilium", "cni", "cilium/cilium"),
    Project("calico", "Calico", "cni", "projectcalico/calico"),
    Project("containerd", "containerd", "runtime", "containerd/containerd"),
    Project("runc", "runc", "runtime", "opencontainers/runc"),
    Project("coredns", "CoreDNS", "component", "coredns/coredns"),
    Project("etcd", "etcd", "component", "etcd-io/etcd"),
    Project("gateway-api", "Gateway API", "component", "kubernetes-sigs/gateway-api"),
    Project("envoy", "Envoy", "component", "envoyproxy/envoy"),
    Project("helm", "Helm", "tool", "helm/helm", per_page=40),  # ~6.8 MB for 100 releases (checksums in notes)
]}
DEFAULT_PRODUCTS = tuple(CATALOG)
MINORS_SHOWN = 4  # latest patch of the newest N minor lines

SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z][0-9A-Za-z.-]*))?$")


def releases_url(p: Project) -> str:
    return f"https://{API_HOST}/repos/{p.repo}/releases?per_page={p.per_page}"


def github_headers() -> dict:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def fetch_github(url: str) -> Fetched:
    return fetch_official(url, allowed=ALLOWED, headers=github_headers())


@dataclass(frozen=True)
class Release:
    version: str  # normalized, no leading v
    major: int
    minor: int
    patch: int
    pre: str | None
    channel: str  # stable / prerelease
    published_at: datetime | None
    url: str  # html_url on github.com

    @property
    def minor_line(self) -> str:
        return f"{self.major}.{self.minor}"

    def sort_key(self) -> tuple:
        # prereleases sort below the final release of the same x.y.z
        return (self.major, self.minor, self.patch, 0 if self.pre else 1, self.pre or "")


def parse_releases(f: Fetched, project: Project) -> list[Release]:
    try:
        data = json.loads(f.body)
    except ValueError as e:
        raise SourceFormatError("github: response is not JSON") from e
    if not isinstance(data, list):
        raise SourceFormatError("github: expected a list of releases")
    out = []
    for r in data:
        if not isinstance(r, dict) or r.get("draft"):
            continue
        tag = str(r.get("tag_name", ""))
        m = SEMVER.match(tag)
        if not m:
            continue  # e.g. "api/v1.0.0", "chart-1.2": not the product version itself
        url = str(r.get("html_url", ""))
        if not url.startswith(f"https://github.com/{project.repo}/releases/"):
            continue  # evidence must be the project's own release page
        pre = m.group(4)
        pub = None
        if r.get("published_at"):
            try:
                pub = datetime.fromisoformat(str(r["published_at"]).replace("Z", "+00:00"))
            except ValueError:
                pub = None
        out.append(Release(f"{m.group(1)}.{m.group(2)}.{m.group(3)}" + (f"-{pre}" if pre else ""),
                           int(m.group(1)), int(m.group(2)), int(m.group(3)), pre,
                           "prerelease" if (pre or r.get("prerelease")) else "stable", pub, url))
    if data and not out:
        raise SourceFormatError(f"github: no semver release tags for {project.repo}")
    return out


# ---------------------------------------------------------------- storage
def ensure_products(session: Session, slugs: Iterable[str]) -> dict[str, Product]:
    out = {}
    for slug in slugs:
        p = CATALOG[slug]
        prod = session.scalar(select(Product).where(Product.slug == slug))
        if prod is None:
            prod = Product(slug=slug, name=p.name, category=p.category, enabled=True)
            session.add(prod)
            session.flush()
        out[slug] = prod
    return out


def _snapshot(session: Session, prod: Product, f: Fetched) -> uuid.UUID:
    src = session.scalar(select(Source).where(Source.url == f.url, Source.kind == "release"))
    if src is None:
        src = Source(product_id=prod.id, kind="release", url=f.url, adapter="github:releases", enabled=True,
                     trust="official")
        session.add(src)
        session.flush()
    src.last_success = f.retrieved_at
    snap = SourceSnapshot(source_id=src.id, final_url=f.final_url, retrieved_at=f.retrieved_at, hash=f.sha256,
                          object_key=None, parser_version=PARSER_VERSION, http_status=f.status)
    session.add(snap)
    session.flush()
    return snap.id


def record_releases(session: Session, prod: Product, releases: list[Release], snap_id: uuid.UUID,
                    checked_at: datetime) -> dict:
    stat = {"added": 0, "unchanged": 0}
    existing = {(v.normalized_version, v.channel): v for v in
                session.scalars(select(ProductVersion).where(ProductVersion.product_id == prod.id))}
    added_now: set[tuple] = set()
    for r in releases:
        if (r.version, r.channel) in added_now:
            continue  # duplicate tag in one page
        cur = existing.get((r.version, r.channel))
        if cur is not None:
            cur.verified_at = checked_at  # re-confirmed; facts of a published release do not change
            stat["unchanged"] += 1
            continue
        session.add(ProductVersion(product_id=prod.id, raw_version=r.version, normalized_version=r.version,
                                   branch=r.minor_line, channel=r.channel, release_at=r.published_at,
                                   evidence_id=snap_id, source_url=r.url, verified_at=checked_at))
        added_now.add((r.version, r.channel))
        stat["added"] += 1
    session.flush()
    return stat


def collect(session: Session, *, products: Iterable[str] = (), fetch: Callable[[str], Fetched] = fetch_github,
            trigger: str = "manual", triggered_by: str, idempotency_key: str) -> JobRun:
    """Fetch releases for the selected projects (all when empty). Same key = same run (no double run)."""
    existing = session.scalar(select(JobRun).where(JobRun.idempotency_key == idempotency_key))
    if existing is not None:
        return existing
    selected = [p for p in (list(products) or list(DEFAULT_PRODUCTS))]
    unknown = [p for p in selected if p not in CATALOG]
    if unknown:
        raise ValueError(f"unknown project(s): {', '.join(unknown)}")
    run = JobRun(job_type="versions", trigger=trigger, triggered_by=triggered_by[:64],
                 idempotency_key=idempotency_key, status="running", summary={})
    session.add(run)
    session.flush()
    prods = ensure_products(session, selected)
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=min(6, len(selected))) as pool:
        futures = {slug: pool.submit(fetch, releases_url(CATALOG[slug])) for slug in selected}
    per = {}
    for slug in selected:
        try:
            f = futures[slug].result()
            rels = parse_releases(f, CATALOG[slug])
            snap = _snapshot(session, prods[slug], f)
            per[slug] = {"ok": True, **record_releases(session, prods[slug], rels, snap, f.retrieved_at)}
        except (SourceError, ValueError) as exc:
            per[slug] = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}", "added": 0, "unchanged": 0}
    fails = sum(1 for v in per.values() if not v["ok"])
    run.summary = {"products": per, "added": sum(v["added"] for v in per.values()),
                   "unchanged": sum(v["unchanged"] for v in per.values())}
    run.status = "failed" if fails == len(per) else "partial" if fails else "succeeded"
    run.finished_at = utcnow()
    session.flush()
    return run


# ---------------------------------------------------------------- views
def _row(v: ProductVersion, kind: str) -> dict:
    return {"id": str(v.id), "version": v.normalized_version, "minor": v.branch, "channel": v.channel, "kind": kind,
            "released_at": v.release_at.isoformat() if v.release_at else None, "source_url": v.source_url,
            "verified_at": v.verified_at.isoformat() if v.verified_at else None,
            "approval": "unpublished" if v.unpublished_at else "approved" if v.approved_at else "pending"}


def _key(v: ProductVersion) -> tuple:
    m = SEMVER.match(v.normalized_version)
    if not m:
        return (0, 0, 0, 0, "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if m.group(4) else 1, m.group(4) or "")


def summarize(versions: list[ProductVersion]) -> list[tuple[str, ProductVersion]]:
    """Rows shown per product: newest stable, latest patch of the newest minors, newer prerelease."""
    stable = sorted((v for v in versions if v.channel == "stable"), key=_key, reverse=True)
    pre = sorted((v for v in versions if v.channel == "prerelease"), key=_key, reverse=True)
    out: list[tuple[str, ProductVersion]] = []
    seen_minor = set()
    for v in stable:
        if v.branch in seen_minor:
            continue
        seen_minor.add(v.branch)
        out.append(("latest" if not out else "minor", v))
        if len(seen_minor) >= MINORS_SHOWN:
            break
    if pre and (not stable or _key(pre[0]) > _key(stable[0])):
        out.append(("prerelease", pre[0]))
    return out


def _supported_minors(session: Session, today: date) -> dict[str, dict[str, str | None]]:
    """minor line -> latest published EOS end date (from approved lifecycle records), per product slug."""
    from ..lifecycle.history import published_records

    out: dict[str, dict[str, str | None]] = {}
    prods = {p.id: p.slug for p in session.scalars(select(Product))}
    for rec in published_records(session).values():
        slug = prods.get(rec.product_id)
        if slug and rec.end_date and rec.phase in ("eol", "general"):
            cur = out.setdefault(slug, {}).get(rec.branch)
            iso = rec.end_date.isoformat()
            if cur is None or iso > cur:
                out[slug][rec.branch] = iso
    return out


def admin_view(session: Session, today: date) -> list[dict]:
    """Per project: the summary rows (what the public page would show) with approval state."""
    prods = {p.slug: p for p in session.scalars(select(Product).where(Product.slug.in_(list(CATALOG))))}
    out = []
    for slug, proj in CATALOG.items():
        prod = prods.get(slug)
        vs = list(session.scalars(select(ProductVersion).where(ProductVersion.product_id == prod.id))) if prod else []
        out.append({"product": proj.name, "product_slug": slug, "repo": proj.repo, "total": len(vs),
                    "rows": [_row(v, k) for k, v in summarize(vs)]})
    return out


def public_view(session: Session, today: date) -> list[dict]:
    """Approved, not unpublished rows only; summary computed over published rows (pending patch
    releases do not appear until approved)."""
    eos = _supported_minors(session, today)
    out = []
    for slug, proj in CATALOG.items():
        prod = session.scalar(select(Product).where(Product.slug == slug))
        if prod is None:
            continue
        vs = list(session.scalars(select(ProductVersion).where(
            ProductVersion.product_id == prod.id, ProductVersion.approved_at.is_not(None),
            ProductVersion.unpublished_at.is_(None))))
        rows = []
        for k, v in summarize(vs):
            r = _row(v, k)
            r.pop("approval")
            r.pop("id")
            end = eos.get(slug, {}).get(v.branch)
            r["eos_end_date"] = end
            r["support"] = None if end is None else ("supported" if end > today.isoformat() else "ended")
            rows.append(r)
        if rows:
            out.append({"product": proj.name, "product_slug": slug, "repo": proj.repo, "rows": rows})
    return out


def set_approval(session: Session, ids: Iterable[uuid.UUID], *, actor: str, approve: bool) -> dict:
    out = {"changed": 0, "unchanged": 0, "refused": 0}
    now = utcnow()
    for rid in dict.fromkeys(ids):
        v = session.get(ProductVersion, rid)
        if v is None:
            out["refused"] += 1
        elif approve and v.approved_at is not None and v.unpublished_at is None:
            out["unchanged"] += 1
        elif approve:
            v.approved_at, v.approved_by, v.unpublished_at = now, actor, None
            out["changed"] += 1
        elif v.approved_at is None or v.unpublished_at is not None:
            out["unchanged"] += 1
        else:
            v.unpublished_at = now
            out["changed"] += 1
    session.flush()
    return out


def run_view(run: JobRun) -> dict:
    s = run.summary or {}
    trig = run.trigger
    return {"id": str(run.id), "job": run.job_type, "status": run.status, "trigger": trig,
            "triggered_by": run.triggered_by, "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "added": s.get("added", 0), "revised": s.get("revised", 0), "unchanged": s.get("unchanged", 0),
            "products": {k: {"ok": v.get("ok", False), "error": v.get("error"), "added": v.get("added", 0),
                             "revised": v.get("revised", 0)} for k, v in (s.get("products") or {}).items()},
            "gaps": []}
