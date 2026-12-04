"""회사 이미지 (requirement F09 '블록별 이미지 교체·크기'): one picture per report block.

- Upload: PNG/JPEG/WebP only, <= 5 MB, real decode with pixel limits (decompression bomb guard),
  SVG/HTML rejected, re-encoded (metadata and polyglot payloads dropped) and scaled to <= 1600 px wide.
  Stored content-addressed (company-images/<sha256>), so a saved revision always shows the same picture.
- Every image needs a name (alt text) and a 출처·권리 표기 (credit): it is printed under the picture.
- A block references the image by sha256 plus size (s/m/l) and an optional caption. The manifest copies
  title/credit at attach time, so later edits to the library never change a saved revision.
- Published HTML/PDF embed the bytes as a data: URI (self-contained, works in the PDF A4 check).
  The public web page loads /api/v1/public/images/<sha256>, served only while a live publication uses it.
"""
from __future__ import annotations

import base64
import hashlib
import io
import unicodedata
from dataclasses import dataclass

from PIL import Image, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import branding as br
from ..db.models import CompanyImage, Publication, ReportRevision

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 8000 * 8000
MAX_EDGE = 8000
OUT_MAX_W = 1600
PNG_LIMIT = 1_500_000  # photos re-encoded as PNG get large; fall back to JPEG above this
SIZES = {"s": 40, "m": 70, "l": 100}  # max % of the paper's text width
MAX_H = {"s": 90, "m": 150, "l": 220}  # max px height (CSS) so one picture cannot eat the A4 page
FORMATS = {"PNG", "JPEG", "WEBP"}


class ImageError(ValueError):
    """Validation failure; message is safe to show to editors."""


@dataclass(frozen=True)
class Processed:
    data: bytes
    mime: str
    sha256: str
    width: int
    height: int


def _text(raw: str | None, limit: int, what: str, required: bool = True) -> str:
    s = unicodedata.normalize("NFC", raw or "").strip()
    if any(unicodedata.category(ch).startswith("C") for ch in s):
        raise ImageError(f"{what}에 제어 문자를 사용할 수 없습니다.")
    if required and not s:
        raise ImageError(f"{what}을(를) 입력하세요.")
    if len(s) > limit:
        raise ImageError(f"{what}은(는) {limit}자 이하여야 합니다.")
    return s


def process(data: bytes) -> Processed:
    if not data:
        raise ImageError("빈 파일입니다.")
    if len(data) > MAX_BYTES:
        raise ImageError("이미지는 5MB 이하여야 합니다.")
    if data[:512].lstrip().lower().startswith((b"<", b"<?xml", b"<svg", b"<!doctype")):
        raise ImageError("SVG/HTML 파일은 허용되지 않습니다.")
    prev = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        try:
            with Image.open(io.BytesIO(data)) as probe:
                if probe.format not in FORMATS:
                    raise ImageError("PNG, JPEG, WebP 이미지만 허용됩니다.")
                w, h = probe.size
                if w < 1 or h < 1 or w > MAX_EDGE or h > MAX_EDGE or w * h > MAX_PIXELS:
                    raise ImageError("이미지 크기가 허용 범위를 벗어났습니다.")
                probe.verify()
            with Image.open(io.BytesIO(data)) as img:
                img.load()
                if getattr(img, "n_frames", 1) > 1:
                    img.seek(0)
                rgba = img.convert("RGBA")
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
            raise ImageError("이미지를 해석할 수 없습니다.") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = prev
    if rgba.width > OUT_MAX_W:
        rgba = rgba.resize((OUT_MAX_W, max(1, round(rgba.height * OUT_MAX_W / rgba.width))), Image.LANCZOS)
    out = io.BytesIO()
    rgba.save(out, format="PNG", optimize=True)  # fresh encode, no metadata carried over
    body, mime = out.getvalue(), "image/png"
    if len(body) > PNG_LIMIT:
        flat = Image.new("RGB", rgba.size, "white")
        flat.paste(rgba, mask=rgba.getchannel("A"))
        out = io.BytesIO()
        flat.save(out, format="JPEG", quality=85, optimize=True)
        body, mime = out.getvalue(), "image/jpeg"
    return Processed(body, mime, hashlib.sha256(body).hexdigest(), rgba.width, rgba.height)


def upload(session: Session, store: br.ObjectStore, actor: str, data: bytes, *, title: str, credit: str) -> CompanyImage:
    title = _text(title, 80, "이미지 이름")
    credit = _text(credit, 200, "출처·권리 표기")
    p = process(data)
    found = session.scalar(select(CompanyImage).where(CompanyImage.sha256 == p.sha256))
    if found is not None:
        return found  # same picture already in the library
    key = f"company-images/{p.sha256}"
    store.put(key, p.data, p.mime)
    img = CompanyImage(sha256=p.sha256, object_key=key, mime=p.mime, width=p.width, height=p.height,
                       size_bytes=len(p.data), title=title, credit=credit, uploaded_by=actor)
    session.add(img)
    session.flush()
    return img


def view(img: CompanyImage) -> dict:
    return {"sha256": img.sha256, "title": img.title, "credit": img.credit, "width": img.width, "height": img.height,
            "mime": img.mime, "size_bytes": img.size_bytes, "uploaded_by": img.uploaded_by,
            "created_at": img.created_at.isoformat() if img.created_at else None}


def library(session: Session) -> list[dict]:
    return [view(i) for i in session.scalars(select(CompanyImage).order_by(CompanyImage.created_at.desc()))]


def by_sha(session: Session, sha: str) -> CompanyImage | None:
    return session.scalar(select(CompanyImage).where(CompanyImage.sha256 == sha))


def block_image(session: Session, raw) -> dict | None:
    """Validate an edit's `image` value into the manifest form (None removes the image)."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ImageError("image must be an object or null")
    img = by_sha(session, str(raw.get("sha256") or ""))
    if img is None:
        raise ImageError("회사 이미지를 찾을 수 없습니다. 먼저 업로드하세요.")
    size = raw.get("size") or "m"
    if size not in SIZES:
        raise ImageError("이미지 크기는 s, m, l 중 하나입니다.")
    return {"sha256": img.sha256, "title": img.title, "credit": img.credit, "width": img.width, "height": img.height,
            "size": size, "caption": _text(raw.get("caption"), 120, "이미지 설명", required=False)}


def data_uri_resolver(session: Session, store: br.ObjectStore):
    """For rendering a self-contained HTML/PDF: sha256 -> data: URI (None when missing)."""
    cache: dict[str, str | None] = {}

    def resolve(sha: str) -> str | None:
        if sha not in cache:
            img = by_sha(session, sha)
            if img is None:
                cache[sha] = None
            else:
                raw = store.get(img.object_key)
                if hashlib.sha256(raw).hexdigest() != img.sha256:
                    raise ValueError("stored company image does not match its hash")
                cache[sha] = f"data:{img.mime};base64,{base64.b64encode(raw).decode()}"
        return cache[sha]
    return resolve


def publicly_used(session: Session, sha: str) -> bool:
    """True only while a live (not withdrawn) publication's revision uses this image."""
    q = (select(ReportRevision.snapshot_manifest).join(Publication, Publication.revision_id == ReportRevision.id)
         .where(Publication.withdrawn_at.is_(None)))
    for manifest in session.scalars(q):
        if any((b.get("image") or {}).get("sha256") == sha for b in (manifest or {}).get("blocks", [])):
            return True
    return False
