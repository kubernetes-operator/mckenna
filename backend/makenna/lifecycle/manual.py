"""Manual entry of official lifecycle dates (user decisions 2026-11-29/30).

Used where automated retrieval is not done — RHEL: Red Hat terms of use 4(e) forbid robots /
site retrieval applications; Windows Server: no automatic collection (user decision). An operator opens the official page, reads the date, and records:
the date, the exact official page URL (host allowlisted per product), and the day they checked it
(최종 확인일). Nothing is calculated; the record is provenance=official, entry_method=manual.

Re-entering identical values only refreshes the last-checked date (no new row); a different
date appends a revision (history kept, nothing overwritten or deleted).
"""
from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import LifecycleRecord, Product
from .history import PHASES, LifecycleError, Observation, record_observation
from .official import CATALOG, ensure_products

KST = ZoneInfo("Asia/Seoul")

# Where an operator checks each product (link shown in the entry screen) and which hosts may be cited.
CHECK_PAGES = {  # manual-only products first (RHEL, Windows Server: never fetched automatically)
    "rhel": "https://access.redhat.com/product-life-cycles/?product=Red%20Hat%20Enterprise%20Linux",
    "windows-server": "https://learn.microsoft.com/en-us/lifecycle/products/?terms=windows%20server",
    "ubuntu": "https://ubuntu.com/about/release-cycle",
    "kubernetes": "https://kubernetes.io/releases/",
    "rocky": "https://docs.rockylinux.org/releases/",
}
EVIDENCE_HOSTS = {
    "rhel": {"access.redhat.com", "docs.redhat.com", "www.redhat.com"},
    "ubuntu": {"ubuntu.com", "wiki.ubuntu.com"},
    "windows-server": {"learn.microsoft.com"},
    "kubernetes": {"kubernetes.io"},
    "rocky": {"docs.rockylinux.org", "rockylinux.org"},
}
BRANCH_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z .\-]{0,31}$")
TEXT_MAX = 200


@dataclass(frozen=True)
class ManualEntry:
    product: str
    branch: str
    phase: str
    end_date: date
    evidence_url: str
    verified_on: date  # 최종 확인일 (KST date the operator checked the official page)
    precision: str = "day"  # day | month (when the page only shows a month)
    edition: str | None = None
    support_conditions: str | None = None


def _clean(s: str | None, limit: int) -> str | None:
    if s is None:
        return None
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] != "C").strip()  # drop control chars
    if len(s) > limit:
        raise LifecycleError(f"text longer than {limit} characters")
    return s or None


def check_evidence_url(product: str, url: str) -> str:
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443):
        raise LifecycleError("확인 페이지 URL은 https 공식 주소여야 합니다")
    if parts.hostname not in EVIDENCE_HOSTS[product]:
        raise LifecycleError(f"{CATALOG[product].name} 공식 사이트 주소만 사용할 수 있습니다: "
                             + ", ".join(sorted(EVIDENCE_HOSTS[product])))
    return url.strip()


def to_observation(e: ManualEntry, *, actor: str, now: datetime, today: date | None = None) -> Observation:
    if e.product not in CATALOG:
        raise LifecycleError("unknown product")
    branch = (e.branch or "").strip()
    if not BRANCH_RE.match(branch):
        raise LifecycleError("버전 표기가 올바르지 않습니다 (예: 9, 8.10, 2022)")
    if e.phase not in PHASES:
        raise LifecycleError("unknown phase")
    if e.precision not in ("day", "month"):
        raise LifecycleError("precision must be day or month")
    today_kst = today or now.astimezone(KST).date()
    if e.verified_on > today_kst:
        raise LifecycleError("최종 확인일은 미래일 수 없습니다")
    if e.verified_on.year < 2000 or not (1990 <= e.end_date.year <= 2100):
        raise LifecycleError("날짜 범위가 올바르지 않습니다")
    end = e.end_date
    if e.precision == "month":  # page shows only a month: store its last day, show YYYY-MM
        end = end.replace(day=calendar.monthrange(end.year, end.month)[1])
    url = check_evidence_url(e.product, e.evidence_url)
    # same-day check keeps the actual time; an earlier check day is recorded as that day (KST midnight)
    verified_at = now if e.verified_on == now.astimezone(KST).date() else datetime.combine(e.verified_on, time(0), KST)
    return Observation(
        e.product, branch, e.phase, end, "official", "actual" if end <= e.verified_on else "planned",
        evidence_url=url, verified_at=verified_at.astimezone(timezone.utc), precision=e.precision,
        edition=_clean(e.edition, 64), support_conditions=_clean(e.support_conditions, TEXT_MAX),
        entry_method="manual", entered_by=actor)


def enter(session: Session, e: ManualEntry, *, actor: str, now: datetime | None = None,
          today: date | None = None) -> tuple[str, LifecycleRecord]:
    """Validate + record. Returns ('added'|'revised'|'unchanged', current record)."""
    now = now or datetime.now(timezone.utc)
    today = today or now.astimezone(KST).date()
    obs = to_observation(e, actor=actor, now=now, today=today)
    ensure_products(session, [e.product])
    result = record_observation(session, obs, today=today)
    prod = session.scalar(select(Product).where(Product.slug == e.product))
    q = select(LifecycleRecord).where(
        LifecycleRecord.product_id == prod.id, LifecycleRecord.branch == obs.branch,
        LifecycleRecord.phase == obs.phase, LifecycleRecord.superseded_by_id.is_(None))
    q = q.where(LifecycleRecord.edition.is_(None) if obs.edition is None else LifecycleRecord.edition == obs.edition)
    q = q.where(LifecycleRecord.distribution.is_(None))
    return result, session.scalar(q)


def meta() -> list[dict]:
    return [{"product": slug, "name": CATALOG[slug].name, "check_page": CHECK_PAGES[slug],
             "evidence_hosts": sorted(EVIDENCE_HOSTS[slug])} for slug in CHECK_PAGES]
