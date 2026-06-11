"""Slice-1 persistence infra tests — import/schema only, no DB required."""
from app.core.embedding import EmbeddingClient, NoopEmbeddingClient
from app.core.models import (
    AnswerRow,
    Base,
    ChunkEmbeddingRow,
    ChunkRow,
    EvalRecordRow,
    FileRow,
    GraphEdgeRow,
    GraphNodeRow,
    LoginAttemptRow,
    RepoRow,
    UserRow,
)


def test_noop_embedding_client_returns_none() -> None:
    client = NoopEmbeddingClient()
    assert client.embed("hello world") is None


def test_noop_embedding_client_is_embedding_client_subclass() -> None:
    assert issubclass(NoopEmbeddingClient, EmbeddingClient)


def test_all_tables_registered_in_metadata() -> None:
    # 0007 users (Phase 1a); 0009 magic_link_tokens (Phase 1c); 0010 login_attempts (GIT-ADR-025).
    tables = set(Base.metadata.tables.keys())
    assert tables == {
        "users",
        "repos",
        "files",
        "chunks",
        "chunk_embeddings",
        "graph_nodes",
        "graph_edges",
        "answers",
        "eval_records",
        "file_explanations",
        "magic_link_tokens",
        "login_attempts",
    }


def test_repo_row_has_expected_columns() -> None:
    cols = {c.name for c in RepoRow.__table__.columns}
    assert {"id", "repo_id", "owner_id", "name", "source_url", "status", "overview", "commit_sha"} <= cols


def test_user_row_has_expected_columns() -> None:
    cols = {c.name for c in UserRow.__table__.columns}
    assert {"id", "username", "created_at", "github_id", "github_login", "email", "avatar_url"} <= cols


def test_answer_row_has_jsonb_snapshot_columns() -> None:
    cols = {c.name for c in AnswerRow.__table__.columns}
    assert {"citations", "evidence", "follow_ups"} <= cols


def test_chunk_embedding_row_has_vector_column() -> None:
    cols = {c.name: c for c in ChunkEmbeddingRow.__table__.columns}
    assert "embedding" in cols
