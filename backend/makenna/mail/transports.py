"""Mail transports: Mock (default), SMTP relay (recommended), local sendmail (single server).

Outcome classification drives outbox retry policy:
  accepted   - relay accepted (NOT delivery confirmation)
  temporary  - 4xx / connect refused before DATA: retry with backoff
  permanent  - 5xx / invalid config: no retry
  unknown    - connection lost after DATA started / timeout: NO automatic resend
"""
from __future__ import annotations

import os
import smtplib
import socket
import ssl
import subprocess
from dataclasses import dataclass, field
from email.message import EmailMessage

ACCEPTED, TEMPORARY, PERMANENT, UNKNOWN = "accepted", "temporary", "permanent", "unknown"


class RealMailNotAllowed(RuntimeError):
    """Raised when a non-mock transport is requested without all explicit enables."""


@dataclass
class SendResult:
    outcome: str
    smtp_code: int | None = None
    error: str | None = None


class Transport:
    name = "base"
    is_real = True

    def send(self, msg: EmailMessage, envelope_from: str, rcpt: str) -> SendResult:  # pragma: no cover
        raise NotImplementedError


@dataclass
class MockTransport(Transport):
    """Records messages in memory. Never touches the network."""
    name = "mock"
    is_real = False
    sent: list = field(default_factory=list)
    script: list = field(default_factory=list)  # optional queued SendResults for tests

    def send(self, msg: EmailMessage, envelope_from: str, rcpt: str) -> SendResult:
        self.sent.append((envelope_from, rcpt, msg))
        return self.script.pop(0) if self.script else SendResult(ACCEPTED, 250)


def _safe_err(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    return text[:500]


@dataclass
class SmtpRelayTransport(Transport):
    host: str
    port: int = 587
    tls_mode: str = "starttls"  # starttls | implicit ; plaintext is not offered
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    timeout: float = 30.0
    ssl_context: ssl.SSLContext | None = field(default=None, repr=False)
    name = "smtp_relay"

    def _ctx(self) -> ssl.SSLContext:
        ctx = self.ssl_context or ssl.create_default_context()
        if ctx.verify_mode != ssl.CERT_REQUIRED or not ctx.check_hostname:
            raise RealMailNotAllowed("TLS certificate verification must stay enabled")
        return ctx

    def send(self, msg: EmailMessage, envelope_from: str, rcpt: str) -> SendResult:
        data_started = False
        try:
            ctx = self._ctx()
            if self.tls_mode == "implicit":
                client = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=ctx)
            elif self.tls_mode == "starttls":
                client = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
            else:
                return SendResult(PERMANENT, error=f"unsupported tls_mode {self.tls_mode!r}")
            with client:
                client.ehlo()
                if self.tls_mode == "starttls":
                    if not client.has_extn("starttls"):
                        return SendResult(PERMANENT, error="server does not offer STARTTLS; plaintext fallback disabled")
                    client.starttls(context=ctx)
                    client.ehlo()
                if self.username:
                    client.login(self.username, self.password or "")
                data_started = True
                refused = client.send_message(msg, from_addr=envelope_from, to_addrs=[rcpt])
                if refused:
                    code, text = refused.get(rcpt, (550, b"refused"))
                    return SendResult(PERMANENT if code >= 500 else TEMPORARY, code, str(text)[:500])
                return SendResult(ACCEPTED, 250)
        except smtplib.SMTPRecipientsRefused as exc:
            code, text = next(iter(exc.recipients.values()))
            return SendResult(PERMANENT if code >= 500 else TEMPORARY, code, str(text)[:500])
        except smtplib.SMTPResponseException as exc:
            # explicit server reply => outcome known
            return SendResult(PERMANENT if exc.smtp_code >= 500 else TEMPORARY, exc.smtp_code, _safe_err(exc))
        except ssl.SSLError as exc:
            return SendResult(PERMANENT, error="TLS failure (no plaintext fallback): " + _safe_err(exc))
        except (smtplib.SMTPServerDisconnected, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
            if data_started:
                return SendResult(UNKNOWN, error=_safe_err(exc))
            return SendResult(TEMPORARY, error=_safe_err(exc))
        except RealMailNotAllowed as exc:
            return SendResult(PERMANENT, error=str(exc))


@dataclass
class SendmailTransport(Transport):
    """Local sendmail-compatible binary. Fixed argv, no shell, MIME on stdin, timeout."""
    path: str = "/usr/sbin/sendmail"
    timeout: float = 60.0
    name = "sendmail"

    def argv(self, envelope_from: str, rcpt: str) -> list[str]:
        # -i: dot lines not special; -f: envelope sender; "--" ends options so rcpt can't be an option
        return [self.path, "-i", "-f", envelope_from, "--", rcpt]

    def send(self, msg: EmailMessage, envelope_from: str, rcpt: str) -> SendResult:
        if not os.path.isabs(self.path):
            return SendResult(PERMANENT, error="sendmail path must be absolute")
        if rcpt.startswith("-") or envelope_from.startswith("-"):
            return SendResult(PERMANENT, error="invalid address")
        try:
            proc = subprocess.run(self.argv(envelope_from, rcpt), input=msg.as_bytes(), capture_output=True,
                                  timeout=self.timeout, shell=False, check=False, env={"PATH": "/usr/sbin:/usr/bin:/bin"})
        except subprocess.TimeoutExpired:
            return SendResult(UNKNOWN, error="sendmail timeout")
        except OSError as exc:
            return SendResult(TEMPORARY, error=_safe_err(exc))
        if proc.returncode == 0:
            return SendResult(ACCEPTED)
        # sysexits: 75 EX_TEMPFAIL -> temporary; others permanent
        outcome = TEMPORARY if proc.returncode == 75 else PERMANENT
        return SendResult(outcome, error=f"exit {proc.returncode}: {proc.stderr.decode(errors='replace')[:300]}")


def build_transport(settings_row, env_settings, *, campaign_approved: bool) -> Transport:
    """Return a real transport only when *every* gate is open; otherwise MockTransport.

    Gates: env MAIL_ENABLED, DB mail_settings.enabled, transport != mock, campaign approved.
    """
    transport = settings_row.transport if settings_row else "mock"
    real_requested = transport != "mock"
    if not real_requested:
        return MockTransport()
    if not (env_settings.mail_enabled and settings_row.enabled and campaign_approved):
        raise RealMailNotAllowed("real mail is disabled (MAIL_ENABLED / mail_settings.enabled / approval)")
    if transport == "smtp_relay":
        user = os.environ.get(env_settings.smtp_username_ref) or None
        pwd = os.environ.get(env_settings.smtp_password_ref) or None
        return SmtpRelayTransport(host=settings_row.host or "", port=settings_row.port, tls_mode=settings_row.tls_mode,
                                  username=user, password=pwd)
    if transport == "sendmail":
        from .sendmail_check import is_allowed
        if not is_allowed(settings_row.sendmail_path, env_settings.sendmail_path):
            raise RealMailNotAllowed("sendmail path is not in the operator allowlist (SENDMAIL_PATH)")
        return SendmailTransport(path=settings_row.sendmail_path)
    raise RealMailNotAllowed(f"unknown transport {transport!r}")
