"""Phase 4 security: advisories, advisory_revisions, app_settings

Revision ID: 0007_security_advisories
Revises: 0006_versions_jobs
Create Date: 2026-11-30

Additive only (new tables).
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0007_security_advisories"
down_revision = "0006_versions_jobs"
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "advisories",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("issuer", sa.String(64), nullable=False),
        sa.Column("advisory_id", sa.String(64), nullable=False),
        sa.Column("product_id", sa.Uuid(), sa.ForeignKey("products.id"), nullable=True),
        sa.Column("cves", sa.JSON(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(16), nullable=True),
        sa.Column("cvss_vector", sa.String(200), nullable=True),
        sa.Column("cvss_score", sa.Float(), nullable=True),
        sa.Column("kev", sa.Boolean(), nullable=False),
        sa.Column("kev_added", sa.Date(), nullable=True),
        sa.Column("priority", sa.String(8), nullable=False),
        sa.Column("status", sa.String(16), nullable=True),
        sa.Column("affected", sa.JSON(), nullable=False),
        sa.Column("published_at", TZ, nullable=True),
        sa.Column("vendor_updated_at", TZ, nullable=True),
        sa.Column("withdrawn_at", TZ, nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("source_snapshots.id"), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("first_seen_at", TZ, nullable=False),
        sa.Column("last_seen_at", TZ, nullable=False),
        sa.Column("revised_at", TZ, nullable=True),
        sa.Column("approved_at", TZ, nullable=True),
        sa.Column("approved_by", sa.String(64), nullable=True),
        sa.Column("approved_hash", sa.String(64), nullable=True),
        sa.Column("published_snapshot", sa.JSON(), nullable=True),
        sa.Column("unpublished_at", TZ, nullable=True),
        sa.UniqueConstraint("issuer", "advisory_id", name="uq_advisories_issuer_id"),
    )
    op.create_table(
        "advisory_revisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("advisory_id", sa.Uuid(), sa.ForeignKey("advisories.id"), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("previous_hash", sa.String(64), nullable=True),
        sa.Column("changed", sa.JSON(), nullable=False),
        sa.Column("observed_at", TZ, nullable=False),
        sa.Column("evidence_id", sa.Uuid(), sa.ForeignKey("source_snapshots.id"), nullable=True),
    )
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=True),
        sa.Column("updated_at", TZ, nullable=False),
    )


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    op.drop_table("app_settings")
    op.drop_table("advisory_revisions")
    op.drop_table("advisories")
