"""Official EOS/lifecycle source adapters (user decision 2026-11-29: each OS's and Kubernetes'
official pages).

| product        | official source (fetched URL = evidence URL)                                  | precision |
|----------------|--------------------------------------------------------------------------------|-----------|
| kubernetes     | https://kubernetes.io/releases/                                                | day       |
| ubuntu         | https://ubuntu.com/about/release-cycle                                         | month     |
| rhel           | https://access.redhat.com/product-life-cycles/api/v1/products?name=...         | day       |
| rocky          | https://docs.rockylinux.org/releases/                                          | day       |
| windows-server | https://learn.microsoft.com/en-us/lifecycle/products/windows-server-<version>  | day       |

Rules (AGENTS.md, docs/08):
- Only dates printed by the official source are recorded (provenance=official). Nothing is
  calculated or guessed; a missing/unparseable value is skipped and reported as a gap.
- Fetched content is untrusted data: https only, host allowlist (also for redirects), size and
  time limits, no retries in a loop. Parsers raise SourceFormatError when the expected
  structure is missing, so a changed page shows up as "source failed", never as success.
- Every fetch is kept as a SourceSnapshot (sha256, retrieval time, raw body in the object
  store) and linked from the records (evidence_id). verified_at = retrieval time.
- Month-precision dates (Ubuntu "May 2029") are stored as the last day of that month with
  precision="month"; the UI shows YYYY-MM.
"""
from __future__ import annotations

import calendar
import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from typing import Callable, Iterable
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Product, Source, SourceSnapshot
from .history import Observation

PARSER_VERSION = "official-1"
USER_AGENT = "makenna-lifecycle-collector/0.3"
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT = 20.0
MAX_REDIRECTS = 3

K8S_URL = "https://kubernetes.io/releases/"
UBUNTU_URL = "https://ubuntu.com/about/release-cycle"
RHEL_URL = "https://access.redhat.com/product-life-cycles/api/v1/products?name=Red%20Hat%20Enterprise%20Linux"
ROCKY_URL = "https://docs.rockylinux.org/releases/"
WINDOWS_URL = "https://learn.microsoft.com/en-us/lifecycle/products/windows-server-{v}"
# LTSC releases whose support ended or ends within/after the default 5-year window
WINDOWS_VERSIONS = ("2012", "2012-r2", "2016", "2019", "2022", "2025")

ALLOWED_HOSTS = frozenset({"kubernetes.io", "ubuntu.com", "access.redhat.com", "docs.rockylinux.org",
                           "learn.microsoft.com"})


@dataclass(frozen=True)
class ProductInfo:
    slug: str
    name: str
    category: str
    terms: str  # summary of the site's terms of use (reviewed 2026-11-29, see docs/13)
    terms_url: str
    open_license: bool  # content under an open license -> raw page copy may be kept as evidence


CATALOG = {
    "kubernetes": ProductInfo("kubernetes", "Kubernetes", "platform", "CC BY 4.0 (LF Projects terms of use)",
                              "https://lfprojects.org/policies/terms-of-use/", True),
    "ubuntu": ProductInfo("ubuntu", "Ubuntu", "os",
                          "Canonical terms: download/print for personal, education and non-commercial use only",
                          "https://ubuntu.com/legal/terms", False),
    "rhel": ProductInfo("rhel", "Red Hat Enterprise Linux", "os",
                        "Red Hat terms of use 4(e): no robot, spider or site/search retrieval application",
                        "https://www.redhat.com/en/about/terms-use", False),
    "rocky": ProductInfo("rocky", "Rocky Linux", "os", "CC BY-SA 4.0 (rocky-linux/documentation)",
                         "https://rockylinux.org/licensing", True),
    "windows-server": ProductInfo("windows-server", "Windows Server", "os",
                                  "Microsoft terms of use: personal and non-commercial use limitation",
                                  "https://learn.microsoft.com/en-us/legal/termsofuse", False),
}
# Terms review 2026-11-29: only these are enabled by `all`/defaults. The others need an explicit
# opt-in after the operator's legal review (MAKENNA_LIFECYCLE_SOURCES=kubernetes,rocky,ubuntu,...).
TERMS_CLEARED = ("kubernetes", "rocky")


class SourceError(Exception):
    """Fetch failed (network, status, size, disallowed redirect)."""


class SourceFormatError(SourceError):
    """The official page no longer has the structure the parser expects."""


# ---------------------------------------------------------------- fetch
@dataclass(frozen=True)
class Fetched:
    url: str
    final_url: str
    status: int
    content_type: str
    body: bytes
    retrieved_at: datetime

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.body).hexdigest()


def check_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS or parts.port not in (None, 443) \
            or parts.username or parts.password:
        raise SourceError(f"URL not allowed: {parts.scheme}://{parts.hostname}")


def fetch_official(url: str) -> Fetched:
    """GET an allowlisted official https URL. One attempt; redirects re-checked per hop."""
    import httpx

    check_url(url)
    current = url
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False,
                      headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/json"}) as client:
        for _ in range(MAX_REDIRECTS + 1):
            with client.stream("GET", current) as r:
                if r.status_code in (301, 302, 303, 307, 308):
                    nxt = urljoin(current, r.headers.get("location", ""))
                    check_url(nxt)
                    current = nxt
                    continue
                if r.status_code != 200:
                    raise SourceError(f"HTTP {r.status_code}")
                body = bytearray()
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise SourceError("response too large")
                return Fetched(url, current, r.status_code, r.headers.get("content-type", ""), bytes(body),
                               datetime.now(timezone.utc))
    raise SourceError("too many redirects")


# ---------------------------------------------------------------- tiny DOM
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: dict, parent: "Node | None"):
        self.tag, self.attrs, self.children, self.parent = tag, attrs, [], parent

    @property
    def classes(self) -> set[str]:
        return set((self.attrs.get("class") or "").split())

    def iter(self, tag: str | None = None):
        for c in self.children:
            if isinstance(c, Node):
                if tag is None or c.tag == tag:
                    yield c
                yield from c.iter(tag)

    def find(self, tag: str, cls: str | None = None) -> "Node | None":
        return next((n for n in self.iter(tag) if cls is None or cls in n.classes), None)

    def text(self) -> str:
        out: list[str] = []

        def walk(n: Node):
            for c in n.children:
                if isinstance(c, str):
                    out.append(c)
                elif c.tag == "br":
                    out.append(" ")
                elif c.tag not in ("script", "style"):
                    walk(c)
        walk(self)
        return re.sub(r"\s+", " ", "".join(out)).strip()


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        n = Node(tag, {k: (v or "") for k, v in attrs}, self.cur)
        self.cur.children.append(n)
        if tag not in _VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, {k: (v or "") for k, v in attrs}, self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.children.append(data)


def parse_html(body: bytes) -> Node:
    b = _Builder()
    b.feed(body.decode("utf-8", errors="replace"))
    b.close()
    return b.root


def _iso(s: str) -> date:
    try:
        return date.fromisoformat(s.strip()[:10])
    except ValueError as e:
        raise SourceFormatError(f"bad date {s[:20]!r}") from e


_MONTHS = {**{m: i for i, m in enumerate(calendar.month_abbr) if m},
           **{m: i for i, m in enumerate(calendar.month_name) if m}}


def month_end(text: str) -> date | None:
    """'May 2029' / 'May 2025 With Ubuntu Pro' -> 2029-05-31. None when no month-year."""
    m = re.match(r"^([A-Z][a-z]+) (\d{4})\b", text.strip())
    if not m or m.group(1) not in _MONTHS:
        return None
    y, mo = int(m.group(2)), _MONTHS[m.group(1)]
    return date(y, mo, calendar.monthrange(y, mo)[1])


def _kind(d: date, f: Fetched) -> str:
    return "actual" if d <= f.retrieved_at.date() else "planned"


def _obs(f: Fetched, product: str, branch: str, phase: str, d: date, *, precision: str = "day",
         edition: str | None = None, conditions: str | None = None) -> Observation:
    return Observation(product, branch, phase, d, "official", _kind(d, f), evidence_url=f.url,
                       verified_at=f.retrieved_at, precision=precision, edition=edition,
                       support_conditions=conditions)


# ---------------------------------------------------------------- parsers (pure: Fetched -> observations)
def parse_kubernetes(f: Fetched) -> list[Observation]:
    root = parse_html(f.body)
    out: dict[str, Observation] = {}
    # supported branches: <h3 id="release-v1-37">1.37</h3> ... <span class="release-eoldate"><time datetime=...>
    branch = None
    for n in root.iter():
        if n.tag == "h3" and n.attrs.get("id", "").startswith("release-v"):
            branch = n.text()
        elif n.tag == "span" and "release-eoldate" in n.classes and branch:
            t = n.find("time")
            if t is None or not re.fullmatch(r"\d+\.\d+", branch):
                raise SourceFormatError("kubernetes: unexpected release block")
            d = _iso(t.attrs.get("datetime", ""))
            out[branch] = _obs(f, "kubernetes", branch, "eol", d, conditions="End of Life (patch support end)")
            branch = None
    table = root.find("table", "release-eol-versions")
    if table is None:
        raise SourceFormatError("kubernetes: end-of-life table not found")
    head = [c.text() for c in table.iter("th")]
    if head[:3] != ["Minor Version", "Final Patch Release", "End Of Life Date"]:
        raise SourceFormatError("kubernetes: end-of-life table header changed")
    for tr in table.iter("tr"):
        tds = [c for c in tr.children if isinstance(c, Node) and c.tag == "td"]
        if len(tds) < 3:
            continue
        minor, final_patch = tds[0].text(), tds[1].text()
        t = tds[2].find("time")
        if not re.fullmatch(r"\d+\.\d+", minor) or t is None:
            raise SourceFormatError("kubernetes: unexpected end-of-life row")
        d = _iso(t.attrs.get("datetime", ""))
        out.setdefault(minor, _obs(f, "kubernetes", minor, "eol", d,
                                   conditions=f"End of Life (final patch {final_patch})"))
    if not out:
        raise SourceFormatError("kubernetes: no releases found")
    return list(out.values())


UBUNTU_COLUMNS = {  # header text -> (phase, edition)
    "Standard security maintenance": ("general", None),
    "Expanded security maintenance": ("extended", "Ubuntu Pro (ESM)"),
    "Legacy add on for security maintenance and support": ("extended", "Legacy add-on"),
}


def parse_ubuntu(f: Fetched) -> list[Observation]:
    root = parse_html(f.body)
    table = root.find("table", "release-cycle-table")
    if table is None:
        raise SourceFormatError("ubuntu: release-cycle table not found")
    header_rows = [tr for tr in table.iter("tr") if tr.find("th") is not None]
    if len(header_rows) < 2:
        raise SourceFormatError("ubuntu: header rows missing")
    heads = [c.text() for c in header_rows[1].children if isinstance(c, Node) and c.tag == "th"]
    cols = {i: UBUNTU_COLUMNS[h] for i, h in enumerate(heads) if h in UBUNTU_COLUMNS}
    if not heads or heads[0] != "Version" or "Standard security maintenance" not in heads:
        raise SourceFormatError("ubuntu: header changed")
    out = []
    for tr in table.iter("tr"):
        tds = [c for c in tr.children if isinstance(c, Node) and c.tag == "td"]
        if len(tds) != len(heads):
            continue
        label = next((s.text() for s in tds[0].iter("span") if "p-heading--5" in s.classes), "")
        m = re.fullmatch(r"(\d{2}\.\d{2})( LTS)?", label)
        if not m:
            raise SourceFormatError("ubuntu: unexpected version cell")
        for i, (phase, edition) in cols.items():
            cell = tds[i].text()
            d = month_end(cell)
            if d is None:  # "Not applicable" etc. -> nothing published, nothing recorded
                continue
            rest = re.sub(r"^\S+ \d{4}\s*", "", cell)  # e.g. "With Ubuntu Pro"
            cond = heads[i] + (" (LTS)" if m.group(2) else "") + (f"; {rest}" if rest else "")
            out.append(_obs(f, "ubuntu", m.group(1), phase, d, precision="month", edition=edition, conditions=cond))
    if not out:
        raise SourceFormatError("ubuntu: no releases found")
    return out


RHEL_PHASES = {  # vendor phase name -> (phase, edition)
    "Full support": ("general", None),
    "Maintenance support": ("security", None),
    "Extended life cycle support (ELS) add-on": ("extended", "ELS add-on"),
}


def parse_rhel(f: Fetched) -> list[Observation]:
    try:
        data = json.loads(f.body)
        products = data["data"]
    except (ValueError, KeyError, TypeError) as e:
        raise SourceFormatError("rhel: unexpected JSON") from e
    out = []
    for prod in products:
        if prod.get("name") != "Red Hat Enterprise Linux":
            continue
        for v in prod.get("versions", []):
            branch = str(v.get("name", ""))
            if not re.fullmatch(r"\d+", branch):
                continue
            for ph in v.get("phases", []):
                mapped = RHEL_PHASES.get(ph.get("name"))
                if not mapped or ph.get("end_date_format") != "date":
                    continue  # GA, "Extended life phase: Ongoing", non-date values: not an end date
                d = _iso(str(ph.get("end_date", "")))
                out.append(_obs(f, "rhel", branch, mapped[0], d, edition=mapped[1], conditions=ph["name"]))
    if not out:
        raise SourceFormatError("rhel: no versions found")
    return out


def parse_rocky(f: Fetched) -> list[Observation]:
    root = parse_html(f.body)
    for table in root.iter("table"):
        heads = [c.text() for c in table.iter("th")]
        if heads[:5] == ["Release", "Codename", "Release Date", "Active Support Ends", "End of Life"]:
            break
    else:
        raise SourceFormatError("rocky: release table not found")
    out = []
    for tr in table.iter("tr"):
        tds = [c.text() for c in tr.children if isinstance(c, Node) and c.tag == "td"]
        if len(tds) < 5:
            continue
        m = re.fullmatch(r"Rocky Linux (\d+)", tds[0])
        if not m:
            raise SourceFormatError("rocky: unexpected release cell")
        out.append(_obs(f, "rocky", m.group(1), "general", _iso(tds[3]), conditions="Active Support Ends"))
        out.append(_obs(f, "rocky", m.group(1), "eol", _iso(tds[4]), conditions="End of Life"))
    if not out:
        raise SourceFormatError("rocky: no releases found")
    return out


def _ms_date(node: Node) -> date:
    """<local-time timezone="America/Los_Angeles" datetime="10/14/2026 6:59:59 AM"> (UTC) -> local date."""
    lt = node.find("local-time")
    if lt is None:
        raise SourceFormatError("windows: date element missing")
    try:
        utc = datetime.strptime(lt.attrs["datetime"], "%m/%d/%Y %I:%M:%S %p").replace(tzinfo=timezone.utc)
        return utc.astimezone(ZoneInfo(lt.attrs.get("timezone") or "UTC")).date()
    except (KeyError, ValueError) as e:
        raise SourceFormatError("windows: bad date") from e


def parse_windows(f: Fetched) -> list[Observation]:
    root = parse_html(f.body)
    for table in root.iter("table"):
        heads = [c.text() for c in table.iter("th")]
        if heads[:4] == ["Listing", "Start Date", "Mainstream End Date", "Extended End Date"]:
            break
    else:
        raise SourceFormatError("windows: lifecycle table not found")
    out = []
    for tr in table.iter("tr"):
        tds = [c for c in tr.children if isinstance(c, Node) and c.tag == "td"]
        if len(tds) < 4:
            continue
        m = re.fullmatch(r"Windows Server (\d{4}(?: R2)?)", tds[0].text())
        if not m:
            continue  # other listings (e.g. add-ons) are not the LTSC release itself
        out.append(_obs(f, "windows-server", m.group(1), "general", _ms_date(tds[2]),
                        conditions="Mainstream End Date (Fixed Lifecycle Policy)"))
        out.append(_obs(f, "windows-server", m.group(1), "extended", _ms_date(tds[3]),
                        conditions="Extended End Date (Fixed Lifecycle Policy)"))
    if not out:
        raise SourceFormatError("windows: no release row found")
    return out


# What the official sources do not publish (checked 2026-11-29). Reported as gaps on every run so
# nobody mistakes "not listed" for "ended"; such branches stay Unknown until an official date exists.
KNOWN_GAPS = {
    "ubuntu": ["past interim (non-LTS) releases are not listed on the release-cycle page"],
    "windows-server": ["only LTSC releases are collected (Annual Channel / ESU not included)"],
}

SOURCES: dict[str, tuple[tuple[str, ...], Callable[[Fetched], list[Observation]]]] = {
    "kubernetes": ((K8S_URL,), parse_kubernetes),
    "ubuntu": ((UBUNTU_URL,), parse_ubuntu),
    "rhel": ((RHEL_URL,), parse_rhel),
    "rocky": ((ROCKY_URL,), parse_rocky),
    "windows-server": (tuple(WINDOWS_URL.format(v=v) for v in WINDOWS_VERSIONS), parse_windows),
}


# ---------------------------------------------------------------- adapters
def ensure_products(session: Session, slugs: Iterable[str]) -> None:
    """Create catalog products that do not exist yet (never changes existing rows)."""
    for slug in slugs:
        info = CATALOG[slug]
        if session.scalar(select(Product).where(Product.slug == slug)) is None:
            session.add(Product(slug=info.slug, name=info.name, category=info.category, enabled=True))
    session.flush()


def store_snapshot(session: Session, store, product_slug: str, f: Fetched) -> uuid.UUID:
    prod = session.scalar(select(Product).where(Product.slug == product_slug))
    src = session.scalar(select(Source).where(Source.url == f.url, Source.kind == "lifecycle"))
    if src is None:
        src = Source(product_id=prod.id if prod else None, kind="lifecycle", url=f.url, adapter=f"official:{product_slug}",
                     enabled=True, trust="official")
        session.add(src)
        session.flush()
    src.last_success = f.retrieved_at
    # Raw copies only for openly licensed pages; otherwise keep the sha256 + URL + time (re-fetchable).
    keep_raw = store is not None and CATALOG[product_slug].open_license
    key = f"snapshots/lifecycle/{f.sha256}"
    if keep_raw:
        store.put(key, f.body, f.content_type.split(";")[0] or "application/octet-stream")
    snap = SourceSnapshot(source_id=src.id, final_url=f.final_url, retrieved_at=f.retrieved_at, hash=f.sha256,
                          object_key=key if keep_raw else None, parser_version=PARSER_VERSION,
                          http_status=f.status)
    session.add(snap)
    session.flush()
    return snap.id


class OfficialAdapter:
    """One product's official source(s). Fetch -> snapshot -> parse -> observations.

    `prefetched` maps url -> Future so all pages download concurrently (the run takes about as
    long as the slowest page, not the sum); parsing and DB writes stay on the request thread.
    """

    def __init__(self, product: str, session: Session, store=None, fetch: Callable[[str], Fetched] = fetch_official,
                 prefetched: dict | None = None):
        self.product = product
        self.prefetched = prefetched or {}
        self.products = (product,)  # run_backfill only calls adapters for their own product
        self.name = f"official:{product}"
        self.urls, self.parser = SOURCES[product]
        self.known_gaps = KNOWN_GAPS.get(product, [])
        self.session, self.store, self.fetch = session, store, fetch

    def observations(self, product_slug: str, range_start: date, range_end: date) -> Iterable[Observation]:
        if product_slug != self.product:
            return []
        out = []
        for url in self.urls:
            fut = self.prefetched.get(url)
            f = fut.result() if fut is not None else self.fetch(url)
            snap_id = store_snapshot(self.session, self.store, self.product, f)
            for o in self.parser(f):
                out.append(Observation(**{**o.__dict__, "evidence_id": snap_id}))
        return out


def parse_enabled(raw: str) -> list[str]:
    """MAKENNA_LIFECYCLE_SOURCES: comma list of catalog slugs, 'all', or empty/none (off).

    'all' means all *terms-cleared* sources (TERMS_CLEARED); restricted ones must be listed by name.
    """
    raw = (raw or "").strip().lower()
    if raw in ("", "none", "off", "false"):
        return []
    if raw == "all":
        return list(TERMS_CLEARED)
    slugs = [s.strip() for s in raw.split(",") if s.strip()]
    unknown = [s for s in slugs if s not in CATALOG]
    if unknown:
        raise ValueError(f"unknown lifecycle source(s): {', '.join(unknown)}")
    return slugs


def build_adapters(session: Session, enabled: list[str], store=None,
                   fetch: Callable[[str], Fetched] = fetch_official,
                   selected: Iterable[str] = ()) -> list[OfficialAdapter]:
    """Adapters for the enabled official sources; pages for the selected products (all enabled
    when none selected) start downloading concurrently right away."""
    from concurrent.futures import ThreadPoolExecutor

    ensure_products(session, enabled)
    selected = set(selected) or set(enabled)
    urls = [u for p in enabled if p in selected for u in SOURCES[p][0]]
    futures = {}
    if urls:
        pool = ThreadPoolExecutor(max_workers=min(6, len(urls)), thread_name_prefix="lifecycle-fetch")
        futures = {u: pool.submit(fetch, u) for u in urls}
        pool.shutdown(wait=False)
    return [OfficialAdapter(p, session, store, fetch, futures) for p in enabled]


def _cli() -> int:
    """Scheduled reconciliation (e.g. weekly cron): fetch enabled official sources into DATABASE_URL.

    PYTHONPATH=backend .venv/bin/python -m makenna.lifecycle.official [--products ubuntu,rhel] [--mode incremental]
    Prints the run summary (counts, coverage, gaps). Never prints secrets.
    """
    import argparse
    import json as _json
    import uuid as _uuid

    from sqlalchemy import create_engine

    from ..branding import FileObjectStore, InMemoryObjectStore
    from ..config import Settings
    from .history import run_backfill

    ap = argparse.ArgumentParser(prog="python -m makenna.lifecycle.official")
    ap.add_argument("--products", default="", help="comma list; default all enabled sources")
    ap.add_argument("--mode", choices=("initial", "incremental", "manual"), default="incremental")
    a = ap.parse_args()
    settings = Settings.from_env()
    enabled = parse_enabled(settings.lifecycle_sources)
    if not enabled:
        print("MAKENNA_LIFECYCLE_SOURCES is empty (official sources off)")
        return 2
    selected = [p.strip() for p in a.products.split(",") if p.strip()]
    store = FileObjectStore(settings.object_dir) if settings.object_dir else InMemoryObjectStore()
    engine = create_engine(settings.database_url)
    with Session(engine) as s:
        adapters = build_adapters(s, enabled, store, selected=selected)
        run = run_backfill(s, adapters=adapters, products=selected, today=date.today(), mode=a.mode,
                           triggered_by="cli", idempotency_key=f"cli-{_uuid.uuid4()}",
                           years=settings.eos_history_years)
        s.commit()
        print(_json.dumps({"status": run.status, "added": run.records_added, "revised": run.records_revised,
                           "unchanged": run.records_unchanged, "coverage": run.source_coverage, "gaps": run.gaps},
                          ensure_ascii=False, indent=2))
        return 0 if run.status == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(_cli())
