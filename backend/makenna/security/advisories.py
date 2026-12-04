"""Security advisories (roadmap phase 4, docs/17-security.md).

Official sources (read-only, one request each, no retry loop):
- Kubernetes official CVE feed (JSON Feed, CC BY 4.0): kubernetes.io/docs/reference/issues-security/official-cve-feed/index.json
- Each tracked project's GitHub repository security advisories (api.github.com/repos/<repo>/security-advisories)
- CISA Known Exploited Vulnerabilities catalog (US Government work): marks actively exploited CVEs (KEV)

Rules (docs/04):
- Priority: P0 = KEV (actually exploited); P1 = critical; P2 = high; P3 = medium/low; pending = unknown.
  CVSS is shown but never the only input (KEV and vendor severity first).
- New advisories and revisions of existing ones are detected by a content hash; every change is
  appended to advisory_revisions (never overwritten silently). Withdrawals are tracked.
- Nothing is published automatically: the public page shows the snapshot taken at approval time.
  A later vendor revision is flagged "변경됨" for the admin to re-approve.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date, datetime, timezone
from typing import Callable, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Advisory, AdvisoryRevision, AppSetting, JobRun, Product, Source, SourceSnapshot, utcnow
from ..lifecycle import official as lo
from ..versions import releases as vr

K8S_FEED = "https://kubernetes.io/docs/reference/issues-security/official-cve-feed/index.json"
KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
KEV_HOSTS = frozenset({"www.cisa.gov"})
PARSER_VERSION = "security-1"
GHSA_PROJECTS = tuple(s for s in vr.CATALOG if s != "kubernetes")  # kubernetes: official CVE feed
SEVERITIES = ("critical", "high", "medium", "low")
PRIORITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "pending": 4}
HASHED = ("title", "severity", "cvss_vector", "cvss_score", "status", "affected", "withdrawn_at", "kev", "cves")
WATCH_KEY = "security_watch"


def ghsa_url(slug: str) -> str:
    return f"https://{vr.API_HOST}/repos/{vr.CATALOG[slug].repo}/security-advisories?per_page=100&state=published"


def fetch_kev(url: str) -> lo.Fetched:
    return lo.fetch_official(url, allowed=KEV_HOSTS)


def _dt(v) -> datetime | None:
    """Aware UTC datetime (naive values, e.g. from SQLite, are UTC)."""
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def priority(severity: str | None, kev: bool) -> str:
    if kev:
        return "P0"
    return {"critical": "P1", "high": "P2", "medium": "P3", "low": "P3"}.get(severity or "", "pending")


# ---------------------------------------------------------------- parsers (pure)
VECTOR_RE = re.compile(r"CVSS:\d\.\d/[A-Z]{1,3}:[A-Z](?:/[A-Z]{1,3}:[A-Z])*")
SEV_RE = re.compile(r"\b(critical|high|medium|low)\b", re.IGNORECASE)
SCORE_RE = re.compile(r"(?<![\d./])(\d{1,2}\.\d)(?![\d./])")


def parse_cvss_text(text: str) -> tuple[str | None, float | None, str | None]:
    """Vendor-stated severity / score / vector from the 'CVSS Rating' part of the advisory text.

    The feed's wording varies; only values written there are taken (no score->severity mapping)."""
    i = text.lower().find("cvss rating")
    if i < 0:
        return None, None, None
    seg = text[i:i + 400]
    vec = VECTOR_RE.search(seg)
    rest = VECTOR_RE.sub(" ", re.sub(r"\(https?://[^)]*\)", " ", seg))  # drop vector + calculator links
    sev = SEV_RE.search(rest)
    score = SCORE_RE.search(rest)
    val = float(score.group(1)) if score and 0 <= float(score.group(1)) <= 10 else None
    return (sev.group(1).lower() if sev else None), val, (vec.group(0) if vec else None)


def parse_k8s_feed(f: lo.Fetched) -> list[dict]:
    try:
        data = json.loads(f.body)
        items = data["items"]
    except (ValueError, KeyError, TypeError) as e:
        raise lo.SourceFormatError("kubernetes cve feed: unexpected JSON") from e
    out = []
    for it in items:
        cve = str(it.get("id", ""))
        url = str(it.get("url", ""))
        if not re.fullmatch(r"CVE-\d{4}-\d{4,}", cve) or not url.startswith("https://github.com/kubernetes/"):
            continue
        sev, score, vector = parse_cvss_text(str(it.get("content_text", "")))
        out.append({"issuer": "kubernetes", "advisory_id": cve, "product": "kubernetes", "cves": [cve],
                    "title": str(it.get("summary", ""))[:500] or cve,
                    "severity": sev, "cvss_score": score, "cvss_vector": vector,
                    "status": str(it.get("status") or "") or None, "affected": [],
                    "published_at": _dt(it.get("date_published")), "vendor_updated_at": None, "withdrawn_at": None,
                    "source_url": url})
    if items and not out:
        raise lo.SourceFormatError("kubernetes cve feed: no CVE items")
    return out


def parse_ghsa(f: lo.Fetched, slug: str) -> list[dict]:
    repo = vr.CATALOG[slug].repo
    try:
        data = json.loads(f.body)
    except ValueError as e:
        raise lo.SourceFormatError("github advisories: not JSON") from e
    if not isinstance(data, list):
        raise lo.SourceFormatError("github advisories: expected a list")
    out = []
    for a in data:
        if not isinstance(a, dict) or a.get("state") not in ("published", None):
            continue
        gid, url = str(a.get("ghsa_id", "")), str(a.get("html_url", ""))
        if not gid.startswith("GHSA-") or not url.startswith(f"https://github.com/{repo}/security/advisories/"):
            continue
        sev = str(a.get("severity") or "").lower() or None
        cvss = a.get("cvss") or {}
        aff = [{"package": (v.get("package") or {}).get("name") or slug, "range": v.get("vulnerable_version_range"),
                "patched": v.get("patched_versions")} for v in (a.get("vulnerabilities") or []) if isinstance(v, dict)]
        out.append({"issuer": f"github:{repo}", "advisory_id": gid, "product": slug,
                    "cves": [a["cve_id"]] if a.get("cve_id") else [], "title": str(a.get("summary", ""))[:500] or gid,
                    "severity": sev if sev in SEVERITIES else None,
                    "cvss_score": cvss.get("score"), "cvss_vector": cvss.get("vector_string"), "status": None,
                    "affected": aff, "published_at": _dt(a.get("published_at")),
                    "vendor_updated_at": _dt(a.get("updated_at")), "withdrawn_at": _dt(a.get("withdrawn_at")),
                    "source_url": url})
    return out


def parse_kev(f: lo.Fetched) -> dict[str, date | None]:
    try:
        vulns = json.loads(f.body)["vulnerabilities"]
    except (ValueError, KeyError, TypeError) as e:
        raise lo.SourceFormatError("cisa kev: unexpected JSON") from e
    out = {}
    for v in vulns:
        cve = str(v.get("cveID", ""))
        if cve.startswith("CVE-"):
            try:
                out[cve] = date.fromisoformat(str(v.get("dateAdded", "")))
            except ValueError:
                out[cve] = None
    if not out:
        raise lo.SourceFormatError("cisa kev: empty catalog")
    return out


# ---------------------------------------------------------------- storage
def _hash(d: dict) -> str:
    payload = {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in d.items() if k in HASHED}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _snapshot(session: Session, url: str, f: lo.Fetched, product_id) -> uuid.UUID:
    src = session.scalar(select(Source).where(Source.url == url, Source.kind == "security"))
    if src is None:
        src = Source(product_id=product_id, kind="security", url=url, adapter="security", enabled=True, trust="official")
        session.add(src)
        session.flush()
    src.last_success = f.retrieved_at
    snap = SourceSnapshot(source_id=src.id, final_url=f.final_url, retrieved_at=f.retrieved_at, hash=f.sha256,
                          object_key=None, parser_version=PARSER_VERSION, http_status=f.status)
    session.add(snap)
    session.flush()
    return snap.id


def upsert(session: Session, items: list[dict], kev: dict[str, date | None], snap_id: uuid.UUID,
           products: dict[str, Product], now: datetime) -> dict:
    stat = {"added": 0, "revised": 0, "unchanged": 0}
    for it in items:
        hit = [c for c in it["cves"] if c in kev]
        it = {**it, "kev": bool(hit)}
        h = _hash(it)
        cur = session.scalar(select(Advisory).where(Advisory.issuer == it["issuer"],
                                                    Advisory.advisory_id == it["advisory_id"]))
        fields = {k: it[k] for k in ("cves", "title", "severity", "cvss_vector", "cvss_score", "status", "affected",
                                     "published_at", "vendor_updated_at", "withdrawn_at", "source_url", "kev")}
        fields["kev_added"] = kev.get(hit[0]) if hit else None
        fields["priority"] = priority(it["severity"], it["kev"])
        if cur is None:
            prod = products.get(it["product"])
            cur = Advisory(issuer=it["issuer"], advisory_id=it["advisory_id"], product_id=prod.id if prod else None,
                           evidence_id=snap_id, content_hash=h, first_seen_at=now, last_seen_at=now, **fields)
            session.add(cur)
            session.flush()
            session.add(AdvisoryRevision(advisory_id=cur.id, content_hash=h, previous_hash=None, changed=["created"],
                                         observed_at=now, evidence_id=snap_id))
            stat["added"] += 1
            continue
        cur.last_seen_at = now
        if cur.content_hash == h:
            stat["unchanged"] += 1
            continue
        changed = [k for k in HASHED if k in fields and _norm(getattr(cur, k)) != _norm(fields[k])]
        session.add(AdvisoryRevision(advisory_id=cur.id, content_hash=h, previous_hash=cur.content_hash,
                                     changed=changed or ["content"], observed_at=now, evidence_id=snap_id))
        for k, v in fields.items():
            setattr(cur, k, v)
        cur.content_hash, cur.evidence_id, cur.revised_at = h, snap_id, now
        stat["revised"] += 1
    session.flush()
    return stat


def _norm(v):
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).isoformat()
    return v


def collect(session: Session, *, fetch_k8s: Callable = lo.fetch_official, fetch_gh: Callable = vr.fetch_github,
            fetch_kev_: Callable = fetch_kev, projects: Iterable[str] = (), trigger: str = "manual",
            triggered_by: str, idempotency_key: str, fetch_os: dict | None = None) -> JobRun:
    existing = session.scalar(select(JobRun).where(JobRun.idempotency_key == idempotency_key))
    if existing is not None:
        return existing
    from . import os_sources as oss
    selected = list(projects) or ["kubernetes", *GHSA_PROJECTS, *oss.OS_SOURCES]
    bad = [p for p in selected if p not in vr.CATALOG and p not in oss.OS_SOURCES]
    if bad:
        raise ValueError(f"unknown project(s): {', '.join(bad)}")
    run = JobRun(job_type="security", trigger=trigger, triggered_by=triggered_by[:64],
                 idempotency_key=idempotency_key, status="running", summary={})
    session.add(run)
    session.flush()
    prods = vr.ensure_products(session, [p for p in selected if p in vr.CATALOG])
    os_sel = [p for p in selected if p in oss.OS_SOURCES]
    lo.ensure_products(session, os_sel)
    prods.update({p: session.scalar(select(Product).where(Product.slug == p)) for p in os_sel})
    from concurrent.futures import ThreadPoolExecutor

    fetch_os = fetch_os or {}
    urls = {p: (K8S_FEED if p == "kubernetes" else oss.URLS[p] if p in oss.OS_SOURCES else ghsa_url(p)) for p in selected}

    def fetcher(p):
        if p == "kubernetes":
            return fetch_k8s
        if p in oss.OS_SOURCES:
            return fetch_os.get(p) or oss.fetch(p)
        return fetch_gh
    with ThreadPoolExecutor(max_workers=6) as pool:
        kev_f = pool.submit(fetch_kev_, KEV_URL)
        futs = {p: pool.submit(fetcher(p), u) for p, u in urls.items()}
    per: dict[str, dict] = {}
    try:
        kf = kev_f.result()
        kev = parse_kev(kf)
        _snapshot(session, KEV_URL, kf, None)
        per["cisa-kev"] = {"ok": True, "added": 0, "unchanged": len(kev)}
    except (lo.SourceError, ValueError) as exc:  # without KEV, P0 cannot be decided -> report, keep going
        kev = {}
        per["cisa-kev"] = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}", "added": 0}
    now = utcnow()
    for p in selected:
        try:
            f = futs[p].result()
            items = (parse_k8s_feed(f) if p == "kubernetes" else oss.PARSERS[p](f) if p in oss.OS_SOURCES
                     else parse_ghsa(f, p))
            snap = _snapshot(session, urls[p], f, prods[p].id)
            per[p] = {"ok": True, **upsert(session, items, kev, snap, prods, now)}
        except (lo.SourceError, ValueError) as exc:
            per[p] = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}", "added": 0}
    fails = sum(1 for v in per.values() if not v["ok"])
    run.summary = {"products": per, "added": sum(v.get("added", 0) for v in per.values()),
                   "revised": sum(v.get("revised", 0) for v in per.values()),
                   "unchanged": sum(v.get("unchanged", 0) for k, v in per.items() if k != "cisa-kev")}
    run.status = "failed" if fails == len(per) else "partial" if fails else "succeeded"
    run.finished_at = utcnow()
    session.flush()
    return run


# ---------------------------------------------------------------- views / approval
def _view(a: Advisory, slug: str | None) -> dict:
    return {"issuer": a.issuer, "advisory_id": a.advisory_id, "product_slug": slug, "cves": a.cves, "title": a.title,
            "severity": a.severity, "cvss_score": a.cvss_score, "cvss_vector": a.cvss_vector, "kev": a.kev,
            "kev_added": a.kev_added.isoformat() if a.kev_added else None, "priority": a.priority, "status": a.status,
            "affected": a.affected, "published_at": a.published_at.isoformat() if a.published_at else None,
            "vendor_updated_at": a.vendor_updated_at.isoformat() if a.vendor_updated_at else None,
            "withdrawn": a.withdrawn_at is not None, "source_url": a.source_url,
            "verified_at": a.last_seen_at.isoformat() if a.last_seen_at else None}


def _sort(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: (PRIORITY_ORDER.get(r["priority"], 9), -(_ts(r.get("published_at")))))


def _ts(iso) -> float:
    d = _dt(iso)
    return d.timestamp() if d else 0.0


def _slugs(session: Session) -> dict:
    return {p.id: p.slug for p in session.scalars(select(Product))}


def admin_list(session: Session, *, priority_in: Iterable[str] = (), product: str | None = None,
               state: str = "all", q: str | None = None, limit: int | None = 500) -> list[dict]:
    """Admin rows. Items that need a decision (승인 대기 / 변경됨) come first so a display limit never hides them."""
    slugs = _slugs(session)
    rows = []
    for a in session.scalars(select(Advisory)):
        r = _view(a, slugs.get(a.product_id))
        r["id"] = str(a.id)
        r["approval"] = ("unpublished" if a.unpublished_at else "approved" if a.approved_at else "pending")
        r["changed_since_approval"] = bool(a.approved_hash and a.approved_hash != a.content_hash)
        r["first_seen_at"] = a.first_seen_at.isoformat() if a.first_seen_at else None
        r["revised_at"] = a.revised_at.isoformat() if a.revised_at else None
        rows.append(r)
    pri = set(priority_in)
    rows = [r for r in rows if (not pri or r["priority"] in pri) and (not product or r["product_slug"] == product)
            and (state == "all" or (state == "pending" and r["approval"] == "pending")
                 or (state == "changed" and r["changed_since_approval"]))
            and (not q or q.lower() in f"{r['advisory_id']} {' '.join(r['cves'])} {r['title']}".lower())]
    rows = sorted(_sort(rows), key=lambda r: 0 if (r["approval"] == "pending" or r["changed_since_approval"]) else 1)
    return rows if limit is None else rows[:limit]


def public_list(session: Session, *, priority_in: Iterable[str] = (), product: str | None = None,
                q: str | None = None) -> list[dict]:
    rows = []
    for a in session.scalars(select(Advisory).where(Advisory.approved_at.is_not(None), Advisory.unpublished_at.is_(None))):
        snap = dict(a.published_snapshot or {})
        if snap:
            rows.append(snap)
    pri = set(priority_in)
    rows = [r for r in rows if (not pri or r["priority"] in pri) and (not product or r["product_slug"] == product)
            and (not q or q.lower() in f"{r['advisory_id']} {' '.join(r['cves'])} {r['title']}".lower())]
    return _sort(rows)


def set_approval(session: Session, ids: Iterable[uuid.UUID], *, actor: str, approve: bool) -> dict:
    out = {"changed": 0, "unchanged": 0, "refused": 0}
    slugs = _slugs(session)
    now = utcnow()
    for rid in dict.fromkeys(ids):
        a = session.get(Advisory, rid)
        if a is None:
            out["refused"] += 1
        elif approve:
            if a.approved_at and not a.unpublished_at and a.approved_hash == a.content_hash:
                out["unchanged"] += 1
                continue
            a.approved_at, a.approved_by, a.unpublished_at = now, actor, None
            a.approved_hash, a.published_snapshot = a.content_hash, _view(a, slugs.get(a.product_id))
            out["changed"] += 1
        elif a.approved_at is None or a.unpublished_at is not None:
            out["unchanged"] += 1
        else:
            a.unpublished_at = now
            out["changed"] += 1
    session.flush()
    return out


def summary(session: Session, since: datetime) -> dict:
    rows = admin_list(session, limit=None)  # counts over everything, not the displayed page
    new = [r for r in rows if r["first_seen_at"] and _dt(r["first_seen_at"]) and _dt(r["first_seen_at"]) >= since]
    return {"total": len(rows), "pending": sum(1 for r in rows if r["approval"] == "pending"),
            "changed": sum(1 for r in rows if r["changed_since_approval"]),
            "new_urgent": [r for r in new if r["priority"] in ("P0", "P1")][:10],
            "by_priority": {p: sum(1 for r in rows if r["priority"] == p) for p in PRIORITY_ORDER}}


def watch_state(session: Session) -> dict:
    s = session.get(AppSetting, WATCH_KEY)
    v = s.value if s else {}
    return {"enabled": bool(v.get("enabled", False)), "interval_minutes": int(v.get("interval_minutes", 15)),
            "updated_by": s.updated_by if s else None, "updated_at": s.updated_at.isoformat() if s else None}


def set_watch(session: Session, enabled: bool, actor: str) -> dict:
    s = session.get(AppSetting, WATCH_KEY)
    if s is None:
        s = AppSetting(key=WATCH_KEY, value={})
        session.add(s)
    s.value = {"enabled": bool(enabled), "interval_minutes": 15}
    s.updated_by, s.updated_at = actor, utcnow()
    session.flush()
    return watch_state(session)
