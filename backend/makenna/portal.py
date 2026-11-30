"""공개 홈 (F11): numbers and lists computed from PUBLISHED (approved) data only."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from .lifecycle import history as lh
from .reports import studio as rs
from .security import advisories as sec
from .versions import releases as vr


def home(session, today: date) -> dict:
    versions = vr.public_view(session, today)
    week_ago = datetime.combine(today - timedelta(days=7), time(0), timezone.utc)
    recent = []
    for it in versions:
        for r in it["rows"]:
            rel = sec._dt(r.get("released_at"))
            if r["channel"] == "stable" and rel and rel >= week_ago:
                recent.append({"product": it["product"], "version": r["version"], "released_at": r["released_at"],
                               "source_url": r["source_url"]})
    advisories = sec.public_list(session)
    urgent = [a for a in advisories if a["priority"] in ("P0", "P1")]
    eos = [r for r in lh.search(session, lh.LifecycleQuery(status="active", published_only=True), today=today)
           if (date.fromisoformat(r["end_date"]) - today).days <= 90]
    tracked = {it["product_slug"] for it in versions} | {r["product_slug"] for r in
                                                         lh.search(session, lh.LifecycleQuery(status="all", published_only=True), today=today)}
    weekly = rs.public_list(session, "weekly")
    return {
        "metrics": {"tracked_products": len(tracked), "version_changes_7d": len(recent), "urgent_advisories": len(urgent),
                    "eos_within_90d": len(eos)},
        "latest_issue": weekly[0] if weekly else None,
        "security_watch": [{k: a[k] for k in ("advisory_id", "title", "priority", "product_slug", "source_url")} for a in urgent[:3]],
        "recent_versions": sorted(recent, key=lambda r: r["released_at"] or "", reverse=True)[:8],
    }
