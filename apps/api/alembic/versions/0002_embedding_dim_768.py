"""Resize chunk_embeddings.embedding Vector(1536) → Vector(768) for on-prem Ollama (ADR-012).

All existing embeddings are cleared (nulled) — re-index repos after applying this migration.
EMBEDDING_DIM must stay in sync with app/core/embedding.py::EMBEDDING_DIM.

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-06
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMBEDDING_DIM = 768


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunk_embeddings_hnsw")
    op.execute("UPDATE chunk_embeddings SET embedding = NULL")
    op.execute(
        f"ALTER TABLE chunk_embeddings ALTER COLUMN embedding TYPE vector({EMBEDDING_DIM})"
        f" USING NULL::vector({EMBEDDING_DIM})"
    )
    op.execute(
        "CREATE INDEX ix_chunk_embeddings_hnsw ON chunk_embeddings"
        " USING hnsw (embedding vector_cosine_ops) WHERE embedding IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunk_embeddings_hnsw")
    op.execute("UPDATE chunk_embeddings SET embedding = NULL")
    op.execute(
        "ALTER TABLE chunk_embeddings ALTER COLUMN embedding TYPE vector(1536)"
        " USING NULL::vector(1536)"
    )
    op.execute(
        "CREATE INDEX ix_chunk_embeddings_hnsw ON chunk_embeddings"
        " USING hnsw (embedding vector_cosine_ops) WHERE embedding IS NOT NULL"
    )
