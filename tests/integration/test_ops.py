"""Phase 7: staleness warning and Prometheus metrics."""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from makenna import ops
from makenna.db.models import JobRun
from tests.integration.test_sources_dashboard import ADMIN, c  # noqa: F401  (fixture)


def add_run(engine, job, status, hours_ago, key):
    t = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    with Session(engine) as s:
        s.add(JobRun(job_type=job, trigger="scheduled", triggered_by="scheduler", idempotency_key=key, status=status,
                     summary={}, started_at=t, finished_at=t))
        s.commit()


def test_stale_jobs_and_metrics(c):
    add_run(c.engine, "versions", "succeeded", 48, "k1")   # old success -> stale
    add_run(c.engine, "security", "succeeded", 50, "k2")
    add_run(c.engine, "security", "succeeded", 2, "k3")    # recent success -> fine
    add_run(c.engine, "kubespray", "failed", 1, "k4")      # never succeeded -> stale
    d = c.get("/api/v1/admin/dashboard", headers=ADMIN).json()
    assert {x["job"] for x in d["stale_jobs"]} == {"versions", "kubespray"}  # eos never ran: not listed
    m = c.get("/metrics")
    assert m.status_code == 200 and m.headers["content-type"].startswith("text/plain")
    t = m.text
    assert 'makenna_job_last_success_timestamp_seconds{job="security"}' in t
    assert 'makenna_job_last_run_failed{job="kubespray"} 1' in t and 'makenna_job_last_run_failed{job="security"} 0' in t
    assert "makenna_security_watch_enabled 0" in t
    assert "password" not in t.lower() and "secret" not in t.lower()
    # the web proxy only forwards /api/* -> /metrics is not reachable from the public site (next.config rewrites)
    assert "/api/:path*" in open("frontend/next.config.mjs").read()


def test_stale_threshold():
    assert ops.STALE_AFTER == timedelta(hours=36)
