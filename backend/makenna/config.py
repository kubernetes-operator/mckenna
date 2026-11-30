"""Environment-driven settings. Safe defaults: mail OFF, mock transport, no auto send.

Secrets are never read into settings objects that are serialized to API/logs; only
*references* (env var names / Secret keys) are kept. See docs/08 and AGENTS.md.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    database_url: str
    mail_enabled: bool
    mail_auto_send: bool
    mail_transport: str  # mock | smtp_relay | sendmail
    smtp_host: str
    smtp_port: int
    smtp_tls_mode: str  # starttls | implicit
    smtp_username_ref: str  # env var NAME holding the username
    smtp_password_ref: str  # env var NAME holding the password
    mail_from: str
    mail_reply_to: str
    sendmail_path: str
    eos_history_years: int
    unsubscribe_secret_ref: str
    allow_real_mail: bool  # extra explicit opt-in for tests/ops; default False
    users_file: str = ""  # MAKENNA_USERS_FILE: file-login accounts (operator-managed)
    session_secret_ref: str = "MAKENNA_SESSION_SECRET"  # env var NAME, value never stored here
    session_ttl_seconds: int = 8 * 3600
    cookie_secure: bool = True  # set MAKENNA_COOKIE_SECURE=false only for plain-http local dev
    trusted_proxies: str = ""  # MAKENNA_TRUSTED_PROXIES: peers whose X-Forwarded-For is honoured (default none)
    api_rate_per_minute: int = 600  # MAKENNA_API_RATE_PER_MINUTE per client IP; 0 disables
    lifecycle_sources: str = ""  # MAKENNA_LIFECYCLE_SOURCES: official EOS sources to fetch ("all" / list / empty=off)
    collect_schedule: str = ""  # MAKENNA_COLLECT_SCHEDULE: human-readable schedule of the periodic collector (display only)
    object_dir: str = ""  # MAKENNA_OBJECT_DIR: local object store (logos, source snapshots); empty = in-memory

    @classmethod
    def from_env(cls) -> "Settings":
        transport = os.environ.get("MAIL_TRANSPORT", "mock").strip() or "mock"
        if transport == "smtp":
            transport = "smtp_relay"
        return cls(
            database_url=os.environ.get("DATABASE_URL", "").strip() or "sqlite:///./makenna-dev.db",
            mail_enabled=_bool("MAIL_ENABLED", False),
            mail_auto_send=_bool("MAIL_AUTO_SEND", False),
            mail_transport=transport,
            smtp_host=os.environ.get("SMTP_HOST", "").strip(),
            smtp_port=_int("SMTP_PORT", 587),
            smtp_tls_mode=os.environ.get("SMTP_TLS_MODE", "starttls").strip() or "starttls",
            smtp_username_ref="SMTP_USERNAME",
            smtp_password_ref="SMTP_PASSWORD",
            mail_from=os.environ.get("MAIL_FROM", "").strip(),
            mail_reply_to=os.environ.get("MAIL_REPLY_TO", "").strip(),
            sendmail_path=os.environ.get("SENDMAIL_PATH", "/usr/sbin/sendmail").strip(),
            eos_history_years=_int("EOS_HISTORY_YEARS", 5),
            unsubscribe_secret_ref="MAIL_UNSUBSCRIBE_SECRET",
            allow_real_mail=_bool("MAKENNA_ALLOW_REAL_MAIL", False),
            users_file=os.environ.get("MAKENNA_USERS_FILE", "").strip(),
            session_ttl_seconds=_int("MAKENNA_SESSION_TTL_SECONDS", 8 * 3600),
            cookie_secure=_bool("MAKENNA_COOKIE_SECURE", True),
            trusted_proxies=os.environ.get("MAKENNA_TRUSTED_PROXIES", "").strip(),
            api_rate_per_minute=_int("MAKENNA_API_RATE_PER_MINUTE", 600),
            lifecycle_sources=os.environ.get("MAKENNA_LIFECYCLE_SOURCES", "").strip(),
            object_dir=os.environ.get("MAKENNA_OBJECT_DIR", "").strip(),
            collect_schedule=os.environ.get("MAKENNA_COLLECT_SCHEDULE", "").strip()[:100],
        )
