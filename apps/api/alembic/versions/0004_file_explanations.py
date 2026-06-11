"""Create file_explanations table for ELI5 cache (F-file-eli5).

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "file_explanations",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("repo_id", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("explanation_source", sa.Text(), nullable=False),
        sa.Column("explanation_model", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_file_explanations_repo_id", "file_explanations", ["repo_id"])
    op.create_unique_constraint(
        "uq_file_explanation_key",
        "file_explanations",
        ["repo_id", "path", "content_hash"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_file_explanation_key", "file_explanations")
    op.drop_index("ix_file_explanations_repo_id", table_name="file_explanations")
    op.drop_table("file_explanations")
