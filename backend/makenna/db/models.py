"""SQLAlchemy models.

0001 baseline = minimal Phase 1~3 core needed as FK targets for v0.3.
0002 v0.3     = branding, mail, lifecycle history extensions (docs/08, docs/09).

Portable types (Uuid, DateTime(timezone=True), JSON) so unit tests run on SQLite;
production target is PostgreSQL.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


# --------------------------------------------------------------------------- 0001 baseline
class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _pk()
    oidc_sub: Mapped[str] = mapped_column(String(255), unique=True)
    role: Mapped[str] = mapped_column(String(16))  # viewer/editor/publisher/admin
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (CheckConstraint("role in ('viewer','editor','publisher','admin')", name="ck_users_role"),)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[uuid.UUID] = _pk()
    actor: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(255))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[uuid.UUID] = _pk()
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    category: Mapped[str] = mapped_column(String(32))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[uuid.UUID] = _pk()
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(32))
    url: Mapped[str] = mapped_column(Text)
    adapter: Mapped[str] = mapped_column(String(64))
    interval: Mapped[str | None] = mapped_column(String(32), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    trust: Mapped[str] = mapped_column(String(16), default="official")
    last_success: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SourceSnapshot(Base):
    __tablename__ = "source_snapshots"
    id: Mapped[uuid.UUID] = _pk()
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"))
    final_url: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hash: Mapped[str] = mapped_column(String(64))
    object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    parser_version: Mapped[str] = mapped_column(String(32))
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ProductVersion(Base):
    __tablename__ = "product_versions"
    id: Mapped[uuid.UUID] = _pk()
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    raw_version: Mapped[str] = mapped_column(String(64))
    normalized_version: Mapped[str] = mapped_column(String(64))
    branch: Mapped[str | None] = mapped_column(String(64), nullable=True)
    channel: Mapped[str] = mapped_column(String(16), default="stable")
    release_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_snapshots.id"), nullable=True)
    # ---- 0006: version tracking (Phase 2). Official release page + last check; publication approval
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    unpublished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (UniqueConstraint("product_id", "normalized_version", "channel", name="uq_product_versions"),)


class JobRun(Base):  # 0006 — collection runs other than EOS (versions, security, kubespray ...)
    __tablename__ = "job_runs"
    id: Mapped[uuid.UUID] = _pk()
    job_type: Mapped[str] = mapped_column(String(32))
    trigger: Mapped[str] = mapped_column(String(16))  # manual / scheduled / cli
    triggered_by: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="running")
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        CheckConstraint("trigger in ('manual','scheduled','cli')", name="ck_job_runs_trigger"),
        CheckConstraint("status in ('running','succeeded','partial','failed')", name="ck_job_runs_status"),
    )


class LifecycleBackfillRun(Base):  # 0002
    __tablename__ = "lifecycle_backfill_runs"
    id: Mapped[uuid.UUID] = _pk()
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    mode: Mapped[str] = mapped_column(String(16))  # initial/incremental/manual
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    range_start: Mapped[date] = mapped_column(Date)
    range_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    source_coverage: Mapped[dict] = mapped_column(JSON, default=dict)
    gaps: Mapped[list] = mapped_column(JSON, default=list)
    records_added: Mapped[int] = mapped_column(Integer, default=0)
    records_revised: Mapped[int] = mapped_column(Integer, default=0)
    records_unchanged: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    triggered_by: Mapped[str] = mapped_column(String(255))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        CheckConstraint("mode in ('initial','incremental','manual')", name="ck_backfill_mode"),
        CheckConstraint("status in ('queued','running','succeeded','partial','failed','canceled')", name="ck_backfill_status"),
        CheckConstraint("range_start <= range_end", name="ck_backfill_range"),
    )


class LifecycleRecord(Base):
    """Append-only. A change creates a new row and sets superseded_by_id on the old one.

    Never deleted (long-term retention; 5y is only the default *search* window).
    """
    __tablename__ = "lifecycle_records"
    id: Mapped[uuid.UUID] = _pk()
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    product_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("product_versions.id"), nullable=True)
    branch: Mapped[str] = mapped_column(String(64))  # release line / version label
    phase: Mapped[str] = mapped_column(String(24))
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    precision: Mapped[str] = mapped_column(String(8), default="day")  # day/month/year
    status: Mapped[str] = mapped_column(String(16), default="unknown")
    policy: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_snapshots.id"), nullable=True)
    evidence_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # ---- 0002 extensions
    date_kind: Mapped[str] = mapped_column(String(10), default="unknown")  # actual/planned/observed/unknown
    provenance: Mapped[str] = mapped_column(String(12), default="unknown")  # official/calculated/unknown
    edition: Mapped[str | None] = mapped_column(String(64), nullable=True)
    distribution: Mapped[str | None] = mapped_column(String(64), nullable=True)
    support_conditions: Mapped[str | None] = mapped_column(Text, nullable=True)
    calculation_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lifecycle_records.id"), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    backfill_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lifecycle_backfill_runs.id"), nullable=True)
    # ---- 0003: manual entry of official dates (e.g. RHEL, whose site terms forbid automated retrieval)
    entry_method: Mapped[str] = mapped_column(String(8), default="auto", server_default="auto")  # auto | manual
    entered_by: Mapped[str | None] = mapped_column(String(64), nullable=True)  # who typed it (never public)
    # ---- 0004: publication approval (auto publish OFF). Public pages show, per lifecycle key, the
    # newest *approved* revision; a new revision stays pending until an admin approves it.
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)  # never public
    # ---- 0005: 공개 취소. Set on every approved revision of the key, so nothing older resurfaces;
    # approving the current revision again re-publishes it. Approval history is kept.
    unpublished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    unpublished_by: Mapped[str | None] = mapped_column(String(64), nullable=True)  # never public
    __table_args__ = (
        CheckConstraint("entry_method in ('auto','manual')", name="ck_lifecycle_entry_method"),
        CheckConstraint(
            "phase in ('general','security','extended','eol','eos')", name="ck_lifecycle_phase"),
        CheckConstraint("date_kind in ('actual','planned','observed','unknown')", name="ck_lifecycle_date_kind"),
        CheckConstraint("provenance in ('official','calculated','unknown')", name="ck_lifecycle_provenance"),
        CheckConstraint("provenance <> 'unknown' OR end_date IS NULL", name="ck_lifecycle_unknown_no_date"),
        CheckConstraint("provenance <> 'official' OR evidence_url IS NOT NULL", name="ck_lifecycle_official_evidence"),
        CheckConstraint("provenance <> 'calculated' OR calculation_basis IS NOT NULL", name="ck_lifecycle_calc_basis"),
    )


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[uuid.UUID] = _pk()
    kind: Mapped[str] = mapped_column(String(16))  # weekly/security
    issue_key: Mapped[str] = mapped_column(String(64), unique=True)
    # ---- 0009
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=utcnow)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ReportRevision(Base):
    __tablename__ = "report_revisions"
    id: Mapped[uuid.UUID] = _pk()
    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("reports.id"))
    revision_no: Mapped[int] = mapped_column(Integer)
    snapshot_manifest: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    author: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    content_hash: Mapped[str] = mapped_column(String(64))
    # ---- 0009: Report Studio
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)  # what changed in this revision
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (UniqueConstraint("report_id", "revision_no", name="uq_report_revisions"),)


class BrandingRevision(Base):  # 0002 — immutable
    __tablename__ = "branding_revisions"
    id: Mapped[uuid.UUID] = _pk()
    company_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    logo_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    logo_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    logo_mime: Mapped[str | None] = mapped_column(String(32), nullable=True)
    logo_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    logo_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BrandingSettings(Base):  # 0002 — singleton row id=1
    __tablename__ = "branding_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    current_revision_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("branding_revisions.id"), nullable=True)
    show_on_portal: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (CheckConstraint("id = 1", name="ck_branding_singleton"),)


class Publication(Base):
    __tablename__ = "publications"
    id: Mapped[uuid.UUID] = _pk()
    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("reports.id"))
    revision_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("report_revisions.id"))
    slug: Mapped[str] = mapped_column(String(128), unique=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    html_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    pdf_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    md_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("publications.id"), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 0002: NULL = no company info -> v0.2 header
    branding_revision_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("branding_revisions.id"), nullable=True)
    # ---- 0009
    published_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pdf_pages: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = PDF not generated


# --------------------------------------------------------------------------- 0002 mail
class MailSettings(Base):  # singleton id=1; password never stored, only secret_ref
    __tablename__ = "mail_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_send: Mapped[bool] = mapped_column(Boolean, default=False)
    transport: Mapped[str] = mapped_column(String(16), default="mock")
    host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    port: Mapped[int] = mapped_column(Integer, default=587)
    tls_mode: Mapped[str] = mapped_column(String(10), default="starttls")
    sender_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    sender_address: Mapped[str | None] = mapped_column(String(254), nullable=True)
    reply_to: Mapped[str | None] = mapped_column(String(254), nullable=True)
    secret_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sendmail_path: Mapped[str] = mapped_column(String(255), default="/usr/sbin/sendmail")
    attach_pdf: Mapped[bool] = mapped_column(Boolean, default=False)
    logo_mode: Mapped[str] = mapped_column(String(8), default="cid")
    rate_per_minute: Mapped[int] = mapped_column(Integer, default=60)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_mail_settings_singleton"),
        CheckConstraint("transport in ('mock','smtp_relay','sendmail')", name="ck_mail_transport"),
        CheckConstraint("tls_mode in ('starttls','implicit')", name="ck_mail_tls_mode"),
        CheckConstraint("logo_mode in ('cid','url','none')", name="ck_mail_logo_mode"),
    )


class Recipient(Base):
    __tablename__ = "recipients"
    id: Mapped[uuid.UUID] = _pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)  # normalized
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    consent_status: Mapped[str] = mapped_column(String(14), default="pending")
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="manual")  # manual/csv
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        CheckConstraint("consent_status in ('pending','subscribed','unsubscribed')", name="ck_recipient_consent"),
    )


class RecipientGroup(Base):
    __tablename__ = "recipient_groups"
    id: Mapped[uuid.UUID] = _pk()
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(10))  # weekly/security/test
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (CheckConstraint("kind in ('weekly','security','test')", name="ck_group_kind"),)


class RecipientGroupMembership(Base):
    __tablename__ = "recipient_group_memberships"
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("recipient_groups.id", ondelete="CASCADE"), primary_key=True)
    recipient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("recipients.id", ondelete="CASCADE"), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MailSuppression(Base):
    __tablename__ = "mail_suppressions"
    id: Mapped[uuid.UUID] = _pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)
    reason: Mapped[str] = mapped_column(String(16))  # unsubscribe/bounce/manual
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MailCampaign(Base):
    __tablename__ = "mail_campaigns"
    id: Mapped[uuid.UUID] = _pk()
    publication_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("publications.id"))
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("recipient_groups.id"))
    mode: Mapped[str] = mapped_column(String(10))  # test/production
    transport: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="pending_approval")
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    requested_by: Mapped[str] = mapped_column(String(255))
    approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expected_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        CheckConstraint("mode in ('test','production')", name="ck_campaign_mode"),
        CheckConstraint(
            "status in ('pending_approval','approved','queued','sending','completed','partial','canceled')",
            name="ck_campaign_status"),
    )


class MailOutbox(Base):
    __tablename__ = "mail_outbox"
    id: Mapped[uuid.UUID] = _pk()
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mail_campaigns.id"))
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("recipients.id"), nullable=True)
    recipient_email: Mapped[str] = mapped_column(String(254))
    message_id: Mapped[str] = mapped_column(String(255), unique=True)
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True)  # sha256(publication|email|mode)
    status: Mapped[str] = mapped_column(String(12), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        UniqueConstraint("campaign_id", "recipient_email", name="uq_outbox_campaign_recipient"),
        CheckConstraint(
            "status in ('queued','sending','accepted','failed','unknown','suppressed','bounced')",
            name="ck_outbox_status"),
    )


class MailAttempt(Base):
    __tablename__ = "mail_attempts"
    id: Mapped[uuid.UUID] = _pk()
    outbox_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mail_outbox.id"))
    attempt_no: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str] = mapped_column(String(12))  # accepted/temporary/permanent/unknown
    smtp_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("outbox_id", "attempt_no", name="uq_attempt_no"),)


class Advisory(Base):  # 0007 — one row per (issuer, advisory_id); changes kept in advisory_revisions
    __tablename__ = "advisories"
    id: Mapped[uuid.UUID] = _pk()
    issuer: Mapped[str] = mapped_column(String(64))  # kubernetes / github:<owner/repo>
    advisory_id: Mapped[str] = mapped_column(String(64))  # CVE-... / GHSA-...
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    cves: Mapped[list] = mapped_column(JSON, default=list)
    title: Mapped[str] = mapped_column(Text)
    severity: Mapped[str | None] = mapped_column(String(16), nullable=True)  # critical/high/medium/low
    cvss_vector: Mapped[str | None] = mapped_column(String(200), nullable=True)
    cvss_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    kev: Mapped[bool] = mapped_column(Boolean, default=False)  # CISA Known Exploited Vulnerabilities
    kev_added: Mapped[date | None] = mapped_column(Date, nullable=True)
    priority: Mapped[str] = mapped_column(String(8), default="pending")  # P0..P3 / pending
    status: Mapped[str | None] = mapped_column(String(16), nullable=True)  # vendor status (fixed/open)
    affected: Mapped[list] = mapped_column(JSON, default=list)  # [{package, range, patched}]
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    vendor_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_url: Mapped[str] = mapped_column(Text)
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_snapshots.id"), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revised_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # publication: the public page shows the snapshot taken at approval time (not later revisions)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    published_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    unpublished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (UniqueConstraint("issuer", "advisory_id", name="uq_advisories_issuer_id"),)


class AdvisoryRevision(Base):  # 0007 — append-only change log of an advisory
    __tablename__ = "advisory_revisions"
    id: Mapped[uuid.UUID] = _pk()
    advisory_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("advisories.id"))
    content_hash: Mapped[str] = mapped_column(String(64))
    previous_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    changed: Mapped[list] = mapped_column(JSON, default=list)  # field names
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_snapshots.id"), nullable=True)


class AppSetting(Base):  # 0007 — small operator toggles (e.g. security_watch)
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class KubesprayRelease(Base):  # 0008 — one row per (tag, commit sha); content is fixed by the sha
    __tablename__ = "kubespray_releases"
    id: Mapped[uuid.UUID] = _pk()
    tag: Mapped[str] = mapped_column(String(32))
    sha: Mapped[str] = mapped_column(String(40))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_url: Mapped[str] = mapped_column(Text)  # release page
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    gaps: Mapped[list] = mapped_column(JSON, default=list)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    unpublished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # 내부 검증 (manual)
    validated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    validation_note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    __table_args__ = (UniqueConstraint("tag", "sha", name="uq_kubespray_tag_sha"),)


class CompatEntry(Base):  # 0008 — component version per Kubespray release (default / supported range)
    __tablename__ = "compat_entries"
    id: Mapped[uuid.UUID] = _pk()
    release_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("kubespray_releases.id"))
    component: Mapped[str] = mapped_column(String(32))
    relation: Mapped[str] = mapped_column(String(12))  # default / supported
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)  # None = Unknown (not resolvable)
    version_max: Mapped[str | None] = mapped_column(String(64), nullable=True)  # supported range upper bound
    variable: Mapped[str] = mapped_column(String(64))
    expression: Mapped[str | None] = mapped_column(Text, nullable=True)  # raw value when not resolved
    file_path: Mapped[str | None] = mapped_column(String(200), nullable=True)
    line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)  # github blob at sha #Lline
    __table_args__ = (
        CheckConstraint("relation in ('default','supported')", name="ck_compat_relation"),
        UniqueConstraint("release_id", "component", "relation", name="uq_compat_entry"),
    )


class AiExecution(Base):  # 0010 — every AI call (or mock) is recorded; outputs are suggestions only
    __tablename__ = "ai_executions"
    id: Mapped[uuid.UUID] = _pk()
    provider: Mapped[str] = mapped_column(String(16))  # mock / anthropic
    model: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(32))
    task: Mapped[str] = mapped_column(String(32))  # topic / block_text
    report_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("reports.id"), nullable=True)
    block_key: Mapped[str | None] = mapped_column(String(32), nullable=True)
    input_hash: Mapped[str] = mapped_column(String(64))
    output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(16))  # ok / rejected / refused / error
    problems: Mapped[list] = mapped_column(JSON, default=list)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Notification(Base):  # 0011 — in-app alerts for admins (new urgent advisories, failed collections, drafts)
    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = _pk()
    kind: Mapped[str] = mapped_column(String(32))  # security_urgent / collection_failed / weekly_draft
    level: Mapped[str] = mapped_column(String(8), default="info")  # urgent / warn / info
    title: Mapped[str] = mapped_column(String(300))
    link: Mapped[str | None] = mapped_column(String(200), nullable=True)  # in-app path only
    dedupe_key: Mapped[str] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    read_by: Mapped[str | None] = mapped_column(String(64), nullable=True)


class NewsItem(Base):  # 0012 — tech news for topic discovery only (never a fact source)
    __tablename__ = "news_items"
    id: Mapped[uuid.UUID] = _pk()
    source: Mapped[str] = mapped_column(String(16))  # hn
    external_id: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(Text, nullable=True)  # article (https only)
    discussion_url: Mapped[str] = mapped_column(Text)
    points: Mapped[int] = mapped_column(Integer, default=0)
    comments: Mapped[int] = mapped_column(Integer, default=0)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_news_source_id"),)


class CompanyImage(Base):  # 0013 — 회사 이미지: pictures an editor attaches to a report block
    __tablename__ = "company_images"
    id: Mapped[uuid.UUID] = _pk()
    sha256: Mapped[str] = mapped_column(String(64), unique=True)  # of the re-encoded bytes (content address)
    object_key: Mapped[str] = mapped_column(String(255))
    mime: Mapped[str] = mapped_column(String(32))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    size_bytes: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(80))  # also the alt text
    credit: Mapped[str] = mapped_column(String(200))  # 출처·권리 표기 (required)
    uploaded_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
