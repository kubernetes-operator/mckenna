"""Periodic collection entry point (k8s CronJob / host cron): every enabled collector in one run.

    PYTHONPATH=backend python -m makenna.collect [--jobs eos,versions] [--triggered-by scheduler]

Each collector records its own run (작업 관리 > 수집 이력). Exit code 1 if any collector failed.
"""
from __future__ import annotations

import argparse
import json
import uuid
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from .branding import FileObjectStore, InMemoryObjectStore
from .config import Settings
from .lifecycle import official as lo
from .lifecycle.history import run_backfill
from . import notify
from .compat import kubespray as ksp
from .reports import studio as rs
from .security import advisories as sec
from .versions import releases as vr

JOBS = ("eos", "versions", "security", "kubespray", "news")


def weekly_draft(session: Session, today: date) -> str:
    """Create this ISO week's weekly draft once (idempotent). Facts = approved data only; a person edits,
    approves and publishes it (auto publish stays OFF)."""
    from sqlalchemy import select
    from .db.models import Report
    iso = today.isocalendar()
    key = f"weekly-{iso.year}-w{iso.week:02d}"
    if session.scalar(select(Report).where(Report.issue_key == key)) is not None:
        return "exists"
    rep = rs.create(session, "weekly", actor="scheduler", today=today, chrome=rs.chromium())
    notify.add(session, kind="weekly_draft", level="info", title=f"{key} 주간 초안이 만들어졌습니다 — 토픽·100자평 작성 후 승인·발행",
               link="/admin/report-studio", dedupe_key=f"weekly:{key}")
    return rep.issue_key


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m makenna.collect")
    ap.add_argument("--jobs", default=",".join(JOBS), help="comma list of: " + ", ".join(JOBS))
    ap.add_argument("--triggered-by", default="cli", choices=("cli", lo.SCHEDULER))
    ap.add_argument("--weekly-draft", action="store_true",
                    help="F01: after collecting, create this week's weekly draft (draft only; never published automatically)")
    ap.add_argument("--watch", action="store_true",
                    help="security watch tick (15-min CronJob): run only when 보안 감시 is ON in 작업 관리")
    a = ap.parse_args()
    jobs = [j.strip() for j in a.jobs.split(",") if j.strip()]
    bad = [j for j in jobs if j not in JOBS]
    if bad:
        ap.error(f"unknown job(s): {', '.join(bad)}")
    settings = Settings.from_env()
    engine = create_engine(settings.database_url)
    trigger = "scheduled" if a.triggered_by == lo.SCHEDULER else "cli"
    if a.watch:
        with Session(engine) as s:
            if not sec.watch_state(s)["enabled"]:
                print(json.dumps({"security_watch": "off"}))
                return 0
        jobs = ["security"]
    results, ok = {}, True
    for job in jobs:
        with Session(engine) as s:
            key = f"{a.triggered_by}-{job}-{uuid.uuid4()}"
            if job == "eos":
                enabled = lo.parse_enabled(settings.lifecycle_sources)
                if not enabled:
                    results[job] = "skipped (MAKENNA_LIFECYCLE_SOURCES empty)"
                    continue
                store = FileObjectStore(settings.object_dir) if settings.object_dir else InMemoryObjectStore()
                # EOS targets = the enabled official EOS sources only (products added by version tracking have none)
                run = run_backfill(s, adapters=lo.build_adapters(s, enabled, store), products=enabled, today=date.today(),
                                   mode="incremental", triggered_by=a.triggered_by, idempotency_key=key,
                                   years=settings.eos_history_years)
                results[job] = {"status": run.status, "added": run.records_added, "revised": run.records_revised}
            elif job == "news":
                from .news import hn
                run = hn.collect(s, trigger=trigger, triggered_by=a.triggered_by, idempotency_key=key)
                results[job] = {"status": run.status, "added": run.summary.get("added", 0)}
            elif job == "kubespray":
                run = ksp.collect(s, trigger=trigger, triggered_by=a.triggered_by, idempotency_key=key)
                results[job] = {"status": run.status, "added": run.summary.get("added", 0)}
            elif job == "security":
                run = sec.collect(s, trigger=trigger, triggered_by=a.triggered_by, idempotency_key=key)
                results[job] = {"status": run.status, "added": run.summary.get("added", 0),
                                "revised": run.summary.get("revised", 0)}
            else:
                run = vr.collect(s, trigger=trigger, triggered_by=a.triggered_by, idempotency_key=key)
                results[job] = {"status": run.status, "added": run.summary.get("added", 0)}
            if job == "security":
                notify.from_security_run(s, run)  # F02: new / escalated P0-P1 -> dashboard alert
            notify.from_failed_run(s, job, run.status, key)
            s.commit()
            ok = ok and run.status == "succeeded"
    if a.weekly_draft:
        with Session(engine) as s:
            results["weekly_draft"] = weekly_draft(s, date.today())
            s.commit()
    print(json.dumps(results, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
