"""Add upstream_diff_cache JSONB column to repos (gitto/sem-semantic-diff GIT-ADR-019).

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("repos", sa.Column("upstream_diff_cache", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("repos", "upstream_diff_cache")
