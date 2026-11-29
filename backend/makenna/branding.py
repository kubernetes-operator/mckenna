"""Company branding (docs/08 §회사 정보).

- company name and logo are each optional; both empty => header_context() is None and
  templates render the unchanged v0.2 header.
- Logo: PNG/JPEG/WebP only, <= 2 MB, real decode, pixel limits, re-encoded to PNG
  (strips metadata / polyglot payloads). SVG/HTML rejected.
- Every change creates an immutable BrandingRevision; publications pin a revision id,
  so deleting the logo only affects new publications.
"""
from __future__ import annotations

import hashlib
import io
import json
import unicodedata
import uuid
from dataclasses import dataclass

from PIL import Image, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db.models import BrandingRevision, BrandingSettings, Publication, utcnow

MAX_LOGO_BYTES = 2 * 1024 * 1024  # "최대 2MB"
MAX_LOGO_PIXELS = 4096 * 4096
MAX_LOGO_EDGE = 4096
MAX_COMPANY_NAME = 120
ALLOWED_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
# Display box used by HTML/PDF/mail templates (matches v0.3 mockup brandBlock).
DISPLAY_MAX_W, DISPLAY_MAX_H = 150, 48


class BrandingError(ValueError):
    """Validation failure; message is safe to show to admins."""


@dataclass(frozen=True)
class ProcessedLogo:
    png_bytes: bytes
    sha256: str
    width: int
    height: int
    source_format: str
    mime: str = "image/png"


def normalize_company_name(raw: str | None) -> str | None:
    if raw is None:
        return None
    name = unicodedata.normalize("NFC", raw).strip()
    if not name:
        return None
    if len(name) > MAX_COMPANY_NAME:
        raise BrandingError(f"회사명은 {MAX_COMPANY_NAME}자 이하여야 합니다.")
    for ch in name:
        cat = unicodedata.category(ch)
        if cat.startswith("C"):  # control/format chars incl. CR/LF, bidi overrides
            raise BrandingError("회사명에 제어 문자를 사용할 수 없습니다.")
    return name


def process_logo(data: bytes) -> ProcessedLogo:
    if not data:
        raise BrandingError("빈 파일입니다.")
    if len(data) > MAX_LOGO_BYTES:
        raise BrandingError("로고는 2MB 이하여야 합니다.")
    head = data[:512].lstrip().lower()
    if head.startswith((b"<", b"<?xml", b"<svg", b"<!doctype")):
        raise BrandingError("SVG/HTML 파일은 허용되지 않습니다.")
    prev = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_LOGO_PIXELS
    try:
        try:
            with Image.open(io.BytesIO(data)) as probe:
                fmt = probe.format
                if fmt not in ALLOWED_FORMATS:
                    raise BrandingError("PNG, JPEG, WebP 이미지만 허용됩니다.")
                w, h = probe.size
                if w < 1 or h < 1 or w > MAX_LOGO_EDGE or h > MAX_LOGO_EDGE or w * h > MAX_LOGO_PIXELS:
                    raise BrandingError("이미지 크기가 허용 범위를 벗어났습니다.")
                probe.verify()
            with Image.open(io.BytesIO(data)) as img:  # verify() invalidates; reopen to decode
                img.load()
                if getattr(img, "n_frames", 1) > 1:
                    img.seek(0)
                rgba = img.convert("RGBA")
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
            raise BrandingError("이미지를 해석할 수 없습니다.") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = prev
    out = io.BytesIO()
    rgba.save(out, format="PNG", optimize=True)  # fresh encode, no metadata carried over
    png = out.getvalue()
    return ProcessedLogo(png, hashlib.sha256(png).hexdigest(), rgba.width, rgba.height, fmt)


def content_hash(company_name: str | None, logo_sha256: str | None) -> str:
    payload = json.dumps({"company_name": company_name, "logo_sha256": logo_sha256}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


class ObjectStore:
    """Minimal S3-compatible interface; tests use InMemoryObjectStore."""

    def put(self, key: str, data: bytes, content_type: str) -> None:  # pragma: no cover
        raise NotImplementedError

    def get(self, key: str) -> bytes:  # pragma: no cover
        raise NotImplementedError


class InMemoryObjectStore(ObjectStore):
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = (data, content_type)

    def get(self, key: str) -> bytes:
        return self.objects[key][0]


class FileObjectStore(ObjectStore):
    """Local-directory object store (MAKENNA_OBJECT_DIR) until S3 is configured.

    Without it the API used an in-memory store, so uploaded logos and source snapshots were lost
    on restart. Keys are restricted to [A-Za-z0-9._/-] without '..' (no path traversal).
    """
    _KEY = __import__("re").compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,255}$")

    def __init__(self, root: str) -> None:
        import os
        from pathlib import Path
        self.root = Path(root).resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._os = os

    def _path(self, key: str):
        if not self._KEY.match(key) or ".." in key.split("/") or "//" in key:
            raise ValueError("invalid object key")
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise ValueError("invalid object key")
        return p

    def put(self, key: str, data: bytes, content_type: str) -> None:
        p = self._path(key)
        p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex[:8]}.tmp")
        fd = self._os.open(tmp, self._os.O_WRONLY | self._os.O_CREAT | self._os.O_EXCL, 0o600)
        with self._os.fdopen(fd, "wb") as f:
            f.write(data)
        self._os.replace(tmp, p)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()


def _settings(session: Session) -> BrandingSettings:
    row = session.get(BrandingSettings, 1)
    if row is None:
        row = BrandingSettings(id=1)
        session.add(row)
        session.flush()
    return row


def current_revision(session: Session) -> BrandingRevision | None:
    s = _settings(session)
    return session.get(BrandingRevision, s.current_revision_id) if s.current_revision_id else None


_KEEP = object()


def update_branding(session: Session, store: ObjectStore, actor: str, *, company_name=_KEEP,
                    logo_bytes: bytes | None | object = _KEEP) -> BrandingRevision | None:
    """Create a new immutable revision. Pass None to clear a field; omit to keep it.

    Returns the new current revision, or None when both fields end up empty.
    """
    cur = current_revision(session)
    name = cur.company_name if cur else None
    logo_key = cur.logo_object_key if cur else None
    logo_sha = cur.logo_sha256 if cur else None
    logo_w = cur.logo_width if cur else None
    logo_h = cur.logo_height if cur else None
    if company_name is not _KEEP:
        name = normalize_company_name(company_name)  # type: ignore[arg-type]
    if logo_bytes is not _KEEP:
        if logo_bytes is None:
            logo_key = logo_sha = logo_w = logo_h = None
        else:
            logo = process_logo(logo_bytes)  # type: ignore[arg-type]
            logo_key = f"branding/logo/{logo.sha256}.png"  # content addressed, never overwritten
            store.put(logo_key, logo.png_bytes, logo.mime)
            logo_sha, logo_w, logo_h = logo.sha256, logo.width, logo.height
    s = _settings(session)
    if name is None and logo_key is None:
        s.current_revision_id = None
        s.updated_by, s.updated_at = actor, utcnow()
        session.flush()
        return None
    h = content_hash(name, logo_sha)
    if cur is not None and cur.content_hash == h:
        return cur
    rev = BrandingRevision(id=uuid.uuid4(), company_name=name, logo_object_key=logo_key, logo_sha256=logo_sha,
                           logo_mime="image/png" if logo_key else None, logo_width=logo_w, logo_height=logo_h,
                           content_hash=h, created_by=actor)
    session.add(rev)
    session.flush()
    s.current_revision_id = rev.id
    s.updated_by, s.updated_at = actor, utcnow()
    session.flush()
    return rev


def pin_branding_to_publication(session: Session, publication: Publication) -> None:
    """Called once at publish time, before the publication row is persisted.

    Already-persisted publications are immutable snapshots and are never re-pinned.
    """
    from sqlalchemy import inspect

    if inspect(publication).persistent:
        raise BrandingError("이미 발행된 스냅샷의 회사 정보는 변경할 수 없습니다.")
    cur = current_revision(session)
    publication.branding_revision_id = cur.id if cur else None


def manifest_entry(rev: BrandingRevision | None) -> dict:
    """Value stored in report_revisions.snapshot_manifest['branding']."""
    if rev is None:
        return {"revision_id": None}
    return {"revision_id": str(rev.id), "content_hash": rev.content_hash, "company_name": rev.company_name,
            "logo_object_key": rev.logo_object_key, "logo_sha256": rev.logo_sha256}


def header_context(rev: BrandingRevision | None, logo_src: str | None = None) -> dict | None:
    """Single source for HTML / PDF / mail headers. None => render the v0.2 header unchanged."""
    if rev is None or (not rev.company_name and not rev.logo_object_key):
        return None
    return {
        "company_name": rev.company_name,
        "logo_src": logo_src if rev.logo_object_key else None,
        "logo_max_w": DISPLAY_MAX_W,
        "logo_max_h": DISPLAY_MAX_H,
    }


def render_brand_block_html(ctx: dict | None) -> str:
    """HTML mirror of mockup v0.3 brandBlock(); empty string when no branding."""
    from html import escape

    if ctx is None:
        return ""
    parts = ['<div class="row" style="justify-content:flex-start;margin:10px 0">']
    if ctx.get("logo_src"):
        parts.append(f'<img src="{escape(ctx["logo_src"], quote=True)}" alt="회사 로고" '
                     f'style="max-width:{ctx["logo_max_w"]}px;max-height:{ctx["logo_max_h"]}px;object-fit:contain">')
    if ctx.get("company_name"):
        parts.append(f"<strong>{escape(ctx['company_name'])}</strong>")
    parts.append("</div>")
    return "".join(parts)


def revisions_for_publications(session: Session, pub_ids: list[uuid.UUID]) -> dict[uuid.UUID, BrandingRevision | None]:
    rows = session.execute(select(Publication.id, Publication.branding_revision_id).where(Publication.id.in_(pub_ids)))
    out: dict[uuid.UUID, BrandingRevision | None] = {}
    for pid, rid in rows:
        out[pid] = session.get(BrandingRevision, rid) if rid else None
    return out
