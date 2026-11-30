"""Lifecycle 공개 취소: unpublished_at + unpublished_by

Revision ID: 0005_lifecycle_unpublish
Revises: 0004_lifecycle_approval
Create Date: 2026-11-30

Additive only. Existing rows are unaffected (NULL = not unpublished).
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0005_lifecycle_unpublish"
down_revision = "0004_lifecycle_approval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("lifecycle_records") as b:
        b.add_column(sa.Column("unpublished_at", sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column("unpublished_by", sa.String(64), nullable=True))


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    with op.batch_alter_table("lifecycle_records") as b:
        b.drop_column("unpublished_by")
        b.drop_column("unpublished_at")
