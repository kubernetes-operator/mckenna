"""Lifecycle manual entry: entry_method (auto|manual) + entered_by

Revision ID: 0003_lifecycle_manual_entry
Revises: 0002_v03_branding_mail_lifecycle
Create Date: 2026-11-29

Additive only. Existing rows become entry_method='auto' (they were all written by adapters).
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0003_lifecycle_manual_entry"
down_revision = "0002_v03_branding_mail_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("lifecycle_records") as b:
        b.add_column(sa.Column("entry_method", sa.String(8), nullable=False, server_default="auto"))
        b.add_column(sa.Column("entered_by", sa.String(64), nullable=True))
        b.create_check_constraint("ck_lifecycle_entry_method", "entry_method in ('auto','manual')")


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    with op.batch_alter_table("lifecycle_records") as b:
        b.drop_constraint("ck_lifecycle_entry_method", type_="check")
        b.drop_column("entered_by")
        b.drop_column("entry_method")
