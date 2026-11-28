"""core baseline (minimal Phase 1~3 tables referenced by v0.3)

Revision ID: 0001_core_baseline
Revises:
Create Date: 2026-11-28
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0001_core_baseline"
down_revision = None
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("oidc_sub", sa.String(255), nullable=False, unique=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.CheckConstraint("role in ('viewer','editor','publisher','admin')", name="ck_users_role"),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("actor", sa.String(255), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("target", sa.String(255), nullable=False),
        sa.Column("at", TZ, nullable=False),
        sa.Column("meta", sa.JSON, nullable=False),
    )
    op.create_table(
        "products",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("slug", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False),
    )
    op.create_table(
        "sources",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("product_id", sa.Uuid, sa.ForeignKey("products.id"), nullable=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("adapter", sa.String(64), nullable=False),
        sa.Column("interval", sa.String(32), nullable=True),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("trust", sa.String(16), nullable=False),
        sa.Column("last_success", TZ, nullable=True),
    )
    op.create_table(
        "source_snapshots",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("source_id", sa.Uuid, sa.ForeignKey("sources.id"), nullable=False),
        sa.Column("final_url", sa.Text, nullable=False),
        sa.Column("retrieved_at", TZ, nullable=False),
        sa.Column("published_at", TZ, nullable=True),
        sa.Column("updated_at", TZ, nullable=True),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.Column("object_key", sa.Text, nullable=True),
        sa.Column("parser_version", sa.String(32), nullable=False),
        sa.Column("http_status", sa.Integer, nullable=True),
    )
    op.create_table(
        "product_versions",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("product_id", sa.Uuid, sa.ForeignKey("products.id"), nullable=False),
        sa.Column("raw_version", sa.String(64), nullable=False),
        sa.Column("normalized_version", sa.String(64), nullable=False),
        sa.Column("branch", sa.String(64), nullable=True),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("release_at", TZ, nullable=True),
        sa.Column("evidence_id", sa.Uuid, sa.ForeignKey("source_snapshots.id"), nullable=True),
        sa.UniqueConstraint("product_id", "normalized_version", "channel", name="uq_product_versions"),
    )
    op.create_table(
        "lifecycle_records",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("product_id", sa.Uuid, sa.ForeignKey("products.id"), nullable=False),
        sa.Column("product_version_id", sa.Uuid, sa.ForeignKey("product_versions.id"), nullable=True),
        sa.Column("branch", sa.String(64), nullable=False),
        sa.Column("phase", sa.String(24), nullable=False),
        sa.Column("end_date", sa.Date, nullable=True),
        sa.Column("precision", sa.String(8), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("policy", sa.Text, nullable=True),
        sa.Column("evidence_id", sa.Uuid, sa.ForeignKey("source_snapshots.id"), nullable=True),
        sa.Column("evidence_url", sa.Text, nullable=True),
        sa.Column("verified_at", TZ, nullable=True),
        sa.Column("recorded_at", TZ, nullable=False),
    )
    op.create_table(
        "reports",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("issue_key", sa.String(64), nullable=False, unique=True),
    )
    op.create_table(
        "report_revisions",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("report_id", sa.Uuid, sa.ForeignKey("reports.id"), nullable=False),
        sa.Column("revision_no", sa.Integer, nullable=False),
        sa.Column("snapshot_manifest", sa.JSON, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("author", sa.String(255), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.UniqueConstraint("report_id", "revision_no", name="uq_report_revisions"),
    )
    op.create_table(
        "publications",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("report_id", sa.Uuid, sa.ForeignKey("reports.id"), nullable=False),
        sa.Column("revision_id", sa.Uuid, sa.ForeignKey("report_revisions.id"), nullable=False),
        sa.Column("slug", sa.String(128), nullable=False, unique=True),
        sa.Column("published_at", TZ, nullable=False),
        sa.Column("html_key", sa.Text, nullable=True),
        sa.Column("pdf_key", sa.Text, nullable=True),
        sa.Column("md_key", sa.Text, nullable=True),
        sa.Column("supersedes_id", sa.Uuid, sa.ForeignKey("publications.id"), nullable=True),
        sa.Column("withdrawn_at", TZ, nullable=True),
    )


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    for t in ("publications", "report_revisions", "reports", "lifecycle_records", "product_versions",
              "source_snapshots", "sources", "products", "audit_logs", "users"):
        op.drop_table(t)
