"""회사 이미지 (report block pictures): company_images

Revision ID: 0013_company_images
Revises: 0012_news_items
Create Date: 2026-12-04

Additive only (new table). Image bytes live in the object store under company-images/<sha256>.
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0013_company_images"
down_revision = "0012_news_items"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "company_images",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("object_key", sa.String(255), nullable=False),
        sa.Column("mime", sa.String(32), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(80), nullable=False),
        sa.Column("credit", sa.String(200), nullable=False),
        sa.Column("uploaded_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    if os.environ.get("MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError("destructive downgrade refused; set MAKENNA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 after backup")
    op.drop_table("company_images")
