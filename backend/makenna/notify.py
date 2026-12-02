"""In-app notifications (F01 weekly draft, F02 urgent security, collection failures).

Shown on the admin dashboard until someone marks them read. Deduplicated by key, so a watch tick
every 15 minutes never repeats the same alert. Mail alerts follow once a real MTA is approved.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db.models import Advisory, JobRun, Notification, utcnow


def add(session: Session, *, kind: str, level: str, title: str, link: str | None, dedupe_key: str) -> bool:
    if session.scalar(select(Notification).where(Notification.dedupe_key == dedupe_key)) is not None:
        return False
    session.add(Notification(kind=kind, level=level, title=title[:300], link=link, dedupe_key=dedupe_key[:128]))
    session.flush()
    return True


def from_security_run(session: Session, run: JobRun) -> int:
    """New or escalated P0/P1 advisories seen by this run -> one alert each (approve first, then report)."""
    since = run.started_at if run.started_at.tzinfo else run.started_at.replace(tzinfo=timezone.utc)
    n = 0
    for a in session.scalars(select(Advisory).where(Advisory.priority.in_(("P0", "P1")))):
        seen = a.revised_at or a.first_seen_at
        seen = seen if seen is None or seen.tzinfo else seen.replace(tzinfo=timezone.utc)
        if seen is None or seen < since - timedelta(seconds=1):
            continue
        what = "신규" if a.revised_at is None else "변경"
        n += add(session, kind="security_urgent", level="urgent",
                 title=f"{a.priority} 보안 권고 {what}: {a.advisory_id} {a.title} — 확인·승인 후 보안 리포트 생성",
                 link=f"/admin/security?q={a.advisory_id}", dedupe_key=f"sec:{a.issuer}:{a.advisory_id}:{a.content_hash}")
    return n


def from_failed_run(session: Session, job: str, status: str, key: str) -> bool:
    if status == "succeeded":
        return False
    return add(session, kind="collection_failed", level="warn", title=f"{job} 수집 결과: {status} — 작업 관리에서 원인 확인",
               link="/admin/jobs", dedupe_key=f"fail:{key}")


def unread(session: Session, limit: int = 20) -> list[dict]:
    rows = session.scalars(select(Notification).where(Notification.read_at.is_(None))
                           .order_by(Notification.created_at.desc()).limit(limit))
    order = {"urgent": 0, "warn": 1, "info": 2}
    out = [{"id": str(n.id), "kind": n.kind, "level": n.level, "title": n.title, "link": n.link,
            "created_at": n.created_at.isoformat()} for n in rows]
    return sorted(out, key=lambda x: (order.get(x["level"], 3), x["created_at"]), reverse=False)


def mark_read(session: Session, ids, actor: str) -> int:
    n = 0
    for nid in ids:
        x = session.get(Notification, nid)
        if x is not None and x.read_at is None:
            x.read_at, x.read_by = utcnow(), actor
            n += 1
    session.flush()
    return n
