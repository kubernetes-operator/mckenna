"""Phase 6 Report Studio: revision note/approval, report creator, publication publisher/pdf pages

Revision ID: 0009_report_studio
Revises: 0008_kubespray_compat
Create Date: 2026-11-30

Additive only.
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0009_report_studio"
down_revision = "0008_kubespray_compat"
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    with op.batch_alter_table("reports") as b:
        b.add_column(sa.Column("created_at", TZ, nullable=True))
        b.add_column(sa.Column("created_by", sa.String(64), nullable=True))
    with op.batch_alter_table("report_revisions") as b:
        b.add_column(sa.Column("note", sa.String(200), nullable=True))
        b.add_column(sa.Column("approved_by", sa.String(64), nullable=True))
        b.add_column(sa.Column("approved_at", TZ, nullable=True))
    with op.batch_alter_table("publications") as b:
        b.add_column(sa.Column("published_by", sa.String(64), nullable=True))
        b.add_column(sa.Column("pdf_pages", sa.Integer(), nullable=True))


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    with op.batch_alter_table("publications") as b:
        b.drop_column("pdf_pages")
        b.drop_column("published_by")
    with op.batch_alter_table("report_revisions") as b:
        b.drop_column("approved_at")
        b.drop_column("approved_by")
        b.drop_column("note")
    with op.batch_alter_table("reports") as b:
        b.drop_column("created_by")
        b.drop_column("created_at")
