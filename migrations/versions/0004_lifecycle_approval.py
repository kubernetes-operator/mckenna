"""Lifecycle publication approval: approved_at + approved_by

Revision ID: 0004_lifecycle_approval
Revises: 0003_lifecycle_manual_entry
Create Date: 2026-11-30

Additive only. Existing rows start unapproved (auto publish OFF): the public EOS page shows
nothing until an admin approves records in 관리자 > EOS / Lifecycle.
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0004_lifecycle_approval"
down_revision = "0003_lifecycle_manual_entry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("lifecycle_records") as b:
        b.add_column(sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column("approved_by", sa.String(64), nullable=True))


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    with op.batch_alter_table("lifecycle_records") as b:
        b.drop_column("approved_by")
        b.drop_column("approved_at")
