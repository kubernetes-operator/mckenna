"""관리자 대시보드: counts that need attention, upcoming EOS (D-180/90/30), recent runs. Read-only."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db.models import JobRun, LifecycleRecord, Product, ProductVersion
from .lifecycle import history as lh
from . import notify, ops
from .compat import kubespray as ksp
from .security import advisories as sec
from .versions import releases as vr

EOS_ALERT_DAYS = (30, 90, 180)


def upcoming_eos(session: Session, today: date, days: int = 180) -> list[dict]:
    """Published (approved) EOS dates within `days`, nearest first, with the D-day bucket."""
    prods = {p.id: p for p in session.scalars(select(Product))}
    out = []
    for rec in lh.published_records(session).values():
        if rec.end_date is None or not (today <= rec.end_date <= today + timedelta(days=days)):
            continue
        left = (rec.end_date - today).days
        p = prods.get(rec.product_id)
        out.append({"product": p.name if p else "?", "product_slug": p.slug if p else "?", "branch": rec.branch,
                    "phase": rec.phase, "end_date": rec.end_date.isoformat(), "precision": rec.precision,
                    "days_left": left, "bucket": next(d for d in EOS_ALERT_DAYS if left <= d),
                    "source_url": rec.evidence_url})
    return sorted(out, key=lambda r: (r["end_date"], r["product"], r["branch"]))


def view(session: Session, today: date) -> dict:
    lifecycle_rows = lh.search(session, lh.LifecycleQuery(status="all"), today=today)
    eos_pending = sum(1 for r in lifecycle_rows if r.get("approval") == "pending")
    ver_items = vr.admin_view(session, today)
    ver_pending = sum(1 for it in ver_items for r in it["rows"] if r["approval"] == "pending")
    week_ago = datetime.combine(today - timedelta(days=7), time(0), timezone.utc)
    new_releases = session.scalar(select(func.count(ProductVersion.id)).where(
        ProductVersion.channel == "stable", ProductVersion.release_at >= week_ago)) or 0
    runs = sorted(lh.recent_runs(session, 10) + [vr.run_view(r) for r in session.scalars(
        select(JobRun).order_by(JobRun.started_at.desc()).limit(10))], key=lambda r: r["started_at"] or "", reverse=True)[:8]
    failed_sources = sorted({p for r in runs[:4] for p, v in r["products"].items() if not v["ok"]})
    eos = upcoming_eos(session, today)
    tracked = session.scalar(select(func.count(func.distinct(ProductVersion.product_id)))) or 0
    tracked_eos = session.scalar(select(func.count(func.distinct(LifecycleRecord.product_id)))) or 0
    sec_sum = sec.summary(session, datetime.now(timezone.utc) - timedelta(days=7))
    return {
        "metrics": {"security_pending": sec_sum["pending"], "security_urgent_new": len(sec_sum["new_urgent"]),"tracked_products": max(tracked, tracked_eos), "new_releases_7d": new_releases,
                    "pending_approval": eos_pending + ver_pending, "eos_within_90d": sum(1 for e in eos if e["days_left"] <= 90)},
        "pending": {"lifecycle": eos_pending, "versions": ver_pending, "security": sec_sum["pending"],
                    "compatibility": sum(1 for r in ksp.matrix(session, published_only=False, limit=8)["releases"]
                                         if r["approval"] == "pending")},
        "upcoming_eos": eos, "recent_runs": runs, "failed_sources": failed_sources,
        "security": sec.summary(session, datetime.now(timezone.utc) - timedelta(days=7)),
        "security_watch": sec.watch_state(session),
        "stale_jobs": ops.stale(session),
        "notifications": notify.unread(session),
    }
