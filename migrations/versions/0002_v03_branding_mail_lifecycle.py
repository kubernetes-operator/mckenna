"""v0.3: branding revisions, mail outbox, recipients/groups, EOS history backfill

Revision ID: 0002_v03_branding_mail_lifecycle
Revises: 0001_core_baseline
Create Date: 2026-11-28

Additive only: new tables, nullable/defaulted new columns. No rows deleted.
Pre-existing dated lifecycle rows (none expected; baseline had no writers) are classified without
inventing data: evidence_url present -> official/actual; absent -> calculated/observed with a
LEGACY review marker in calculation_basis so the row stays visible and auditable.
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0002_v03_branding_mail_lifecycle"
down_revision = "0001_core_baseline"
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)

NO_DELETE_FN = """
CREATE OR REPLACE FUNCTION makenna_lifecycle_no_delete() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'lifecycle_records are retained long-term; deletion is not allowed (append a revision instead)';
END;
$$ LANGUAGE plpgsql;
"""
NO_DELETE_TRG = """
CREATE TRIGGER trg_lifecycle_no_delete BEFORE DELETE ON lifecycle_records
FOR EACH ROW EXECUTE FUNCTION makenna_lifecycle_no_delete();
"""


def upgrade() -> None:
    # ---------------- branding
    op.create_table(
        "branding_revisions",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("company_name", sa.String(120), nullable=True),
        sa.Column("logo_object_key", sa.Text, nullable=True),
        sa.Column("logo_sha256", sa.String(64), nullable=True),
        sa.Column("logo_mime", sa.String(32), nullable=True),
        sa.Column("logo_width", sa.Integer, nullable=True),
        sa.Column("logo_height", sa.Integer, nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
    )
    op.create_table(
        "branding_settings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("current_revision_id", sa.Uuid, sa.ForeignKey("branding_revisions.id"), nullable=True),
        sa.Column("show_on_portal", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("updated_by", sa.String(255), nullable=True),
        sa.Column("updated_at", TZ, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_branding_singleton"),
    )
    with op.batch_alter_table("publications") as b:
        b.add_column(sa.Column("branding_revision_id", sa.Uuid, nullable=True))  # NULL = v0.2 header
        b.create_foreign_key("fk_publications_branding_revision", "branding_revisions",
                             ["branding_revision_id"], ["id"])

    # ---------------- mail
    op.create_table(
        "mail_settings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("auto_send", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("transport", sa.String(16), nullable=False, server_default="mock"),
        sa.Column("host", sa.String(255), nullable=True),
        sa.Column("port", sa.Integer, nullable=False, server_default="587"),
        sa.Column("tls_mode", sa.String(10), nullable=False, server_default="starttls"),
        sa.Column("sender_name", sa.String(120), nullable=True),
        sa.Column("sender_address", sa.String(254), nullable=True),
        sa.Column("reply_to", sa.String(254), nullable=True),
        sa.Column("secret_ref", sa.String(128), nullable=True),
        sa.Column("sendmail_path", sa.String(255), nullable=False, server_default="/usr/sbin/sendmail"),
        sa.Column("attach_pdf", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("logo_mode", sa.String(8), nullable=False, server_default="cid"),
        sa.Column("rate_per_minute", sa.Integer, nullable=False, server_default="60"),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default="5"),
        sa.Column("updated_by", sa.String(255), nullable=True),
        sa.Column("updated_at", TZ, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_mail_settings_singleton"),
        sa.CheckConstraint("transport in ('mock','smtp_relay','sendmail')", name="ck_mail_transport"),
        sa.CheckConstraint("tls_mode in ('starttls','implicit')", name="ck_mail_tls_mode"),
        sa.CheckConstraint("logo_mode in ('cid','url','none')", name="ck_mail_logo_mode"),
    )
    op.create_table(
        "recipients",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("display_name", sa.String(120), nullable=True),
        sa.Column("consent_status", sa.String(14), nullable=False),
        sa.Column("consent_at", TZ, nullable=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.CheckConstraint("consent_status in ('pending','subscribed','unsubscribed')", name="ck_recipient_consent"),
    )
    op.create_table(
        "recipient_groups",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("slug", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.CheckConstraint("kind in ('weekly','security','test')", name="ck_group_kind"),
    )
    op.create_table(
        "recipient_group_memberships",
        sa.Column("group_id", sa.Uuid, sa.ForeignKey("recipient_groups.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("recipient_id", sa.Uuid, sa.ForeignKey("recipients.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("added_at", TZ, nullable=False),
    )
    op.create_table(
        "mail_suppressions",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("reason", sa.String(16), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
    )
    op.create_table(
        "mail_campaigns",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("publication_id", sa.Uuid, sa.ForeignKey("publications.id"), nullable=False),
        sa.Column("group_id", sa.Uuid, sa.ForeignKey("recipient_groups.id"), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("transport", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("requested_by", sa.String(255), nullable=False),
        sa.Column("approved_by", sa.String(255), nullable=True),
        sa.Column("approved_at", TZ, nullable=True),
        sa.Column("expected_count", sa.Integer, nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.CheckConstraint("mode in ('test','production')", name="ck_campaign_mode"),
        sa.CheckConstraint(
            "status in ('pending_approval','approved','queued','sending','completed','partial','canceled')",
            name="ck_campaign_status"),
    )
    op.create_table(
        "mail_outbox",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("campaign_id", sa.Uuid, sa.ForeignKey("mail_campaigns.id"), nullable=False),
        sa.Column("recipient_id", sa.Uuid, sa.ForeignKey("recipients.id"), nullable=True),
        sa.Column("recipient_email", sa.String(254), nullable=False),
        sa.Column("message_id", sa.String(255), nullable=False, unique=True),
        sa.Column("dedupe_key", sa.String(64), nullable=False, unique=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("next_attempt_at", TZ, nullable=True),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("accepted_at", TZ, nullable=True),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
        sa.UniqueConstraint("campaign_id", "recipient_email", name="uq_outbox_campaign_recipient"),
        sa.CheckConstraint(
            "status in ('queued','sending','accepted','failed','unknown','suppressed','bounced')",
            name="ck_outbox_status"),
    )
    op.create_index("ix_mail_outbox_due", "mail_outbox", ["status", "next_attempt_at"])
    op.create_table(
        "mail_attempts",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("outbox_id", sa.Uuid, sa.ForeignKey("mail_outbox.id"), nullable=False),
        sa.Column("attempt_no", sa.Integer, nullable=False),
        sa.Column("started_at", TZ, nullable=False),
        sa.Column("finished_at", TZ, nullable=True),
        sa.Column("outcome", sa.String(12), nullable=False),
        sa.Column("smtp_code", sa.Integer, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.UniqueConstraint("outbox_id", "attempt_no", name="uq_attempt_no"),
    )

    # ---------------- lifecycle history
    op.create_table(
        "lifecycle_backfill_runs",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("job_id", sa.String(64), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("product_id", sa.Uuid, sa.ForeignKey("products.id"), nullable=True),
        sa.Column("range_start", sa.Date, nullable=False),
        sa.Column("range_end", sa.Date, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("source_coverage", sa.JSON, nullable=False),
        sa.Column("gaps", sa.JSON, nullable=False),
        sa.Column("records_added", sa.Integer, nullable=False),
        sa.Column("records_revised", sa.Integer, nullable=False),
        sa.Column("records_unchanged", sa.Integer, nullable=False),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("triggered_by", sa.String(255), nullable=False),
        sa.Column("started_at", TZ, nullable=True),
        sa.Column("finished_at", TZ, nullable=True),
        sa.CheckConstraint("mode in ('initial','incremental','manual')", name="ck_backfill_mode"),
        sa.CheckConstraint("status in ('queued','running','succeeded','partial','failed','canceled')",
                           name="ck_backfill_status"),
        sa.CheckConstraint("range_start <= range_end", name="ck_backfill_range"),
    )
    with op.batch_alter_table("lifecycle_records") as b:
        b.add_column(sa.Column("date_kind", sa.String(10), nullable=False, server_default="unknown"))
        b.add_column(sa.Column("provenance", sa.String(12), nullable=False, server_default="unknown"))
        b.add_column(sa.Column("edition", sa.String(64), nullable=True))
        b.add_column(sa.Column("distribution", sa.String(64), nullable=True))
        b.add_column(sa.Column("support_conditions", sa.Text, nullable=True))
        b.add_column(sa.Column("calculation_basis", sa.Text, nullable=True))
        b.add_column(sa.Column("content_hash", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("superseded_by_id", sa.Uuid, nullable=True))
        b.add_column(sa.Column("withdrawn_at", TZ, nullable=True))
        b.add_column(sa.Column("backfill_run_id", sa.Uuid, nullable=True))
        b.create_foreign_key("fk_lifecycle_superseded_by", "lifecycle_records", ["superseded_by_id"], ["id"])
        b.create_foreign_key("fk_lifecycle_backfill_run", "lifecycle_backfill_runs", ["backfill_run_id"], ["id"])

    # classify legacy dated rows (see module docstring)
    op.execute("UPDATE lifecycle_records SET provenance='official', date_kind='actual' "
               "WHERE end_date IS NOT NULL AND evidence_url IS NOT NULL")
    op.execute("UPDATE lifecycle_records SET provenance='calculated', date_kind='observed', "
               "calculation_basis='LEGACY-PRE-v0.3: evidence missing, requires review' "
               "WHERE end_date IS NOT NULL AND evidence_url IS NULL")

    with op.batch_alter_table("lifecycle_records") as b:
        b.create_check_constraint("ck_lifecycle_phase", "phase in ('general','security','extended','eol','eos')")
        b.create_check_constraint("ck_lifecycle_date_kind", "date_kind in ('actual','planned','observed','unknown')")
        b.create_check_constraint("ck_lifecycle_provenance", "provenance in ('official','calculated','unknown')")
        b.create_check_constraint("ck_lifecycle_unknown_no_date", "provenance <> 'unknown' OR end_date IS NULL")
        b.create_check_constraint("ck_lifecycle_official_evidence", "provenance <> 'official' OR evidence_url IS NOT NULL")
        b.create_check_constraint("ck_lifecycle_calc_basis", "provenance <> 'calculated' OR calculation_basis IS NOT NULL")
    op.create_index("ix_lifecycle_search", "lifecycle_records", ["superseded_by_id", "end_date"])

    if op.get_bind().dialect.name == "postgresql":
        op.execute(NO_DELETE_FN)
        op.execute(NO_DELETE_TRG)


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_lifecycle_no_delete ON lifecycle_records")
        op.execute("DROP FUNCTION IF EXISTS makenna_lifecycle_no_delete()")
    op.drop_index("ix_lifecycle_search", table_name="lifecycle_records")
    with op.batch_alter_table("lifecycle_records") as b:
        for ck in ("ck_lifecycle_calc_basis", "ck_lifecycle_official_evidence", "ck_lifecycle_unknown_no_date",
                   "ck_lifecycle_provenance", "ck_lifecycle_date_kind", "ck_lifecycle_phase"):
            b.drop_constraint(ck, type_="check")
        b.drop_constraint("fk_lifecycle_backfill_run", type_="foreignkey")
        b.drop_constraint("fk_lifecycle_superseded_by", type_="foreignkey")
        for col in ("backfill_run_id", "withdrawn_at", "superseded_by_id", "content_hash", "calculation_basis",
                    "support_conditions", "distribution", "edition", "provenance", "date_kind"):
            b.drop_column(col)
    op.drop_table("lifecycle_backfill_runs")
    op.drop_table("mail_attempts")
    op.drop_index("ix_mail_outbox_due", table_name="mail_outbox")
    for t in ("mail_outbox", "mail_campaigns", "mail_suppressions", "recipient_group_memberships",
              "recipient_groups", "recipients", "mail_settings"):
        op.drop_table(t)
    with op.batch_alter_table("publications") as b:
        b.drop_constraint("fk_publications_branding_revision", type_="foreignkey")
        b.drop_column("branding_revision_id")
    op.drop_table("branding_settings")
    op.drop_table("branding_revisions")
