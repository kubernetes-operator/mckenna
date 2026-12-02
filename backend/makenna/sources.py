"""출처 관리 (F13): configured official sources, last success/failure, last snapshot, safe connection test.

The list comes from the collectors' own catalogs (not from user input), so a connection test can
only reach a known official URL (no SSRF via this screen). Tests fetch + parse but store nothing.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db.models import JobRun, LifecycleBackfillRun, Source, SourceSnapshot
from .lifecycle import manual as lm
from .lifecycle import official as lo
from .security import advisories as sec
from .versions import releases as vr


@dataclass(frozen=True)
class CatalogSource:
    key: str  # "<job>:<product>"
    job: str  # eos / versions
    product: str
    name: str
    kind: str  # lifecycle / release
    method: str
    url: str  # fetched URL
    page: str  # human page to open (official site)
    terms: str


def catalog(enabled_eos: list[str]) -> list[CatalogSource]:
    out = []
    for slug, (urls, _parser) in lo.SOURCES.items():
        info = lo.CATALOG[slug]
        for u in urls:
            out.append(CatalogSource(f"eos:{slug}", "eos", slug, info.name, "lifecycle", "공식 페이지(HTML)", u, u,
                                     info.terms))
    for slug in lo.MANUAL_ONLY:
        info = lo.CATALOG[slug]
        out.append(CatalogSource(f"manual:{slug}", "manual", slug, info.name, "lifecycle", "직접 입력(자동 수집 안 함)",
                                 "", lm.CHECK_PAGES[slug], info.terms))
    for slug, p in vr.CATALOG.items():
        out.append(CatalogSource(f"versions:{slug}", "versions", slug, p.name, "release", "GitHub API",
                                 vr.releases_url(p), f"https://github.com/{p.repo}/releases", "GitHub API terms"))
    out.append(CatalogSource("kubespray:defaults", "kubespray", "kubespray", "Kubespray 기본값 (태그 커밋의 설정 파일)",
                             "compatibility", "GitHub API + raw 파일", vr.releases_url(vr.CATALOG["kubespray"]),
                             "https://github.com/kubernetes-sigs/kubespray/tree/master/roles/kubespray_defaults",
                             "Apache-2.0 (repository)"))
    out.append(CatalogSource("security:kubernetes", "security", "kubernetes", "Kubernetes 공식 CVE 피드", "security",
                             "JSON Feed", sec.K8S_FEED, "https://kubernetes.io/docs/reference/issues-security/official-cve-feed/",
                             "CC BY 4.0 (LF Projects terms of use)"))
    for slug in sec.GHSA_PROJECTS:
        p = vr.CATALOG[slug]
        out.append(CatalogSource(f"security:{slug}", "security", slug, f"{p.name} 보안 권고", "security", "GitHub API",
                                 sec.ghsa_url(slug), f"https://github.com/{p.repo}/security/advisories", "GitHub API terms"))
    from .security import os_sources as oss
    for slug, name in (("ubuntu", "Ubuntu 보안 공지 (USN, ESM 포함)"), ("rocky", "Rocky Linux errata (RLSA)"),
                       ("rhel", "RHEL 보안 권고 (RHSA, Security Data API)")):
        page = {"ubuntu": "https://ubuntu.com/security/notices", "rocky": "https://errata.rockylinux.org/",
                "rhel": "https://access.redhat.com/security/data"}[slug]
        terms = {"ubuntu": "Canonical terms (사용자 승인)", "rocky": "RESF errata (공개)", "rhel": "CC BY 4.0"}[slug]
        out.append(CatalogSource(f"security:{slug}", "security", slug, name, "security", "JSON API", oss.URLS[slug], page, terms))
    out.append(CatalogSource("news:hacker-news", "news", "hacker-news", "기술 뉴스 (Hacker News, 토픽 참고)", "news", "JSON API",
                             "https://hn.algolia.com/api/v1/search", "https://news.ycombinator.com/", "토픽 발굴용(사실 근거 아님)"))
    out.append(CatalogSource("security:cisa-kev", "security", "cisa-kev", "CISA KEV (실제 악용 취약점)", "security", "JSON",
                             sec.KEV_URL, "https://www.cisa.gov/known-exploited-vulnerabilities-catalog",
                             "U.S. Government work (public domain)"))
    return out


def _last_failures(session: Session) -> dict[str, str]:
    """key -> latest error message, from the most recent run that included the source."""
    out: dict[str, str] = {}
    seen: set[str] = set()
    eos = session.scalars(select(LifecycleBackfillRun).order_by(LifecycleBackfillRun.started_at.desc()).limit(30))
    for run in eos:
        for slug, by_src in (run.source_coverage or {}).items():
            k = f"eos:{slug}"
            if k in seen:
                continue
            seen.add(k)
            err = next((v.get("error") for v in by_src.values() if v.get("error")), None)
            if err:
                out[k] = err
    for run in session.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(30)):
        for slug, v in ((run.summary or {}).get("products") or {}).items():
            k = f"{run.job_type}:{slug}"
            if k in seen:
                continue
            seen.add(k)
            if not v.get("ok", True):
                out[k] = v.get("error") or "failed"
    return out


def view(session: Session, enabled_eos: list[str]) -> list[dict]:
    fails = _last_failures(session)
    rows = []
    for c in catalog(enabled_eos):
        src = session.scalar(select(Source).where(Source.url == c.url)) if c.url else None
        snap = None
        if src is not None:
            snap = session.scalar(select(SourceSnapshot).where(SourceSnapshot.source_id == src.id)
                                  .order_by(SourceSnapshot.retrieved_at.desc()).limit(1))
        enabled = (c.job == "eos" and c.product in enabled_eos) or c.job in ("versions", "security", "kubespray", "news")
        rows.append({
            "key": c.key, "job": c.job, "product": c.product, "name": c.name, "kind": c.kind, "method": c.method,
            "page": c.page, "terms": c.terms, "enabled": enabled if c.job != "manual" else False,
            "last_success": src.last_success.isoformat() if src is not None and src.last_success else None,
            "last_snapshot": {"retrieved_at": snap.retrieved_at.isoformat(), "sha256": snap.hash,
                              "http_status": snap.http_status} if snap is not None else None,
            "last_error": fails.get(c.key),
            "testable": c.job in ("eos", "versions", "security", "news"),
        })
    return rows


def test(key: str, *, eos_fetch: Callable = lo.fetch_official, gh_fetch: Callable = vr.fetch_github,
         kev_fetch: Callable | None = None) -> dict:
    """Fetch + parse one catalog source without storing anything."""
    kev_fetch = kev_fetch or sec.fetch_kev
    job, _, slug = key.partition(":")
    t0 = time.monotonic()
    try:
        if job == "eos" and slug in lo.SOURCES:
            urls, parser = lo.SOURCES[slug]
            n = 0
            for u in urls:
                f = eos_fetch(u)
                n += len(parser(f))
        elif job == "security" and slug == "kubernetes":
            f = eos_fetch(sec.K8S_FEED)
            n = len(sec.parse_k8s_feed(f))
        elif job == "security" and slug in ("ubuntu", "rocky", "rhel"):
            from .security import os_sources as oss
            f = oss.fetch(slug)(oss.URLS[slug])
            n = len(oss.PARSERS[slug](f))
        elif job == "news":
            from .news import hn
            from datetime import datetime, timezone
            f = hn.fetch(hn.search_url(datetime.now(timezone.utc)))
            n = len(hn.parse(f))
        elif job == "security" and slug == "cisa-kev":
            f = kev_fetch(sec.KEV_URL)
            n = len(sec.parse_kev(f))
        elif job == "security" and slug in sec.GHSA_PROJECTS:
            f = gh_fetch(sec.ghsa_url(slug))
            n = len(sec.parse_ghsa(f, slug))
        elif job == "versions" and slug in vr.CATALOG:
            p = vr.CATALOG[slug]
            f = gh_fetch(vr.releases_url(p))
            n = len(vr.parse_releases(f, p))
        else:
            raise KeyError(key)
    except KeyError:
        raise
    except (lo.SourceError, ValueError) as exc:
        return {"key": key, "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                "ms": int((time.monotonic() - t0) * 1000)}
    return {"key": key, "ok": True, "http_status": f.status, "bytes": len(f.body), "parsed": n,
            "ms": int((time.monotonic() - t0) * 1000)}
