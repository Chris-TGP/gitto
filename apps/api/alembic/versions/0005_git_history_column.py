"""Add git_history JSONB column to repos table (gitto/history-persist-backend).

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("repos", sa.Column("git_history", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("repos", "git_history")
