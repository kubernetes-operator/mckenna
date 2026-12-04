"""Report Studio (roadmap phase 6, docs/19-reports.md): build, edit, approve, publish.

- A draft is built from APPROVED data only (versions, advisories, EOS), so every fact in a report has
  already passed a human check and carries its official link. Facts are bound from the DB and locked:
  editors change wording (title, 100자평, notes), row selection and block order - never versions/dates.
- Every save is a new revision (revision_no + 1, optimistic concurrency on the base revision);
  restoring copies an old revision into a new one. Nothing is overwritten.
- Generation and publication are separate: editor drafts, publisher approves a revision and publishes it.
  Publishing renders HTML + Markdown (+ PDF when Chromium is available; more than one A4 page blocks
  publication) from that one revision and pins the company-info revision. Auto publish stays OFF.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import tempfile
import uuid
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import branding as br
from .. import publishing as pb
from . import compose
from . import images as ci
from ..db.models import Advisory, Product, ProductVersion, Publication, Report, ReportRevision, utcnow
from ..lifecycle import history as lh
from ..security import advisories as sec
from ..versions import releases as vr

KST = timezone(timedelta(hours=9))
SUMMARY_MIN, SUMMARY_MAX = 90, 110  # F07: 100자평 (공백 포함 90~110자 제안)
EDITABLE = {"topic": ("title", "summary"), "text": ("text",), "table": ("note",), "foot": ()}
PLATFORM = ("kubernetes", "kubespray")
EMPTY_TEXT = {"platform": "금주에 발표된 버전 정보는 없습니다.", "components": "금주에 발표된 버전 정보는 없습니다."}
DEFAULT_EMPTY = "해당 기간에 승인된 항목이 없습니다."
MAX_ROWS = 30  # rows kept in a draft table; `limit` (표시 개수) decides how many are printed


class StudioError(ValueError):
    pass


# ---------------------------------------------------------------- build (facts from approved data)
def _approved_versions(session: Session, start: datetime, end: datetime) -> list[tuple[str, ProductVersion]]:
    slugs = {p.id: p for p in session.scalars(select(Product))}
    q = select(ProductVersion).where(ProductVersion.approved_at.is_not(None), ProductVersion.unpublished_at.is_(None),
                                     ProductVersion.channel == "stable", ProductVersion.release_at >= start,
                                     ProductVersion.release_at < end)
    out = [(slugs[v.product_id].slug, v) for v in session.scalars(q) if v.product_id in slugs]
    return sorted(out, key=lambda x: (x[0], vr._key(x[1])), reverse=False)


def _version_rows(items) -> list[dict]:
    rows = []
    for slug, v in items:
        name = vr.CATALOG[slug].name if slug in vr.CATALOG else slug
        rows.append({"cells": [name, v.normalized_version, (v.release_at.astimezone(KST).date().isoformat() if v.release_at else "—")],
                     "source_url": v.source_url, "include": True})
    return rows


def build_weekly(session: Session, today: date) -> tuple[str, dict]:
    end = datetime.combine(today + timedelta(days=1), datetime.min.time(), KST)
    start = end - timedelta(days=7)
    iso = today.isocalendar()
    key = f"weekly-{iso.year}-w{iso.week:02d}"
    vers = _approved_versions(session, start, end)
    sec_rows = []
    for r in sec.public_list(session):
        seen = sec._dt(r.get("published_at"))
        if r["priority"] in ("P0", "P1", "P2") and seen and start <= seen < end:
            sec_rows.append({"cells": [r["priority"], r["advisory_id"], r["product_slug"] or "—", r["title"]],
                             "source_url": r["source_url"], "include": True})
    eos_rows = []
    for rec in lh.search(session, lh.LifecycleQuery(status="active", published_only=True), today=today):
        left = (date.fromisoformat(rec["end_date"]) - today).days
        if left <= 180:
            eos_rows.append({"cells": [rec["product"], rec["branch"], rec["end_date"][:7] if rec.get("precision") == "month"
                                       else rec["end_date"], f"D-{left}"], "source_url": rec["source_url"], "include": True})
    from ..news import hn
    news_rows = [{"cells": [n.title, f"{n.points}점 · 댓글 {n.comments}"], "source_url": n.url or n.discussion_url,
                  "include": True} for n in hn.top(session, start, end)]
    manifest = {
        "kind": "weekly", "issue_label": f"ISSUE {iso.year}-W{iso.week:02d}",
        "period": [start.date().isoformat(), (end - timedelta(days=1)).date().isoformat()],
        "title": "Infrastructure Weekly", "generated_at": utcnow().isoformat(),
        "blocks": [
            {"key": "topic", "type": "topic", "heading": "01 / 이번 주의 토픽", "title": "", "summary": ""},
            {"key": "platform", "type": "table", "heading": "02 / Kubernetes & Kubespray", "note": "",
             "columns": ["제품", "신규 버전", "릴리스일"], "rows": _version_rows([x for x in vers if x[0] in PLATFORM])},
            {"key": "components", "type": "table", "heading": "03 / 컴포넌트", "note": "",
             "columns": ["제품", "신규 버전", "릴리스일"], "rows": _version_rows([x for x in vers if x[0] not in PLATFORM])},
            {"key": "security", "type": "table", "heading": "04 / Security Watch", "note": "",
             "columns": ["우선순위", "권고", "제품", "내용"], "rows": sec_rows[:MAX_ROWS]},
            {"key": "lifecycle", "type": "table", "heading": "05 / Lifecycle Watch", "note": "",
             "columns": ["제품", "버전", "지원 종료", "남은 기간"], "rows": eos_rows[:MAX_ROWS]},
            {"key": "news", "type": "table", "heading": "06 / 이번 주 기술 뉴스 (토픽 참고)",
             "note": "커뮤니티 반응(Hacker News 점수) 상위 3건입니다. 사실 근거가 아닌 토픽 참고용입니다.",
             "columns": ["제목", "반응"], "rows": news_rows, "link_label": "원문"},
            {"key": "foot", "type": "foot"},
        ],
    }
    return key, manifest


def build_security(session: Session, advisory_ids: list[uuid.UUID]) -> tuple[str, dict]:
    picked = []
    for aid in advisory_ids:
        a = session.get(Advisory, aid)
        if a is None or a.approved_at is None or a.unpublished_at is not None or not a.published_snapshot:
            raise StudioError("승인되어 공개 중인 보안 권고만 리포트에 넣을 수 있습니다")
        picked.append(a.published_snapshot)
    if not picked:
        raise StudioError("보안 권고를 하나 이상 선택하세요")
    picked.sort(key=lambda r: sec.PRIORITY_ORDER.get(r["priority"], 9))
    top = picked[0]
    aff_rows = []
    for r in picked:
        for x in r.get("affected") or [{}]:
            aff_rows.append({"cells": [r["product_slug"] or "—", r["advisory_id"], x.get("range") or "공식 권고 참조",
                                       x.get("patched") or "공식 권고 참조"], "source_url": r["source_url"], "include": True})
    digest = hashlib.sha256(",".join(sorted(r["advisory_id"] for r in picked)).encode()).hexdigest()[:8]
    manifest = {
        "kind": "security", "issue_label": f"ALERT {datetime.now(KST).date().isoformat()}",
        "title": "보안 권고 브리핑", "generated_at": utcnow().isoformat(),
        "blocks": [
            {"key": "topic", "type": "topic", "heading": "01 / 보안 요약", "title": top["title"], "summary": "",
             "badge": top["priority"]},
            {"key": "impact", "type": "table", "heading": "02 / 영향 범위", "note": "",
             "columns": ["제품", "권고", "영향 버전", "패치 버전"], "rows": aff_rows[:12]},
            {"key": "action", "type": "text", "heading": "03 / 대응 권고",
             "text": "공식 권고와 운영 버전을 대조하고, 검증 환경에서 패치 적용과 재기동 영향을 확인합니다."},
            {"key": "evidence", "type": "table", "heading": "04 / 검증 및 출처", "note": "",
             "columns": ["권고", "우선순위", "CVSS", "KEV"],
             "rows": [{"cells": [r["advisory_id"], r["priority"], str(r.get("cvss_score") or "—"), "예" if r["kev"] else "—"],
                       "source_url": r["source_url"], "include": True} for r in picked]},
            {"key": "foot", "type": "foot"},
        ],
    }
    return f"security-{datetime.now(KST).date().isoformat()}-{digest}", manifest


# ---------------------------------------------------------------- revisions
def _hash(manifest: dict) -> str:
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def latest(session: Session, report: Report) -> ReportRevision:
    return session.scalar(select(ReportRevision).where(ReportRevision.report_id == report.id)
                          .order_by(ReportRevision.revision_no.desc()).limit(1))


def create(session: Session, kind: str, *, actor: str, today: date, advisory_ids: list[uuid.UUID] = (),
           chrome: str | None = None) -> Report:
    """New draft: facts from approved data, topic written automatically from those facts, and (when a PDF
    renderer is available) 표시 개수 set so the issue starts on one A4 page."""
    key, manifest = build_weekly(session, today) if kind == "weekly" else build_security(session, list(advisory_ids))
    compose.fill_topic(manifest)
    note = "데이터로 초안 생성 · 토픽 자동 작성"
    if chrome:
        manifest, pages = fit_a4(manifest, lambda m: _pages(session, m, None, chrome))
        note += " · A4 맞춤" if pages == 1 else f" · A4 {pages}쪽(표시 개수 조정 필요)"
    if session.scalar(select(Report).where(Report.issue_key == key)) is not None:
        n = session.scalar(select(func.count(Report.id)).where(Report.issue_key.like(f"{key}%")))
        key = f"{key}-{n + 1}"
    rep = Report(kind=kind, issue_key=key, created_by=actor)
    session.add(rep)
    session.flush()
    session.add(ReportRevision(report_id=rep.id, revision_no=1, snapshot_manifest=manifest, status="draft",
                               author=actor, content_hash=_hash(manifest), note=note))
    session.flush()
    return rep


def apply_edit(manifest: dict, edits: dict, image_of=None) -> dict:
    """Only editable wording, row selection, block order and 회사 이미지 change. Facts stay as built (locked).

    image_of(raw) validates a block's `image` edit against the image library (None removes it)."""
    m = copy.deepcopy(manifest)
    if "title" in edits:
        m["title"] = _clean(edits["title"], 120) or m["title"]
    by_key = {b["key"]: b for b in m["blocks"]}
    for be in edits.get("blocks", []):
        b = by_key.get(be.get("key"))
        if b is None:
            raise StudioError(f"unknown block {be.get('key')!r}")
        for f in EDITABLE.get(b["type"], ()):
            if f in be:
                new = _clean(be[f], 600 if f in ("text", "note") else 200)
                if b["type"] == "topic" and new != b.get(f):
                    b.pop("auto", None)  # a person rewrote the automatic topic
                b[f] = new
        if "include" in be and b["type"] == "table":
            inc = be["include"]
            if not isinstance(inc, list) or len(inc) != len(b["rows"]):
                raise StudioError("include must list every row")
            for row, on in zip(b["rows"], inc):
                row["include"] = bool(on)
        if "limit" in be and b["type"] == "table":
            lim = be["limit"]
            if lim is not None and (isinstance(lim, bool) or not isinstance(lim, int) or not 0 <= lim <= MAX_ROWS):
                raise StudioError(f"표시 개수는 0~{MAX_ROWS} 또는 전체(null)입니다")
            if lim is None:
                b.pop("limit", None)
            else:
                b["limit"] = lim
        if "image" in be and b["type"] != "foot":
            if image_of is None:
                raise StudioError("image edits need the image library")
            img = image_of(be["image"])
            if img is None:
                b.pop("image", None)
            else:
                b["image"] = img
    if "order" in edits:
        order = list(edits["order"])
        if sorted(order) != sorted(by_key) or order[-1] != "foot":
            raise StudioError("order must list every block once, foot last")
        m["blocks"] = [by_key[k] for k in order]
    return m


def _clean(s, limit: int) -> str:
    s = "".join(ch for ch in str(s or "") if ch == "\n" or ch >= " ").strip()
    if len(s) > limit:
        raise StudioError(f"text longer than {limit} characters")
    return s


def save(session: Session, report: Report, *, base_revision_no: int, edits: dict, actor: str, note: str | None) -> ReportRevision:
    cur = latest(session, report)
    if cur.revision_no != base_revision_no:
        raise StudioError(f"conflict: latest revision is {cur.revision_no}")  # someone saved meanwhile
    def image_of(raw):
        try:
            return ci.block_image(session, raw)
        except ci.ImageError as exc:
            raise StudioError(str(exc)) from exc
    m = apply_edit(cur.snapshot_manifest, edits, image_of)
    rev = ReportRevision(report_id=report.id, revision_no=cur.revision_no + 1, snapshot_manifest=m, status="draft",
                         author=actor, content_hash=_hash(m), note=_clean(note, 200) or "편집 저장")
    session.add(rev)
    session.flush()
    return rev


def restore(session: Session, report: Report, revision_no: int, actor: str) -> ReportRevision:
    old = session.scalar(select(ReportRevision).where(ReportRevision.report_id == report.id,
                                                      ReportRevision.revision_no == revision_no))
    if old is None:
        raise StudioError("revision not found")
    cur = latest(session, report)
    rev = ReportRevision(report_id=report.id, revision_no=cur.revision_no + 1,
                         snapshot_manifest=copy.deepcopy(old.snapshot_manifest), status="draft", author=actor,
                         content_hash=old.content_hash, note=f"수정본 {revision_no} 복원")
    session.add(rev)
    session.flush()
    return rev


def problems(manifest: dict) -> dict:
    """blocking = cannot approve/publish; warnings = shown to the editor."""
    blocking, warnings = [], []
    topic = next((b for b in manifest["blocks"] if b["type"] == "topic"), None)
    if topic is not None:
        if not topic.get("title"):
            blocking.append("토픽 제목을 입력하세요.")
        n = len(topic.get("summary") or "")
        if manifest["kind"] == "weekly" and not (SUMMARY_MIN <= n <= SUMMARY_MAX):
            warnings.append(f"100자평은 공백 포함 {SUMMARY_MIN}~{SUMMARY_MAX}자를 권장합니다(현재 {n}자).")
    if not any(r.get("include") for b in manifest["blocks"] if b["type"] == "table" for r in b["rows"]):
        warnings.append("표에 포함된 항목이 없습니다(승인된 데이터가 없는 기간일 수 있음).")
    return {"blocking": blocking, "warnings": warnings}


def approve(session: Session, report: Report, revision_no: int, actor: str, *, store: br.ObjectStore | None = None,
            chrome: str | None = None) -> ReportRevision:
    rev = session.scalar(select(ReportRevision).where(ReportRevision.report_id == report.id,
                                                      ReportRevision.revision_no == revision_no))
    if rev is None:
        raise StudioError("revision not found")
    if rev.revision_no != latest(session, report).revision_no:
        raise StudioError("최신 수정본만 승인할 수 있습니다")
    p = problems(rev.snapshot_manifest)
    if p["blocking"]:
        raise StudioError(" ".join(p["blocking"]))
    if chrome:  # same check as publish, so an approved revision can always be published
        pages = _pages(session, rev.snapshot_manifest, store, chrome, report)
        if pages != 1:
            raise StudioError(f"A4 한 장을 넘습니다({pages}쪽). 'A4에 맞추기'나 표시 개수로 줄인 뒤 저장하고 승인하세요.")
    rev.status, rev.approved_by, rev.approved_at = "approved", actor, utcnow()
    session.flush()
    return rev


# ---------------------------------------------------------------- rendering
def empty_text(manifest: dict, b: dict) -> str:
    """Wording for a table with nothing to print (weekly version tables say no version was released)."""
    return EMPTY_TEXT.get(b["key"], DEFAULT_EMPTY) if manifest.get("kind") == "weekly" else DEFAULT_EMPTY


def visible_rows(b: dict) -> tuple[list[dict], int]:
    """(rows printed, rows left out by 표시 개수). Included rows keep their order; the limit cuts the tail."""
    rows = [r for r in b.get("rows", []) if r.get("include")]
    lim = b.get("limit")
    if isinstance(lim, int) and not isinstance(lim, bool) and 0 <= lim < len(rows):
        return rows[:lim], len(rows) - lim
    return rows, 0


def _figure(img: dict, img_src) -> tuple[str, str, str]:
    """회사 이미지 markup. Without a resolver (e.g. mail) only the caption line is kept."""
    cap = " · ".join(x for x in (img.get("caption"), f"출처: {img.get('credit')}") if x)
    src = img_src(img["sha256"]) if img_src else None
    size = img.get("size") if img.get("size") in ci.SIZES else "m"
    html = ""
    if src and src.startswith("data:image/"):
        html = (f'<figure style="margin:8px 0">'
                f'<img src="{escape(src, quote=True)}" alt="{escape(img.get("title") or "", quote=True)}" '
                f'style="display:block;max-width:{ci.SIZES[size]}%;max-height:{ci.MAX_H[size]}px;width:auto;height:auto;'
                f'border:1px solid #e3e5e8">'
                f'<figcaption class="muted" style="font-size:11px;margin-top:3px">{escape(cap)}</figcaption></figure>')
    return html, f"[이미지] {img.get('title')} ({cap})", f"_[이미지: {_md(img.get('title') or '')}] {_md(cap)}_"


def render_body(manifest: dict, img_src=None) -> tuple[str, str, str]:
    """(html, text, markdown). Everything is escaped; only official https links become anchors.

    img_src(sha256) -> data: URI for 회사 이미지 (None = leave the picture out, keep its caption in text/md)."""
    h, t, md = [], [], []
    for b in manifest["blocks"]:
        if b["type"] == "foot":
            h.append('<div class="foot">PLAYCE TECH INTELLIGENCE · 모든 항목은 공식 출처 링크와 함께 관리자 승인 후 게재됩니다.</div>')
            continue
        h.append(f"<h2>{escape(b['heading'])}</h2>")
        t.append(f"\n{b['heading']}")
        md.append(f"\n## {b['heading']}\n")
        fig = _figure(b["image"], img_src) if b.get("image") else None
        if b["type"] == "topic":
            badge = f' <span class="tag urgent">{escape(b["badge"])}</span>' if b.get("badge") else ""
            h.append(f'<p class="lead">{escape(b.get("title") or "")}{badge}</p><p>{escape(b.get("summary") or "")}</p>')
            t += [b.get("title") or "", b.get("summary") or ""]
            md += [f"**{_md(b.get('title') or '')}**", "", _md(b.get("summary") or "")]
            if fig:
                h.append(fig[0]); t.append(fig[1]); md += ["", fig[2]]
        elif b["type"] == "text":
            h.append(f"<p>{escape(b.get('text') or '')}</p>")
            t.append(b.get("text") or "")
            md.append(_md(b.get("text") or ""))
            if fig:
                h.append(fig[0]); t.append(fig[1]); md += ["", fig[2]]
        elif b["type"] == "table":
            rows, hidden = visible_rows(b)
            if b.get("note"):
                h.append(f"<p>{escape(b['note'])}</p>")
                t.append(b["note"])
                md += [_md(b["note"]), ""]
            if fig:
                h.append(fig[0]); t.append(fig[1]); md += [fig[2], ""]
            if not rows and hidden:
                h.append(f'<p class="muted">{hidden}건은 지면 관계로 생략했습니다.</p>')
                t.append(f"({hidden}건 생략)")
                md.append(f"_{hidden}건 생략_")
                continue
            if not rows:
                empty = empty_text(manifest, b)
                h.append(f'<p class="muted">{escape(empty)}</p>')
                t.append(empty)
                md.append(f"_{_md(empty)}_")
                continue
            head = "".join(f"<th>{escape(c)}</th>" for c in [*b["columns"], "출처"])
            label = b.get("link_label") or "공식 출처"
            body = "".join("<tr>" + "".join(f"<td>{escape(str(c))}</td>" for c in r["cells"])
                           + f"<td>{_link(r.get('source_url'), label)}</td></tr>" for r in rows)
            h.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
            md.append("| " + " | ".join([*b["columns"], "출처"]) + " |")
            md.append("|" + "---|" * (len(b["columns"]) + 1))
            for r in rows:
                t.append(" · ".join(str(c) for c in r["cells"]) + (f" ({r['source_url']})" if r.get("source_url") else ""))
                md.append("| " + " | ".join(_md(str(c)) for c in r["cells"]) + f" | {_md_link(r.get('source_url'))} |")
            if hidden:
                h.append(f'<p class="muted" style="font-size:11px">외 {hidden}건 생략</p>')
                t.append(f"외 {hidden}건 생략")
                md += ["", f"_외 {hidden}건 생략_"]
    return "".join(h), "\n".join(t).strip(), "\n".join(md).strip() + "\n"


def _https(u) -> str | None:
    return u if isinstance(u, str) and u.startswith("https://") else None


def _link(u, label: str = "공식 출처") -> str:
    u = _https(u)
    return f'<a href="{escape(u, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(label)}</a>' if u else "—"


def _md(s: str) -> str:
    return re.sub(r"([\\`*_{}\[\]()#+\-!|<>])", r"\\\1", s.replace("\n", " "))


def _md_link(u) -> str:
    u = _https(u)
    return f"<{u}>" if u and ">" not in u else "—"


def issue_content(manifest: dict, report: Report, public_url: str | None = None, img_src=None) -> pb.IssueContent:
    body_html, body_text, _ = render_body(manifest, img_src)
    period = manifest.get("period")
    date_label = f"{period[0]} ~ {period[1]}" if period else manifest.get("generated_at", "")[:10]
    return pb.IssueContent(manifest["kind"], manifest["issue_label"], manifest["title"], date_label, body_html,
                           body_text, public_url)


def chromium() -> str | None:
    env = os.environ.get("MAKENNA_CHROMIUM", "").strip()
    return env if env and os.access(env, os.X_OK) else None


def pdf_of(html: str, chrome: str) -> tuple[bytes, int]:
    with tempfile.TemporaryDirectory() as d:
        src, out = Path(d) / "issue.html", Path(d) / "issue.pdf"
        src.write_text(html, encoding="utf-8")
        subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
                        "--no-pdf-header-footer", f"--user-data-dir={Path(d) / 'profile'}",
                        f"--print-to-pdf={out}", src.as_uri()], check=True, capture_output=True, timeout=120,
                       env={**os.environ, "HOME": d})  # non-root container: profile + HOME in the temp dir
        data = out.read_bytes()
    return data, len(re.findall(rb"/Type\s*/Page(?!s)", data))


def _pages(session: Session, manifest: dict, store: br.ObjectStore | None, chrome: str, report: Report | None = None) -> int:
    resolver = ci.data_uri_resolver(session, store) if store is not None else None
    content = issue_content(manifest, report, img_src=resolver)
    return pdf_of(pb.render_issue_html(content, br.current_revision(session)), chrome)[1]


def a4_pages(session: Session, report: Report, store: br.ObjectStore, chrome: str) -> int:
    """Page count of the latest revision exactly as publish would render it (check before approving)."""
    return _pages(session, latest(session, report).snapshot_manifest, store, chrome, report)


def with_cap(manifest: dict, cap: int) -> dict:
    """Every table shows at most `cap` of its included rows (tables already shorter keep all)."""
    m = copy.deepcopy(manifest)
    for b in m["blocks"]:
        if b["type"] == "table":
            n = sum(1 for r in b["rows"] if r.get("include"))
            if n > cap:
                b["limit"] = cap
            else:
                b.pop("limit", None)
    return m


def fit_a4(manifest: dict, pages_of) -> tuple[dict, int]:
    """A4에 맞추기: the largest uniform 표시 개수 that keeps one page (binary search, ~5 renders).

    Returns (manifest, pages). Only `limit` changes; included rows, order and wording stay as they are."""
    full = max([sum(1 for r in b["rows"] if r.get("include")) for b in manifest["blocks"] if b["type"] == "table"] or [0])
    m0 = with_cap(manifest, full)
    pages = pages_of(m0)
    if pages == 1:
        return m0, 1
    lo, hi, best = 0, full - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        mm = with_cap(manifest, mid)
        if pages_of(mm) == 1:
            best, lo = mm, mid + 1
        else:
            hi = mid - 1
    return (best, 1) if best is not None else (m0, pages)


def publish(session: Session, report: Report, revision_no: int, *, actor: str, store: br.ObjectStore,
            chrome: str | None = None) -> Publication:
    rev = session.scalar(select(ReportRevision).where(ReportRevision.report_id == report.id,
                                                      ReportRevision.revision_no == revision_no))
    if rev is not None and session.scalar(select(Publication).where(Publication.revision_id == rev.id)) is not None:
        raise StudioError("이미 발행된 수정본입니다")
    if rev is None or rev.status != "approved":
        raise StudioError("승인된 수정본만 발행할 수 있습니다")
    brand = br.current_revision(session)
    content = issue_content(rev.snapshot_manifest, report, img_src=ci.data_uri_resolver(session, store))
    html = pb.render_issue_html(content, brand)
    _, _, md = render_body(rev.snapshot_manifest)
    md = f"# {rev.snapshot_manifest['title']}\n\n{content.issue_label} · {content.date_label}\n{md}"
    pdf, pages = (None, None)
    if chrome:
        pdf, pages = pdf_of(html, chrome)
        if pages != 1:
            raise StudioError(f"A4 한 장을 넘습니다({pages}쪽). 표 항목을 줄이거나 문구를 줄인 뒤 다시 발행하세요.")
    prev = session.scalar(select(Publication).where(Publication.report_id == report.id, Publication.withdrawn_at.is_(None))
                          .order_by(Publication.published_at.desc()).limit(1))
    slug = report.issue_key if prev is None else f"{report.issue_key}-r{rev.revision_no}"
    base = f"publications/{slug}"
    store.put(f"{base}.html", html.encode(), "text/html")
    store.put(f"{base}.md", md.encode(), "text/markdown")
    if pdf:
        store.put(f"{base}.pdf", pdf, "application/pdf")
    pub = Publication(report_id=report.id, revision_id=rev.id, slug=slug, html_key=f"{base}.html", md_key=f"{base}.md",
                      pdf_key=f"{base}.pdf" if pdf else None, supersedes_id=prev.id if prev else None,
                      branding_revision_id=brand.id if brand else None, published_by=actor, pdf_pages=pages)
    session.add(pub)
    if prev is not None:  # 정정 발행: the previous publication is withdrawn, history kept
        prev.withdrawn_at = utcnow()
    rev.status = "published"
    session.flush()
    return pub


# ---------------------------------------------------------------- views
def report_view(session: Session, report: Report) -> dict:
    revs = list(session.scalars(select(ReportRevision).where(ReportRevision.report_id == report.id)
                                .order_by(ReportRevision.revision_no.desc())))
    cur = revs[0]
    pubs = list(session.scalars(select(Publication).where(Publication.report_id == report.id)
                                .order_by(Publication.published_at.desc())))
    return {"id": str(report.id), "kind": report.kind, "issue_key": report.issue_key,
            "revision_no": cur.revision_no, "status": cur.status, "manifest": cur.snapshot_manifest,
            "problems": problems(cur.snapshot_manifest),
            "revisions": [{"revision_no": r.revision_no, "status": r.status, "author": r.author, "note": r.note,
                           "created_at": r.created_at.isoformat() if r.created_at else None,
                           "approved_by": r.approved_by} for r in revs],
            "publications": [pub_view(session, p) for p in pubs]}


def list_reports(session: Session) -> list[dict]:
    out = []
    for rep in session.scalars(select(Report).order_by(Report.created_at.desc().nulls_last())):
        cur = latest(session, rep)
        if cur is None:
            continue
        out.append({"id": str(rep.id), "kind": rep.kind, "issue_key": rep.issue_key, "title": cur.snapshot_manifest.get("title"),
                    "revision_no": cur.revision_no, "status": cur.status, "created_by": rep.created_by,
                    "created_at": rep.created_at.isoformat() if rep.created_at else None})
    return out


def pub_view(session: Session, p: Publication) -> dict:
    rev = session.get(ReportRevision, p.revision_id)
    rep = session.get(Report, p.report_id)
    m = rev.snapshot_manifest if rev else {}
    return {"id": str(p.id), "slug": p.slug, "kind": rep.kind if rep else None, "title": m.get("title"),
            "issue_label": m.get("issue_label"), "period": m.get("period"), "revision_no": rev.revision_no if rev else None,
            "published_at": p.published_at.isoformat() if p.published_at else None, "published_by": p.published_by,
            "withdrawn": p.withdrawn_at is not None, "pdf": p.pdf_key is not None, "pdf_pages": p.pdf_pages,
            "supersedes": str(p.supersedes_id) if p.supersedes_id else None}


def public_list(session: Session, kind: str | None = None) -> list[dict]:
    out = []
    for p in session.scalars(select(Publication).where(Publication.withdrawn_at.is_(None)).order_by(Publication.published_at.desc())):
        v = pub_view(session, p)
        if kind and v["kind"] != kind:
            continue
        v.pop("id")
        v.pop("published_by")
        v.pop("supersedes")
        out.append(v)
    return out


def public_detail(session: Session, slug: str) -> dict | None:
    p = session.scalar(select(Publication).where(Publication.slug == slug))
    if p is None or p.withdrawn_at is not None:
        return None
    rev = session.get(ReportRevision, p.revision_id)
    v = pub_view(session, p)
    for k in ("id", "published_by", "supersedes"):
        v.pop(k)
    v["manifest"] = rev.snapshot_manifest
    brand = pb.pinned_revision(session, p)
    v["company_name"] = brand.company_name if brand else None
    return v
