"""Phase 3 Kubespray compatibility: kubespray_releases, compat_entries

Revision ID: 0008_kubespray_compat
Revises: 0007_security_advisories
Create Date: 2026-11-30

Additive only (new tables).
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0008_kubespray_compat"
down_revision = "0007_security_advisories"
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "kubespray_releases",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tag", sa.String(32), nullable=False),
        sa.Column("sha", sa.String(40), nullable=False),
        sa.Column("released_at", TZ, nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("collected_at", TZ, nullable=False),
        sa.Column("gaps", sa.JSON(), nullable=False),
        sa.Column("approved_at", TZ, nullable=True),
        sa.Column("approved_by", sa.String(64), nullable=True),
        sa.Column("unpublished_at", TZ, nullable=True),
        sa.Column("validated_at", TZ, nullable=True),
        sa.Column("validated_by", sa.String(64), nullable=True),
        sa.Column("validation_note", sa.String(200), nullable=True),
        sa.UniqueConstraint("tag", "sha", name="uq_kubespray_tag_sha"),
    )
    op.create_table(
        "compat_entries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("release_id", sa.Uuid(), sa.ForeignKey("kubespray_releases.id"), nullable=False),
        sa.Column("component", sa.String(32), nullable=False),
        sa.Column("relation", sa.String(12), nullable=False),
        sa.Column("version", sa.String(64), nullable=True),
        sa.Column("version_max", sa.String(64), nullable=True),
        sa.Column("variable", sa.String(64), nullable=False),
        sa.Column("expression", sa.Text(), nullable=True),
        sa.Column("file_path", sa.String(200), nullable=True),
        sa.Column("line", sa.Integer(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.CheckConstraint("relation in ('default','supported')", name="ck_compat_relation"),
        sa.UniqueConstraint("release_id", "component", "relation", name="uq_compat_entry"),
    )


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    op.drop_table("compat_entries")
    op.drop_table("kubespray_releases")
