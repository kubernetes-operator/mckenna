"""운영 상태: last collection per job, staleness (정기 수집 지연), Prometheus metrics (cluster-internal)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db.models import Advisory, JobRun, LifecycleBackfillRun, ProductVersion
from .security import advisories as sec

JOBS = ("eos", "versions", "security", "kubespray")
STALE_AFTER = timedelta(hours=36)  # daily 06:00 schedule + slack


def _aware(d: datetime | None) -> datetime | None:
    return None if d is None else (d if d.tzinfo else d.replace(tzinfo=timezone.utc))


def job_state(session: Session) -> dict[str, dict]:
    out: dict[str, dict] = {j: {"last_status": None, "last_run": None, "last_success": None} for j in JOBS}
    eos = list(session.scalars(select(LifecycleBackfillRun).order_by(LifecycleBackfillRun.started_at.desc()).limit(50)))
    runs = [("eos", r.status, _aware(r.started_at), _aware(r.finished_at)) for r in eos]
    runs += [(r.job_type, r.status, _aware(r.started_at), _aware(r.finished_at))
             for r in session.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(200))]
    for job, status, started, finished in sorted(runs, key=lambda x: x[2] or datetime.min.replace(tzinfo=timezone.utc), reverse=True):
        if job not in out:
            continue
        st = out[job]
        if st["last_run"] is None:
            st["last_run"], st["last_status"] = started, status
        if st["last_success"] is None and status == "succeeded":
            st["last_success"] = finished or started
    return out


def stale(session: Session, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    out = []
    for job, st in job_state(session).items():
        if st["last_run"] is None:
            continue  # never collected: not "late", just not started
        if st["last_success"] is None or now - st["last_success"] > STALE_AFTER:
            out.append({"job": job, "last_success": st["last_success"].isoformat() if st["last_success"] else None,
                        "last_status": st["last_status"]})
    return out


def metrics(session: Session) -> str:
    lines = ["# HELP makenna_job_last_success_timestamp_seconds Last successful collection per job (unix time).",
             "# TYPE makenna_job_last_success_timestamp_seconds gauge"]
    state = job_state(session)
    for job, st in state.items():
        if st["last_success"]:
            lines.append(f'makenna_job_last_success_timestamp_seconds{{job="{job}"}} {st["last_success"].timestamp():.0f}')
    lines += ["# HELP makenna_job_last_run_failed 1 if the latest run of the job did not fully succeed.",
              "# TYPE makenna_job_last_run_failed gauge"]
    for job, st in state.items():
        if st["last_status"]:
            lines.append(f'makenna_job_last_run_failed{{job="{job}"}} {0 if st["last_status"] == "succeeded" else 1}')
    lines += ["# HELP makenna_pending_approvals Items waiting for admin approval.", "# TYPE makenna_pending_approvals gauge"]
    pv = session.scalar(select(func.count(ProductVersion.id)).where(ProductVersion.approved_at.is_(None))) or 0
    pa = session.scalar(select(func.count(Advisory.id)).where(Advisory.approved_at.is_(None))) or 0
    lines += [f'makenna_pending_approvals{{kind="versions"}} {pv}', f'makenna_pending_approvals{{kind="security"}} {pa}']
    lines += ["# HELP makenna_advisories Advisories by priority.", "# TYPE makenna_advisories gauge"]
    for pri, n in session.execute(select(Advisory.priority, func.count(Advisory.id)).group_by(Advisory.priority)):
        lines.append(f'makenna_advisories{{priority="{pri}"}} {n}')
    lines += ["# HELP makenna_security_watch_enabled 1 if 보안 감시 is on.", "# TYPE makenna_security_watch_enabled gauge",
              f"makenna_security_watch_enabled {1 if sec.watch_state(session)['enabled'] else 0}"]
    return "\n".join(lines) + "\n"
