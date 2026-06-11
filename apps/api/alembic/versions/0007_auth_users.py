"""GIT-ADR-021 Phase 1a — per-user isolation substrate.

Add users table; seed the local identity; add owner_id FK on repos;
replace global repo_id unique with per-owner composite unique.

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels = None
depends_on = None

_LOCAL_USER_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("username", name="uq_users_username"),
    )

    # Seed the pinned local identity (auth-off mode fixed user)
    op.execute(
        f"INSERT INTO users (id, username) VALUES ('{_LOCAL_USER_ID}', 'local')"
    )

    # Add owner_id nullable first so existing rows can be backfilled
    op.add_column("repos", sa.Column("owner_id", UUID(as_uuid=True), nullable=True))
    op.execute(f"UPDATE repos SET owner_id = '{_LOCAL_USER_ID}' WHERE owner_id IS NULL")
    op.alter_column("repos", "owner_id", nullable=False)

    op.create_foreign_key(
        "fk_repos_owner_id", "repos", "users", ["owner_id"], ["id"], ondelete="CASCADE"
    )

    # Replace global unique on repo_id with per-owner composite unique
    op.drop_constraint("uq_repos_repo_id", "repos")
    op.create_unique_constraint("uq_repos_owner_repo_id", "repos", ["owner_id", "repo_id"])


def downgrade() -> None:
    op.drop_constraint("uq_repos_owner_repo_id", "repos")
    op.create_unique_constraint("uq_repos_repo_id", "repos", ["repo_id"])
    op.drop_constraint("fk_repos_owner_id", "repos", type_="foreignkey")
    op.drop_column("repos", "owner_id")
    op.drop_table("users")
