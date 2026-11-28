"""Recipients, groups, CSV import, suppression, unsubscribe tokens."""
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import time
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import MailSuppression, Recipient, RecipientGroup, RecipientGroupMembership, utcnow
from .message import MailValidationError, normalize_email

MAX_CSV_BYTES = 2 * 1024 * 1024
MAX_CSV_ROWS = 20000


@dataclass
class ImportReport:
    added: int = 0
    existing: int = 0
    duplicates_in_file: int = 0
    invalid: list[tuple[int, str]] = field(default_factory=list)  # (line, reason) — no raw address echoed


def get_or_create_group(session: Session, slug: str, name: str, kind: str) -> RecipientGroup:
    g = session.scalar(select(RecipientGroup).where(RecipientGroup.slug == slug))
    if g is None:
        g = RecipientGroup(slug=slug, name=name, kind=kind)
        session.add(g)
        session.flush()
    return g


def upsert_recipient(session: Session, email: str, *, display_name: str | None = None, consent: str = "pending",
                     source: str = "manual") -> tuple[Recipient, bool]:
    addr = normalize_email(email)
    r = session.scalar(select(Recipient).where(Recipient.email == addr))
    if r is not None:
        return r, False
    r = Recipient(email=addr, display_name=display_name, consent_status=consent, source=source,
                  consent_at=utcnow() if consent == "subscribed" else None)
    session.add(r)
    session.flush()
    return r, True


def add_member(session: Session, group: RecipientGroup, recipient: Recipient) -> None:
    if session.get(RecipientGroupMembership, (group.id, recipient.id)) is None:
        session.add(RecipientGroupMembership(group_id=group.id, recipient_id=recipient.id))
        session.flush()


def import_csv(session: Session, data: bytes, group: RecipientGroup, *, consent: str = "pending") -> ImportReport:
    """CSV with header `email[,name]`. Consent defaults to pending; only 'subscribed' receive mail."""
    if len(data) > MAX_CSV_BYTES:
        raise MailValidationError("CSV 파일이 너무 큽니다 (2MB 제한).")
    text = data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "email" not in [f.strip().lower() for f in reader.fieldnames]:
        raise MailValidationError("CSV 헤더에 email 열이 필요합니다.")
    rep, seen = ImportReport(), set()
    for i, row in enumerate(reader, start=2):
        if i - 1 > MAX_CSV_ROWS:
            rep.invalid.append((i, "row limit exceeded"))
            break
        row = {(k or "").strip().lower(): (v or "") for k, v in row.items()}
        try:
            addr = normalize_email(row.get("email", ""))
        except MailValidationError:
            rep.invalid.append((i, "invalid address"))
            continue
        if addr in seen:
            rep.duplicates_in_file += 1
            continue
        seen.add(addr)
        name = row.get("name", "").strip() or None
        if name and any(c in name for c in "\r\n"):
            rep.invalid.append((i, "invalid name"))
            continue
        r, created = upsert_recipient(session, addr, display_name=name, consent=consent, source="csv")
        rep.added += created
        rep.existing += not created
        add_member(session, group, r)
    return rep


def is_suppressed(session: Session, email: str) -> bool:
    return session.scalar(select(MailSuppression.id).where(MailSuppression.email == email)) is not None


def suppress(session: Session, email: str, reason: str) -> None:
    addr = normalize_email(email)
    if not is_suppressed(session, addr):
        session.add(MailSuppression(email=addr, reason=reason))
    r = session.scalar(select(Recipient).where(Recipient.email == addr))
    if r is not None and reason == "unsubscribe":
        r.consent_status = "unsubscribed"
        r.consent_at = utcnow()
    session.flush()


def deliverable_members(session: Session, group: RecipientGroup) -> list[Recipient]:
    q = (select(Recipient).join(RecipientGroupMembership, RecipientGroupMembership.recipient_id == Recipient.id)
         .where(RecipientGroupMembership.group_id == group.id).order_by(Recipient.email))
    return list(session.scalars(q))


# ---------------------------------------------------------------- unsubscribe tokens (stateless HMAC)
TOKEN_TTL_SECONDS = 400 * 24 * 3600  # links in archived mail keep working ~13 months


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_unsubscribe_token(secret: bytes, email: str, now: int | None = None) -> str:
    if len(secret) < 32:
        raise ValueError("unsubscribe secret must be >= 32 bytes")
    ts = int(now if now is not None else time.time())
    body = f"{normalize_email(email)}|{ts}".encode()
    sig = hmac.new(secret, body, hashlib.sha256).digest()
    return f"{_b64(body)}.{_b64(sig)}"


def verify_unsubscribe_token(secret: bytes, token: str, now: int | None = None) -> str | None:
    try:
        body_s, sig_s = token.split(".", 1)
        body, sig = _unb64(body_s), _unb64(sig_s)
    except (ValueError, TypeError):
        return None
    if not hmac.compare_digest(hmac.new(secret, body, hashlib.sha256).digest(), sig):
        return None
    try:
        email, ts = body.decode().rsplit("|", 1)
        ts_i = int(ts)
    except ValueError:
        return None
    cur = int(now if now is not None else time.time())
    if ts_i > cur + 300 or cur - ts_i > TOKEN_TTL_SECONDS:
        return None
    return email
