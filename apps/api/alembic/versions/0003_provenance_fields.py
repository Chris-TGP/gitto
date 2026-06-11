"""Add provenance columns to repos table (GIT-ADR-015).

Columns added:
  ingest_kind             TEXT NOT NULL DEFAULT 'local'
  is_shallow              BOOLEAN
  clone_depth             INTEGER
  last_upstream_check_at  TIMESTAMPTZ
  last_known_upstream_head TEXT
  upstream_status         TEXT NOT NULL DEFAULT 'unknown'

Backfill: existing rows whose source_url starts with https://github. or
https://gitlab. are marked ingest_kind='remote', is_shallow=TRUE, clone_depth=1.
All remote repos were cloned with --depth 1, so these values are correct.
upstream_status stays 'unknown' for pre-existing rows; the TTL gate in
GET /repos/{id}/overview will trigger a live ls-remote on first page load.

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-07
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("repos", sa.Column("ingest_kind", sa.Text(), server_default="local", nullable=False))
    op.add_column("repos", sa.Column("is_shallow", sa.Boolean(), nullable=True))
    op.add_column("repos", sa.Column("clone_depth", sa.Integer(), nullable=True))
    op.add_column("repos", sa.Column("last_upstream_check_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("repos", sa.Column("last_known_upstream_head", sa.Text(), nullable=True))
    op.add_column("repos", sa.Column("upstream_status", sa.Text(), server_default="unknown", nullable=False))

    # Backfill known-remote rows. All GITTO remote clones use --depth 1.
    op.execute("""
        UPDATE repos
        SET ingest_kind = 'remote',
            is_shallow  = TRUE,
            clone_depth = 1
        WHERE source_url LIKE 'https://github.%'
           OR source_url LIKE 'https://gitlab.%'
    """)


def downgrade() -> None:
    op.drop_column("repos", "upstream_status")
    op.drop_column("repos", "last_known_upstream_head")
    op.drop_column("repos", "last_upstream_check_at")
    op.drop_column("repos", "clone_depth")
    op.drop_column("repos", "is_shallow")
    op.drop_column("repos", "ingest_kind")
