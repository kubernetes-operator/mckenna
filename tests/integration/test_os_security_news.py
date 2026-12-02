"""OS security notices (Ubuntu ESM / Rocky / RHEL) and tech news top 3. FIXTURE responses only."""
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from makenna.lifecycle.official import Fetched
from makenna.news import hn
from makenna.security import os_sources as oss
from tests.integration.test_security import H, collect, env  # noqa: F401  (fixture)

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "os"
AT = datetime(2099, 3, 7, tzinfo=timezone.utc)


def f(name):
    return Fetched("u", "u", 200, "application/json", (FIX / name).read_bytes(), AT)


def test_os_parsers_extended_support_and_no_guessing():
    u = oss.parse_usn(f("usn.json"))
    assert [x["advisory_id"] for x in u] == ["USN-99001-1"]
    pk = {a["package"]: a["patched"] for a in u[0]["affected"]}
    assert pk["Ubuntu trusty (Ubuntu Pro/ESM)"] == "1.0-1ubuntu0.1~esm1" and "Ubuntu noble" in pk  # ESM included
    assert u[0]["severity"] is None and u[0]["source_url"] == "https://ubuntu.com/security/notices/USN-99001-1"
    r = oss.parse_rocky(f("rocky.json"))
    assert [x["advisory_id"] for x in r] == ["RLSA-2099:1001"] and r[0]["severity"] == "high" and r[0]["cvss_score"] == 9.8
    assert [a["package"] for a in r[0]["affected"]] == ["Rocky Linux 8", "Rocky Linux 9"]
    h = oss.parse_rhel(f("rhel.json"))
    assert [x["advisory_id"] for x in h] == ["RHSA-2099:2001"]  # non-RHEL (no el dist tag) skipped
    assert [a["package"] for a in h[0]["affected"]] == ["RHEL 7.9", "RHEL 9.4"] and h[0]["severity"] == "critical"


def test_os_notices_collected_with_priorities(env):
    c, engine, feeds = env
    app = c.app
    app.state.security_fetch = {**app.state.security_fetch}
    from makenna.security import advisories as sa
    with Session(engine) as s:
        run = sa.collect(s, fetch_k8s=feeds.k8s, fetch_gh=feeds.gh, fetch_kev_=feeds.kev,
                         projects=["ubuntu", "rocky", "rhel"], triggered_by="t", idempotency_key="os-000001",
                         fetch_os={"ubuntu": lambda u: f("usn.json"), "rocky": lambda u: f("rocky.json"),
                                   "rhel": lambda u: f("rhel.json")})
        s.commit()
        assert run.status == "succeeded" and run.summary["added"] == 3
    items = {x["advisory_id"]: x for x in c.get("/api/v1/admin/security", headers=H["admin"]).json()["items"]}
    assert items["RHSA-2099:2001"]["priority"] == "P1"
    assert items["RLSA-2099:1001"]["priority"] == "P0" and items["RLSA-2099:1001"]["kev"]  # CVE on CISA KEV
    assert items["USN-99001-1"]["priority"] == "pending"  # no vendor severity -> 미확인 (no guessing)


def test_news_top3_infra_only(env):
    c, engine, _ = env
    with Session(engine) as s:
        run = hn.collect(s, fetch_=lambda u: f("hn.json"), triggered_by="t", idempotency_key="news-000001",
                         now=datetime.fromtimestamp(4076000000 + 3600, timezone.utc))
        s.commit()
        assert run.status == "succeeded" and run.summary["added"] == 4  # recipes filtered out
        top = hn.top(s, datetime.fromtimestamp(4076000000 - 10, timezone.utc), datetime.fromtimestamp(4076000000 + 10, timezone.utc))
        assert [t.title for t in top] == ["FIXTURE Linux kernel bug found", "FIXTURE Kubernetes outage writeup", "FIXTURE GPU cluster tips"]
        assert top[1].url is None and top[1].discussion_url.startswith("https://news.ycombinator.com/item?id=")  # http dropped
    assert "hn.algolia.com" in hn.search_url(datetime(2099, 1, 1, tzinfo=timezone.utc))


import os  # noqa: E402

import pytest  # noqa: E402


@pytest.mark.skipif(os.environ.get("MAKENNA_LIVE_SOURCES") != "1", reason="live check is opt-in (MAKENNA_LIVE_SOURCES=1)")
@pytest.mark.parametrize("slug", list(oss.OS_SOURCES))
def test_live_os_sources(slug):
    assert oss.PARSERS[slug](oss.fetch(slug)(oss.URLS[slug]))


@pytest.mark.skipif(os.environ.get("MAKENNA_LIVE_SOURCES") != "1", reason="live check is opt-in (MAKENNA_LIVE_SOURCES=1)")
def test_live_news():
    hn.parse(hn.fetch(hn.search_url(datetime.now(timezone.utc))))
