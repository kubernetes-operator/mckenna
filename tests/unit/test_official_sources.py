"""Official lifecycle source parsers + fetch safety. Synthetic FIXTURE pages (fictional values)."""
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest

from makenna.branding import FileObjectStore
from makenna.lifecycle import official as o

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "official"
AT = datetime(2050, 1, 1, tzinfo=timezone.utc)


def fetched(name, url):
    return o.Fetched(url, url, 200, "text/html", (FIX / name).read_bytes(), AT)


def by(obs):
    return {(x.branch, x.phase, x.edition): x for x in obs}


def test_kubernetes():
    obs = o.parse_kubernetes(fetched("kubernetes.html", o.K8S_URL))
    m = by(obs)
    assert set(m) == {("9.99", "eol", None), ("9.98", "eol", None), ("9.97", "eol", None), ("9.96", "eol", None)}
    assert m[("9.99", "eol", None)].end_date == date(2099, 10, 28) and m[("9.99", "eol", None)].date_kind == "planned"
    assert m[("9.97", "eol", None)].date_kind == "actual" and "final patch 9.97.13" in m[("9.97", "eol", None)].support_conditions
    for x in obs:
        x.validate()
        assert x.provenance == "official" and x.evidence_url == o.K8S_URL and x.verified_at == AT


def test_ubuntu_month_precision_and_not_applicable():
    m = by(o.parse_ubuntu(fetched("ubuntu.html", o.UBUNTU_URL)))
    assert set(m) == {("99.10", "general", None), ("98.04", "general", None),
                      ("98.04", "extended", "Ubuntu Pro (ESM)"), ("98.04", "extended", "Legacy add-on")}
    std = m[("98.04", "general", None)]
    assert std.end_date == date(2000, 2, 29) and std.precision == "month"  # leap-year month end
    assert std.support_conditions == "Standard security maintenance (LTS); With Ubuntu Pro"
    assert m[("99.10", "general", None)].end_date == date(2099, 7, 31)


def test_rhel_skips_ga_ongoing_and_unknown_phases():
    m = by(o.parse_rhel(fetched("rhel.json", o.RHEL_URL)))
    assert set(m) == {("99", "general", None), ("99", "security", None), ("99", "extended", "ELS add-on"),
                      ("98", "general", None)}
    assert m[("99", "security", None)].end_date == date(2099, 5, 31)


def test_rocky():
    m = by(o.parse_rocky(fetched("rocky.html", o.ROCKY_URL)))
    assert m[("98", "general", None)].end_date == date(2001, 5, 31)
    assert m[("99", "eol", None)].end_date == date(2099, 12, 31) and len(m) == 4


def test_windows_converts_utc_to_vendor_timezone():
    m = by(o.parse_windows(fetched("windows.html", o.WINDOWS_URL.format(v="2099-r2"))))
    assert set(m) == {("2099 R2", "general", None), ("2099 R2", "extended", None)}
    # "10/14/2000 6:59:59 AM" UTC == 2000-10-13 23:59:59 in America/Los_Angeles (the published date)
    assert m[("2099 R2", "general", None)].end_date == date(2000, 10, 13)
    assert m[("2099 R2", "extended", None)].end_date == date(2099, 10, 14)


@pytest.mark.parametrize("parser, name, old, new", [
    (o.parse_kubernetes, "kubernetes.html", "End Of Life Date", "EOL"),
    (o.parse_ubuntu, "ubuntu.html", "release-cycle-table", "other-table"),
    (o.parse_rocky, "rocky.html", "Active Support Ends", "Active Support"),
    (o.parse_windows, "windows.html", "Mainstream End Date", "Mainstream"),
    (o.parse_rhel, "rhel.json", '"data"', '"items"'),
    (o.parse_kubernetes, "kubernetes.html", "datetime=2001-10-27", "datetime=soon"),
])
def test_structure_change_is_an_error_not_silence(parser, name, old, new):
    body = (FIX / name).read_text().replace(old, new).encode()
    with pytest.raises(o.SourceFormatError):
        parser(o.Fetched("https://kubernetes.io/x", "https://kubernetes.io/x", 200, "", body, AT))


def test_month_end():
    assert o.month_end("May 2029") == date(2029, 5, 31)
    assert o.month_end("Not applicable") is None and o.month_end("Mayo 2029") is None


@pytest.mark.parametrize("url", ["http://kubernetes.io/releases/", "https://evil.example/releases/",
                                 "https://kubernetes.io:8443/", "https://user@kubernetes.io/",
                                 "https://kubernetes.io.evil.example/", "file:///etc/passwd"])
def test_check_url_rejects(url):
    with pytest.raises(o.SourceError):
        o.check_url(url)


REAL_CLIENT = httpx.Client


def _mock_client(monkeypatch, handler):
    monkeypatch.setattr(httpx, "Client", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))


def test_fetch_follows_allowed_redirect_only(monkeypatch):
    def handler(req):
        if req.url.path == "/a":
            return httpx.Response(301, headers={"location": "https://kubernetes.io/b"})
        if req.url.path == "/b":
            return httpx.Response(302, headers={"location": "https://169.254.169.254/latest"})
        return httpx.Response(200, content=b"ok")
    _mock_client(monkeypatch, handler)
    with pytest.raises(o.SourceError, match="not allowed"):
        o.fetch_official("https://kubernetes.io/a")
    f = o.fetch_official("https://kubernetes.io/c")
    assert f.body == b"ok" and f.final_url == "https://kubernetes.io/c"


def test_fetch_limits(monkeypatch):
    _mock_client(monkeypatch, lambda req: httpx.Response(200, content=b"x" * (o.MAX_BYTES + 1)))
    with pytest.raises(o.SourceError, match="too large"):
        o.fetch_official("https://kubernetes.io/")
    _mock_client(monkeypatch, lambda req: httpx.Response(503))
    with pytest.raises(o.SourceError, match="HTTP 503"):
        o.fetch_official("https://kubernetes.io/")
    _mock_client(monkeypatch, lambda req: httpx.Response(301, headers={"location": req.url.path + "x"}))
    with pytest.raises(o.SourceError, match="redirects"):
        o.fetch_official("https://kubernetes.io/")


def test_parse_enabled():
    assert o.parse_enabled("") == [] and o.parse_enabled("none") == []
    assert o.parse_enabled("all") == ["kubernetes", "rocky"]  # terms-cleared only
    assert o.parse_enabled("Ubuntu, rhel") == ["ubuntu", "rhel"]
    with pytest.raises(ValueError):
        o.parse_enabled("ubuntu,debian")


def test_file_object_store(tmp_path):
    st = FileObjectStore(str(tmp_path / "obj"))
    st.put("snapshots/lifecycle/abc", b"data", "text/html")
    assert st.get("snapshots/lifecycle/abc") == b"data"
    for bad in ("../x", "a/../../x", "/etc/passwd", "a//b", ".hidden", ""):
        with pytest.raises(ValueError):
            st.put(bad, b"x", "text/plain")
