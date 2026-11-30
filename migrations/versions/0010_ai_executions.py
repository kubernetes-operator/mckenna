"""Phase 5 AI gateway: ai_executions

Revision ID: 0010_ai_executions
Revises: 0009_report_studio
Create Date: 2026-11-30

Additive only (new table).
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0010_ai_executions"
down_revision = "0009_report_studio"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_executions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("task", sa.String(32), nullable=False),
        sa.Column("report_id", sa.Uuid(), sa.ForeignKey("reports.id"), nullable=True),
        sa.Column("block_key", sa.String(32), nullable=True),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("output", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("problems", sa.JSON(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("request_id", sa.String(128), nullable=True),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    op.drop_table("ai_executions")
