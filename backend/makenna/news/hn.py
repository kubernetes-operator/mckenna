"""기술 뉴스 top 3 (user decision 2026-12-02) — topic discovery only, never evidence for a fact (docs/04).

Source: Hacker News search API (hn.algolia.com, public, read-only). Stories of the last 7 days with at least
30 points whose TITLE matches infrastructure keywords; ranked by points (the community ranking). The weekly
draft shows the top 3 with the article link and the discussion link; editors decide whether to use them.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import JobRun, NewsItem, utcnow
from ..lifecycle import official as lo

HOST = "hn.algolia.com"
TOP_N = 3
KEYWORDS = re.compile(
    r"\b(kubernetes|k8s|containers?|docker|podman|linux|kernel|cloud|aws|azure|gcp|openstack|gpu|nvidia|cuda|cve|"
    r"vulnerabilit\w*|exploit\w*|security|outage|incident|devops|sre|terraform|ansible|postgres\w*|database|ubuntu|"
    r"red hat|rhel|rocky linux|windows server|etcd|helm|cilium|calico|envoy|infrastructure|datacenter|data center|"
    r"observability|prometheus|grafana)\b", re.IGNORECASE)


def search_url(now: datetime) -> str:
    since = int((now - timedelta(days=7)).timestamp())
    return f"https://{HOST}/api/v1/search?" + urlencode(
        {"tags": "story", "numericFilters": f"created_at_i>{since},points>30", "hitsPerPage": 200})


def fetch(url: str) -> lo.Fetched:
    return lo.fetch_official(url, allowed=frozenset({HOST}), headers={"Accept": "application/json"})


def parse(f: lo.Fetched) -> list[dict]:
    try:
        hits = json.loads(f.body)["hits"]
    except (ValueError, KeyError, TypeError) as e:
        raise lo.SourceFormatError("hn: unexpected JSON") from e
    out = []
    for h in hits:
        title, oid = str(h.get("title") or ""), str(h.get("objectID") or "")
        if not oid.isdigit() or not KEYWORDS.search(title):
            continue
        url = h.get("url") if isinstance(h.get("url"), str) and urlsplit(h["url"]).scheme == "https" else None
        out.append({"external_id": oid, "title": title[:300], "url": url,
                    "discussion_url": f"https://news.ycombinator.com/item?id={oid}",
                    "points": int(h.get("points") or 0), "comments": int(h.get("num_comments") or 0),
                    "published_at": datetime.fromtimestamp(int(h.get("created_at_i") or 0), timezone.utc)})
    return sorted(out, key=lambda x: -x["points"])


def collect(session: Session, *, fetch_=fetch, trigger: str = "manual", triggered_by: str, idempotency_key: str,
            now: datetime | None = None) -> JobRun:
    existing = session.scalar(select(JobRun).where(JobRun.idempotency_key == idempotency_key))
    if existing is not None:
        return existing
    now = now or datetime.now(timezone.utc)
    run = JobRun(job_type="news", trigger=trigger, triggered_by=triggered_by[:64], idempotency_key=idempotency_key,
                 status="running", summary={})
    session.add(run)
    session.flush()
    try:
        items = parse(fetch_(search_url(now)))[:20]
        added = 0
        for it in items:
            cur = session.scalar(select(NewsItem).where(NewsItem.source == "hn", NewsItem.external_id == it["external_id"]))
            if cur is None:
                session.add(NewsItem(source="hn", **it))
                added += 1
            else:
                cur.points, cur.comments, cur.collected_at = it["points"], it["comments"], utcnow()
        run.summary = {"products": {"hacker-news": {"ok": True, "added": added, "unchanged": len(items) - added}},
                       "added": added, "unchanged": len(items) - added}
        run.status = "succeeded"
    except lo.SourceError as exc:
        run.summary = {"products": {"hacker-news": {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                                                    "added": 0}}, "added": 0}
        run.status = "failed"
    run.finished_at = utcnow()
    session.flush()
    return run


def top(session: Session, start: datetime, end: datetime, n: int = TOP_N) -> list[NewsItem]:
    q = select(NewsItem).where(NewsItem.published_at >= start, NewsItem.published_at < end) \
        .order_by(NewsItem.points.desc()).limit(n)
    return list(session.scalars(q))
