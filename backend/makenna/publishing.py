"""Publication rendering: HTML (web / PDF source) and e-mail, sharing one branding header.

docs/08: the company block is applied identically to weekly/security HTML, PDF and mail.
The branding used is the revision pinned on the publication at publish time
(`publications.branding_revision_id`), never the current settings, so past issues are
immutable. NULL => no company block and the v0.2 header is rendered unchanged.

Report body generation is Phase 5/6; callers pass `body_html`/`body_text` produced by the
trusted generator (already sanitized). Every other field is escaped here.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Literal

from sqlalchemy.orm import Session

from . import branding as br
from .db.models import BrandingRevision, Publication
from .mail.message import RenderedMail

CID_LOGO = "brand-logo"
_CSS_PATH = Path(__file__).resolve().parents[2] / "frontend" / "app" / "globals.css"


@dataclass(frozen=True)
class IssueContent:
    kind: Literal["weekly", "security"]
    issue_label: str  # e.g. "ISSUE #024"
    title: str
    date_label: str
    body_html: str  # trusted, sanitized generator output
    body_text: str
    public_url: str | None = None


def pinned_revision(session: Session, pub: Publication) -> BrandingRevision | None:
    return session.get(BrandingRevision, pub.branding_revision_id) if pub.branding_revision_id else None


def _eyebrow(kind: str) -> str:
    return "PLAYCE SECURITY ALERT" if kind == "security" else "PLAYCE TECH WEEKLY"


def _css() -> str:
    try:
        return _CSS_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""


def render_issue_html(c: IssueContent, rev: BrandingRevision | None, *, logo_src: str | None = None,
                      css: str | None = None) -> str:
    """Standalone A4 document using the mockup's `.paper` markup (also the PDF source)."""
    brand = br.render_brand_block_html(br.header_context(rev, logo_src=logo_src))
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(c.title)}</title>'
        f"<style>{_css() if css is None else css}</style></head><body><main>"
        f'<div class="paper">{brand}'
        f'<div class="row"><div class="eyebrow">{_eyebrow(c.kind)}</div>'
        f'<div class="muted">{escape(c.issue_label)}</div></div>'
        f"<h1>{escape(c.title)}</h1><div class=\"muted\">{escape(c.date_label)}</div>"
        f"{c.body_html}</div></main></body></html>"
    )


def _mail_brand_html(ctx: dict | None) -> str:
    """Inline-styled brand block for mail clients (they drop <style> classes)."""
    if ctx is None:
        return ""
    cells = []
    if ctx.get("logo_src"):
        cells.append(f'<td style="padding:0 10px 0 0"><img src="{escape(ctx["logo_src"], quote=True)}" alt="회사 로고" '
                     f'style="display:block;max-width:{ctx["logo_max_w"]}px;max-height:{ctx["logo_max_h"]}px;border:0"></td>')
    if ctx.get("company_name"):
        cells.append(f'<td style="font-weight:bold;font-size:14px">{escape(ctx["company_name"])}</td>')
    return f'<table role="presentation" style="margin:10px 0;border-collapse:collapse"><tr>{"".join(cells)}</tr></table>'


def render_issue_mail(c: IssueContent, rev: BrandingRevision | None, store: br.ObjectStore, *,
                      logo_mode: Literal["cid", "url", "none"] = "cid", logo_public_url: str | None = None,
                      pdf: bytes | None = None) -> RenderedMail:
    logo_png: bytes | None = None
    logo_src: str | None = None
    if rev is not None and rev.logo_object_key:
        if logo_mode == "cid":
            logo_png = store.get(rev.logo_object_key)
            if rev.logo_sha256 and hashlib.sha256(logo_png).hexdigest() != rev.logo_sha256:
                raise ValueError("stored logo does not match the pinned revision hash")
            logo_src = f"cid:{CID_LOGO}"
        elif logo_mode == "url" and logo_public_url and logo_public_url.startswith("https://"):
            logo_src = logo_public_url
    ctx = br.header_context(rev, logo_src=logo_src)
    if ctx is not None and ctx.get("logo_src") is None and not ctx.get("company_name"):
        ctx = None  # logo-only branding with logo_mode none -> nothing to show
    link = (f'<p style="font-size:12px"><a href="{escape(c.public_url, quote=True)}">웹에서 보기</a></p>'
            if c.public_url and c.public_url.startswith("https://") else "")
    html = (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8"></head>'
        '<body style="margin:0;background:#f5f6f7;font-family:\'Malgun Gothic\',\'Noto Sans KR\',Arial,sans-serif;color:#20252b">'
        '<table role="presentation" width="100%" style="border-collapse:collapse"><tr><td align="center" style="padding:20px">'
        '<table role="presentation" width="640" style="max-width:640px;background:#fff;border:1px solid #dfe2e5;'
        'border-collapse:collapse"><tr><td style="padding:28px">'
        f"{_mail_brand_html(ctx)}"
        f'<div style="font-size:11px;letter-spacing:2px;font-weight:bold;color:#666">{_eyebrow(c.kind)} · '
        f"{escape(c.issue_label)}</div>"
        f'<h1 style="font-size:24px;margin:8px 0">{escape(c.title)}</h1>'
        f'<div style="color:#747b82">{escape(c.date_label)}</div>{c.body_html}{link}'
        "</td></tr></table></td></tr></table></body></html>"
    )
    lines = []
    if ctx and ctx.get("company_name"):
        lines.append(ctx["company_name"])
    lines += [f"{_eyebrow(c.kind)} · {c.issue_label}", c.title, c.date_label, "", c.body_text]
    if c.public_url and c.public_url.startswith("https://"):
        lines += ["", f"웹에서 보기: {c.public_url}"]
    subject = f"[{'보안 권고' if c.kind == 'security' else 'Tech Weekly'}] {c.title}"
    return RenderedMail(subject=subject, html=html, text="\n".join(lines), logo_png=logo_png, pdf=pdf)
