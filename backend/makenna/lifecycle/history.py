"""EOS/Lifecycle history: 5-year window, append-only records, backfill runs, search, CSV.

Rules (docs/04, docs/08):
- No date without evidence. provenance=official requires an official evidence URL;
  calculated requires calculation_basis; otherwise the date is None and status Unknown.
- Missing historical documents are NOT interpreted as EOS.
- Records are never overwritten or deleted: changes append a new row and mark the old one
  superseded_by_id (withdrawals set withdrawn_at on a new row).
- 5 years is the default *search* window, not a retention policy.
- Publication needs approval (auto publish OFF): the public view shows, per key, the newest
  revision an admin approved. New revisions stay pending; the last approved one stays public.
  공개 취소 (unpublish) hides the whole key until an admin approves the current revision again.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Iterable, Protocol
from urllib.parse import urlsplit

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..db.models import LifecycleBackfillRun, LifecycleRecord, Product, utcnow

PHASES = ("general", "security", "extended", "eol", "eos")
STATUS_FILTERS = ("all", "active", "expired", "unknown")


class LifecycleError(ValueError):
    pass


def years_before(d: date, years: int) -> date:
    """Calendar subtraction; Feb 29 maps to Feb 28 in non-leap target years."""
    try:
        return d.replace(year=d.year - years)
    except ValueError:  # Feb 29 -> non-leap year
        return d.replace(year=d.year - years, day=28)


def default_window(today: date, years: int = 5) -> tuple[date, date]:
    """[today - years, today] inclusive. 2026-11-28 -> 2021-11-28 .. 2026-11-28."""
    return years_before(today, years), today


def derive_status(end_date: date | None, provenance: str, today: date) -> str:
    if end_date is None or provenance == "unknown":
        return "unknown"
    return "expired" if end_date <= today else "supported"


def summarize(rows: list[dict]) -> dict:
    """Counts for the mockup's 3 cards (추적 제품 / 지원 중 / 확인 필요), over unfiltered 'all' rows."""
    out = {"tracked_products": len({r["product_slug"] for r in rows}),
           "supported": sum(1 for r in rows if r["status"] == "supported"),
           "needs_review": sum(1 for r in rows if r["status"] == "unknown"),
           "expired_in_window": sum(1 for r in rows if r["status"] == "expired")}
    if any("approval" in r for r in rows):  # admin view only
        out["pending_approval"] = sum(1 for r in rows if r.get("approval") == "pending")
    return out


@dataclass(frozen=True)
class Observation:
    """One normalized lifecycle fact produced by a source adapter (from a stored snapshot)."""
    product_slug: str
    branch: str
    phase: str
    end_date: date | None
    provenance: str  # official / calculated / unknown
    date_kind: str  # actual / planned / observed / unknown
    evidence_url: str | None = None
    evidence_id: uuid.UUID | None = None
    verified_at: datetime | None = None
    precision: str = "day"
    edition: str | None = None
    distribution: str | None = None
    support_conditions: str | None = None
    calculation_basis: str | None = None
    policy: str | None = None
    withdrawn: bool = False
    entry_method: str = "auto"  # auto (adapter) | manual (typed by an operator from the official page)
    entered_by: str | None = None

    def validate(self) -> None:
        if self.phase not in PHASES:
            raise LifecycleError(f"unknown phase {self.phase!r}")
        if self.entry_method not in ("auto", "manual"):
            raise LifecycleError("invalid entry_method")
        if self.provenance not in ("official", "calculated", "unknown"):
            raise LifecycleError("invalid provenance")
        if self.provenance == "unknown":
            if self.end_date is not None:
                raise LifecycleError("unknown provenance must not carry a date (no guessing)")
        else:
            if self.end_date is None:
                raise LifecycleError(f"{self.provenance} record requires end_date")
            if not self.evidence_url:
                raise LifecycleError("dated record requires an evidence URL")
            if self.provenance == "calculated" and not self.calculation_basis:
                raise LifecycleError("calculated date requires calculation_basis")
        if self.evidence_url:
            parts = urlsplit(self.evidence_url)
            if parts.scheme != "https" or not parts.hostname:
                raise LifecycleError("evidence URL must be https")

    def key(self) -> tuple:
        return (self.product_slug, self.branch, self.phase, self.edition or "", self.distribution or "")

    def content_hash(self) -> str:
        payload = {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in self.__dict__.items()
                   if k not in ("verified_at", "evidence_id", "entry_method", "entered_by")}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _current(session: Session, product_id: uuid.UUID, obs: Observation) -> LifecycleRecord | None:
    q = select(LifecycleRecord).where(
        LifecycleRecord.product_id == product_id, LifecycleRecord.branch == obs.branch,
        LifecycleRecord.phase == obs.phase, LifecycleRecord.superseded_by_id.is_(None))
    q = q.where(LifecycleRecord.edition.is_(None) if obs.edition is None else LifecycleRecord.edition == obs.edition)
    q = q.where(LifecycleRecord.distribution.is_(None) if obs.distribution is None
                else LifecycleRecord.distribution == obs.distribution)
    return session.scalar(q)


def record_observation(session: Session, obs: Observation, *, today: date,
                       run: LifecycleBackfillRun | None = None) -> str:
    """Append-only upsert. Returns 'added' | 'revised' | 'unchanged'."""
    obs.validate()
    product = session.scalar(select(Product).where(Product.slug == obs.product_slug))
    if product is None:
        raise LifecycleError(f"unknown product {obs.product_slug!r}")
    h = obs.content_hash()
    cur = _current(session, product.id, obs)
    if cur is not None and cur.content_hash == h:
        if obs.verified_at:  # re-verification timestamp only, never moved backwards
            prev = cur.verified_at
            if prev is not None and prev.tzinfo is None:
                prev = prev.replace(tzinfo=timezone.utc)  # SQLite returns naive UTC
            if prev is None or obs.verified_at > prev:
                cur.verified_at = obs.verified_at
        return "unchanged"
    new = LifecycleRecord(
        id=uuid.uuid4(), product_id=product.id, branch=obs.branch, phase=obs.phase, end_date=obs.end_date,
        precision=obs.precision, status=derive_status(obs.end_date, obs.provenance, today), policy=obs.policy,
        evidence_id=obs.evidence_id, evidence_url=obs.evidence_url, verified_at=obs.verified_at or utcnow(),
        date_kind=obs.date_kind if obs.end_date else "unknown", provenance=obs.provenance, edition=obs.edition,
        distribution=obs.distribution, support_conditions=obs.support_conditions,
        calculation_basis=obs.calculation_basis, content_hash=h,
        withdrawn_at=utcnow() if obs.withdrawn else None, backfill_run_id=run.id if run else None,
        entry_method=obs.entry_method, entered_by=obs.entered_by)
    session.add(new)
    session.flush()
    if cur is not None:
        cur.superseded_by_id = new.id
        session.flush()
        return "revised"
    return "added"


class LifecycleAdapter(Protocol):
    """Source adapter contract. Must read stored official snapshots; must not invent dates."""
    name: str

    def observations(self, product_slug: str, range_start: date, range_end: date) -> Iterable[Observation]: ...


@dataclass
class CoverageReport:
    per_source: dict = field(default_factory=dict)
    gaps: list = field(default_factory=list)


def run_backfill(session: Session, *, adapters: list[LifecycleAdapter], products: list[str], today: date,
                 mode: str, triggered_by: str, idempotency_key: str, years: int = 5,
                 range_start: date | None = None, range_end: date | None = None) -> LifecycleBackfillRun:
    """Initial/manual backfill or weekly incremental reconciliation. Re-running is safe.

    Same idempotency key returns the existing run (no double execution).
    """
    existing = session.scalar(select(LifecycleBackfillRun).where(LifecycleBackfillRun.idempotency_key == idempotency_key))
    if existing is not None:
        return existing
    dstart, dend = default_window(today, years)
    rs, re_ = range_start or dstart, range_end or dend
    if rs > re_:
        raise LifecycleError("range_start must be <= range_end")
    run = LifecycleBackfillRun(idempotency_key=idempotency_key, mode=mode, range_start=rs, range_end=re_,
                               status="running", triggered_by=triggered_by, started_at=utcnow())
    session.add(run)
    session.flush()
    cov = CoverageReport()
    failures = 0
    if not products:  # empty selection = all enabled products (never a silent no-op "success")
        products = list(session.scalars(select(Product.slug).where(Product.enabled.is_(True)).order_by(Product.slug)))
    if not products:
        cov.gaps.append({"reason": "no products selected or enabled"})
    def serves(ad, slug: str) -> bool:  # adapters may declare the products they cover
        return getattr(ad, "products", None) is None or slug in ad.products

    uncovered = [slug for slug in products if not any(serves(ad, slug) for ad in adapters)]
    for slug in uncovered:  # never report success when no official source was consulted
        cov.gaps.append({"product": slug, "reason": "no official source adapter configured"})
    for slug in products:
        for ad in adapters:
            if not serves(ad, slug):
                continue
            for note in getattr(ad, "known_gaps", []):
                cov.gaps.append({"product": slug, "source": ad.name, "reason": note})
            stat = {"added": 0, "revised": 0, "unchanged": 0, "rejected": 0, "error": None}
            try:
                for obs in ad.observations(slug, rs, re_):
                    # facts older than the window are kept too: 5y is a search default, not a cut-off
                    try:
                        res = record_observation(session, obs, today=today, run=run)
                    except LifecycleError as exc:
                        stat["rejected"] += 1
                        cov.gaps.append({"product": slug, "source": ad.name, "branch": obs.branch,
                                         "phase": obs.phase, "reason": str(exc)})
                        continue
                    stat[res] += 1
            except Exception as exc:  # adapter failure is recorded, run continues (partial)
                failures += 1
                stat["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
                cov.gaps.append({"product": slug, "source": ad.name, "reason": "source failed"})
            cov.per_source.setdefault(slug, {})[ad.name] = stat
            run.records_added += stat["added"]
            run.records_revised += stat["revised"]
            run.records_unchanged += stat["unchanged"]
    run.source_coverage, run.gaps = cov.per_source, cov.gaps
    attempted = sum(1 for slug in products for ad in adapters if serves(ad, slug))
    if not attempted:
        run.status = "partial"  # nothing was verified against an official source
    elif failures == attempted:
        run.status = "failed"
    else:
        run.status = "partial" if (failures or uncovered) else "succeeded"
    run.finished_at = utcnow()
    session.flush()
    return run


def run_view(run: LifecycleBackfillRun) -> dict:
    """One collection run for 작업 관리 (no secrets; triggered_by is an admin username or 'scheduler'/'cli')."""
    per_product = {}
    for slug, by_src in (run.source_coverage or {}).items():
        errs = [v.get("error") for v in by_src.values() if v.get("error")]
        per_product[slug] = {"ok": not errs, "error": errs[0] if errs else None,
                             "added": sum(v.get("added", 0) for v in by_src.values()),
                             "revised": sum(v.get("revised", 0) for v in by_src.values())}
    trig = run.triggered_by or ""
    return {"id": str(run.id), "job": "eos", "status": run.status, "mode": run.mode,
            "trigger": "scheduled" if trig == "scheduler" else "cli" if trig == "cli" else "manual",
            "triggered_by": trig, "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "added": run.records_added, "revised": run.records_revised, "unchanged": run.records_unchanged,
            "products": per_product,
            "gaps": [g for g in (run.gaps or []) if g.get("reason") not in ("no official source adapter configured",)]}


def recent_runs(session: Session, limit: int = 20) -> list[dict]:
    q = select(LifecycleBackfillRun).order_by(LifecycleBackfillRun.started_at.desc().nulls_last()).limit(limit)
    return [run_view(r) for r in session.scalars(q)]


# ---------------------------------------------------------------- search + CSV
@dataclass(frozen=True)
class LifecycleQuery:
    status: str = "all"  # all / active / expired / unknown
    end_from: date | None = None
    end_to: date | None = None
    products: tuple[str, ...] = ()
    phases: tuple[str, ...] = ()
    q: str | None = None
    include_history: bool = False  # superseded revisions (admin audit)
    published_only: bool = False  # public view: newest approved revision per key


def _key_of(rec: LifecycleRecord) -> tuple:
    return (rec.product_id, rec.branch, rec.phase, rec.edition or "", rec.distribution or "")


def published_records(session: Session) -> dict[tuple, LifecycleRecord]:
    """Per lifecycle key, the newest approved, not unpublished revision (withdrawn ones hide the key)."""
    latest: dict[tuple, LifecycleRecord] = {}
    for rec in session.scalars(select(LifecycleRecord).where(LifecycleRecord.approved_at.is_not(None),
                                                             LifecycleRecord.unpublished_at.is_(None))):
        k, cur = _key_of(rec), latest.get(_key_of(rec))
        if cur is None or (rec.superseded_by_id is None, rec.recorded_at) > (cur.superseded_by_id is None, cur.recorded_at):
            latest[k] = rec
    return {k: r for k, r in latest.items() if r.withdrawn_at is None}


def approve(session: Session, ids: Iterable[uuid.UUID], *, actor: str, now: datetime | None = None) -> dict:
    """Approve current revisions for publication. Superseded/withdrawn/unknown ids are refused."""
    now = now or utcnow()
    out = {"approved": [], "already": [], "refused": []}
    for rid in dict.fromkeys(ids):
        rec = session.get(LifecycleRecord, rid)
        if rec is None or rec.superseded_by_id is not None or rec.withdrawn_at is not None:
            out["refused"].append(str(rid))
        elif rec.approved_at is not None and rec.unpublished_at is None:
            out["already"].append(str(rid))
        else:  # pending, or re-publishing after 공개 취소
            rec.approved_at, rec.approved_by = now, actor
            rec.unpublished_at = rec.unpublished_by = None
            out["approved"].append(str(rid))
    session.flush()
    return out


def unpublish(session: Session, ids: Iterable[uuid.UUID], *, actor: str, now: datetime | None = None) -> dict:
    """공개 취소: hide each record's key from the public view (all approved revisions of the key, so an
    older approved date does not resurface). Nothing is deleted; re-approve to publish again."""
    now = now or utcnow()
    out = {"unpublished": [], "not_public": [], "refused": []}
    done: set[tuple] = set()
    for rid in dict.fromkeys(ids):
        rec = session.get(LifecycleRecord, rid)
        if rec is None:
            out["refused"].append(str(rid))
            continue
        k = _key_of(rec)
        if k in done:
            out["unpublished"].append(str(rid))
            continue
        q = select(LifecycleRecord).where(
            LifecycleRecord.product_id == rec.product_id, LifecycleRecord.branch == rec.branch,
            LifecycleRecord.phase == rec.phase, LifecycleRecord.approved_at.is_not(None),
            LifecycleRecord.unpublished_at.is_(None))
        visible = [r for r in session.scalars(q) if _key_of(r) == k]
        if not visible:
            out["not_public"].append(str(rid))
            continue
        for r in visible:
            r.unpublished_at, r.unpublished_by = now, actor
        done.add(k)
        out["unpublished"].append(str(rid))
    session.flush()
    return out


def search(session: Session, query: LifecycleQuery, *, today: date, years: int = 5) -> list[dict]:
    if query.status not in STATUS_FILTERS:
        raise LifecycleError("invalid status filter")
    start_default, _ = default_window(today, years)
    stmt = select(LifecycleRecord, Product).join(Product, Product.id == LifecycleRecord.product_id)
    published = published_records(session)
    if query.published_only:
        stmt = stmt.where(LifecycleRecord.id.in_([r.id for r in published.values()]))
    elif not query.include_history:
        stmt = stmt.where(LifecycleRecord.superseded_by_id.is_(None), LifecycleRecord.withdrawn_at.is_(None))
    if query.products:
        stmt = stmt.where(Product.slug.in_(query.products))
    if query.phases:
        stmt = stmt.where(LifecycleRecord.phase.in_(query.phases))
    if query.q:
        like = f"%{query.q.lower()}%"
        stmt = stmt.where(or_(Product.name.ilike(like), Product.slug.ilike(like), LifecycleRecord.branch.ilike(like)))
    if query.status == "unknown":
        stmt = stmt.where(LifecycleRecord.end_date.is_(None))
    elif query.status == "expired":
        lo = query.end_from or start_default
        hi = min(query.end_to or today, today)
        stmt = stmt.where(LifecycleRecord.end_date.is_not(None), LifecycleRecord.end_date >= lo,
                          LifecycleRecord.end_date <= hi)
    elif query.status == "active":
        stmt = stmt.where(LifecycleRecord.end_date.is_not(None), LifecycleRecord.end_date > today)
        if query.end_to:
            stmt = stmt.where(LifecycleRecord.end_date <= query.end_to)
    else:  # all = current/planned + unknown + expired within window (mockup: "전체 (최근 5년 종료 포함)")
        lo = query.end_from or start_default
        stmt = stmt.where(or_(LifecycleRecord.end_date.is_(None), LifecycleRecord.end_date >= lo))
        if query.end_to:
            stmt = stmt.where(or_(LifecycleRecord.end_date.is_(None), LifecycleRecord.end_date <= query.end_to))
    rows = []
    for rec, prod in session.execute(stmt):
        rows.append({
            "product": prod.name, "product_slug": prod.slug, "branch": rec.branch, "phase": rec.phase,
            "edition": rec.edition, "distribution": rec.distribution,
            "end_date": rec.end_date.isoformat() if rec.end_date else None,
            "status": derive_status(rec.end_date, rec.provenance, today),
            "date_kind": rec.date_kind, "provenance": rec.provenance, "precision": rec.precision,
            "support_conditions": rec.support_conditions, "calculation_basis": rec.calculation_basis,
            "source_url": rec.evidence_url, "verified_at": rec.verified_at.isoformat() if rec.verified_at else None,
            "superseded": rec.superseded_by_id is not None, "entry_method": rec.entry_method,
        })
        if not query.published_only:  # admin view: approval state + what the public currently sees
            pub = published.get(_key_of(rec))
            rows[-1].update({
                "id": str(rec.id), "approved_at": rec.approved_at.isoformat() if rec.approved_at else None,
                "approval": "unpublished" if rec.unpublished_at else "approved" if rec.approved_at else "pending",
                "public": pub is not None,
                "published_end_date": (pub.end_date.isoformat() if pub.end_date else None)
                if pub is not None and pub.id != rec.id else None,
                "published_precision": pub.precision if pub is not None and pub.id != rec.id else None,
            })
    # end date descending; Unknown (no date) last; stable tie-break
    dated = sorted([r for r in rows if r["end_date"]], key=lambda r: (r["end_date"], r["product"], r["branch"]), reverse=True)
    undated = sorted([r for r in rows if not r["end_date"]], key=lambda r: (r["product"], r["branch"], r["phase"]))
    return dated + undated


CSV_COLUMNS = ["product", "branch", "phase", "edition", "distribution", "end_date", "precision", "status", "date_kind",
               "provenance", "entry_method", "support_conditions", "calculation_basis", "source_url", "verified_at"]


def _csv_safe(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s  # CSV/formula injection guard


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for r in rows:
        w.writerow([_csv_safe(r.get(c)) for c in CSV_COLUMNS])
    return "﻿" + buf.getvalue()
