"""Phase 2 version tracking: product_versions evidence/approval columns + job_runs

Revision ID: 0006_versions_jobs
Revises: 0005_lifecycle_unpublish
Create Date: 2026-11-30

Additive only.
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0006_versions_jobs"
down_revision = "0005_lifecycle_unpublish"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("product_versions") as b:
        b.add_column(sa.Column("source_url", sa.Text(), nullable=True))
        b.add_column(sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column("approved_by", sa.String(64), nullable=True))
        b.add_column(sa.Column("unpublished_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "job_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("job_type", sa.String(32), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("triggered_by", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("trigger in ('manual','scheduled','cli')", name="ck_job_runs_trigger"),
        sa.CheckConstraint("status in ('running','succeeded','partial','failed')", name="ck_job_runs_status"),
    )


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    op.drop_table("job_runs")
    with op.batch_alter_table("product_versions") as b:
        for c in ("unpublished_at", "approved_by", "approved_at", "verified_at", "source_url"):
            b.drop_column(c)
