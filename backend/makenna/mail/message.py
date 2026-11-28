"""Address validation and MIME construction with header-injection protection."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import format_datetime

from ..db.models import utcnow

_LOCAL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}$")
_DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")


class MailValidationError(ValueError):
    pass


def _no_ctl(value: str, field: str) -> str:
    if any(c in value for c in "\r\n\x00") or any(ord(c) < 32 and c != "\t" for c in value):
        raise MailValidationError(f"{field}: 제어 문자/개행은 허용되지 않습니다.")
    return value


def normalize_email(raw: str) -> str:
    """Strict, conservative address check (ASCII addr-spec, IDN domains must be punycode). Lower-cased."""
    if raw is None:
        raise MailValidationError("빈 주소")
    value = _no_ctl(raw.strip(), "email")
    if value.count("@") != 1:
        raise MailValidationError(f"잘못된 주소: {value!r}")
    local, domain = value.rsplit("@", 1)
    if not _LOCAL_RE.match(local) or local.startswith((".", "-")) or local.endswith(".") or ".." in local:
        raise MailValidationError(f"잘못된 주소: {value!r}")
    domain = domain.lower()
    if not _DOMAIN_RE.match(domain):
        raise MailValidationError(f"잘못된 주소: {value!r}")
    # case-insensitive dedupe: practically all providers treat local parts case-insensitively
    return f"{local.lower()}@{domain}"


def stable_message_id(publication_id: str, email: str, mode: str, domain: str) -> str:
    """Same publication+recipient+mode => same Message-ID on every retry (dedupe at receiver)."""
    digest = hashlib.sha256(f"{publication_id}|{email}|{mode}".encode()).hexdigest()[:32]
    return f"<{digest}.makenna@{domain}>"


def dedupe_key(publication_id: str, email: str, mode: str) -> str:
    return hashlib.sha256(f"{publication_id}|{email}|{mode}".encode()).hexdigest()


@dataclass(frozen=True)
class RenderedMail:
    subject: str
    html: str
    text: str
    logo_png: bytes | None = None  # attached inline as CID when logo_mode == cid
    pdf: bytes | None = None
    pdf_filename: str = "report.pdf"


def build_message(*, sender_name: str | None, sender_address: str, reply_to: str | None, to: str,
                  message_id: str, mail: RenderedMail, unsubscribe_url: str | None) -> EmailMessage:
    """One message per recipient (individual envelope; no other addresses exposed)."""
    msg = EmailMessage()
    sender = normalize_email(sender_address)
    local, domain = sender.split("@")
    msg["From"] = Address(display_name=_no_ctl(sender_name or "", "sender_name"), username=local, domain=domain)
    rcpt = normalize_email(to)
    rl, rd = rcpt.split("@")
    msg["To"] = Address(username=rl, domain=rd)
    if reply_to:
        rt = normalize_email(reply_to)
        a, b = rt.split("@")
        msg["Reply-To"] = Address(username=a, domain=b)
    msg["Subject"] = _no_ctl(mail.subject, "subject")
    msg["Message-ID"] = _no_ctl(message_id, "message_id")
    msg["Date"] = format_datetime(utcnow())
    if unsubscribe_url:
        msg["List-Unsubscribe"] = f"<{_no_ctl(unsubscribe_url, 'unsubscribe_url')}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(mail.text)
    msg.add_alternative(mail.html, subtype="html")
    if mail.logo_png:
        html_part = msg.get_payload()[1]
        html_part.add_related(mail.logo_png, maintype="image", subtype="png", cid="<brand-logo>")
    if mail.pdf:
        msg.add_attachment(mail.pdf, maintype="application", subtype="pdf", filename=mail.pdf_filename)
    return msg
