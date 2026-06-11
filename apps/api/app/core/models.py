from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from pgvector.sqlalchemy import Vector

from app.core.embedding import EMBEDDING_DIM


class Base(DeclarativeBase):
    pass


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    github_id: Mapped[int | None] = mapped_column(Integer, nullable=True, unique=True, index=True)
    github_login: Mapped[str | None] = mapped_column(Text, nullable=True)
    email: Mapped[str | None] = mapped_column(Text, nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    password_salt: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    repos: Mapped[list["RepoRow"]] = relationship("RepoRow", back_populates="owner")


class RepoRow(Base):
    """One row per indexed repository. overview is a JSON snapshot (no rescan on /overview)."""

    __tablename__ = "repos"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repo_id: Mapped[str] = mapped_column(Text, nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    default_branch: Mapped[str | None] = mapped_column(Text)
    commit_sha: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="queued")
    overview: Mapped[Any | None] = mapped_column(JSONB)
    git_history: Mapped[Any | None] = mapped_column(JSONB)
    last_error: Mapped[str | None] = mapped_column(Text)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ingest_kind: Mapped[str] = mapped_column(Text, nullable=False, server_default="local")
    is_shallow: Mapped[bool | None] = mapped_column(Boolean)
    clone_depth: Mapped[int | None] = mapped_column(Integer)
    last_upstream_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_known_upstream_head: Mapped[str | None] = mapped_column(Text)
    upstream_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="unknown")
    upstream_diff_cache: Mapped[Any | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (UniqueConstraint("owner_id", "repo_id", name="uq_repos_owner_repo_id"),)

    owner: Mapped[UserRow] = relationship("UserRow", back_populates="repos")
    files: Mapped[list[FileRow]] = relationship("FileRow", back_populates="repo", cascade="all, delete-orphan")
    chunks: Mapped[list[ChunkRow]] = relationship("ChunkRow", back_populates="repo", cascade="all, delete-orphan")
    graph_nodes: Mapped[list[GraphNodeRow]] = relationship("GraphNodeRow", back_populates="repo", cascade="all, delete-orphan")
    graph_edges: Mapped[list[GraphEdgeRow]] = relationship("GraphEdgeRow", back_populates="repo", cascade="all, delete-orphan")
    answers: Mapped[list[AnswerRow]] = relationship("AnswerRow", back_populates="repo", cascade="all, delete-orphan")


class FileRow(Base):
    __tablename__ = "files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repo_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    path: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    line_count: Mapped[int | None] = mapped_column(Integer)
    role: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (UniqueConstraint("repo_id", "path", name="uq_files_repo_path"),)

    repo: Mapped[RepoRow] = relationship("RepoRow", back_populates="files")
    chunks: Mapped[list[ChunkRow]] = relationship("ChunkRow", back_populates="file", cascade="all, delete-orphan")
    graph_nodes: Mapped[list[GraphNodeRow]] = relationship("GraphNodeRow", back_populates="file")


class ChunkRow(Base):
    __tablename__ = "chunks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("files.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repo_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_type: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str | None] = mapped_column(Text)
    symbol_name: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    repo: Mapped[RepoRow] = relationship("RepoRow", back_populates="chunks")
    file: Mapped[FileRow] = relationship("FileRow", back_populates="chunks")
    embedding: Mapped[ChunkEmbeddingRow | None] = relationship(
        "ChunkEmbeddingRow", back_populates="chunk", cascade="all, delete-orphan", uselist=False
    )


class ChunkEmbeddingRow(Base):
    """Vector embedding for a chunk. embedding is nullable until a real EmbeddingClient is wired."""

    __tablename__ = "chunk_embeddings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    chunk_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chunks.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    chunk: Mapped[ChunkRow] = relationship("ChunkRow", back_populates="embedding")


class GraphNodeRow(Base):
    __tablename__ = "graph_nodes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repo_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("files.id", ondelete="SET NULL")
    )
    line: Mapped[int | None] = mapped_column(Integer)
    metadata_: Mapped[Any | None] = mapped_column("metadata", JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    repo: Mapped[RepoRow] = relationship("RepoRow", back_populates="graph_nodes")
    file: Mapped[FileRow | None] = relationship("FileRow", back_populates="graph_nodes")
    outgoing_edges: Mapped[list[GraphEdgeRow]] = relationship(
        "GraphEdgeRow", foreign_keys="GraphEdgeRow.from_node_id", back_populates="from_node", cascade="all, delete-orphan"
    )
    incoming_edges: Mapped[list[GraphEdgeRow]] = relationship(
        "GraphEdgeRow", foreign_keys="GraphEdgeRow.to_node_id", back_populates="to_node", cascade="all, delete-orphan"
    )


class GraphEdgeRow(Base):
    __tablename__ = "graph_edges"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repo_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("graph_nodes.id", ondelete="CASCADE"), nullable=False
    )
    to_node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("graph_nodes.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    repo: Mapped[RepoRow] = relationship("RepoRow", back_populates="graph_edges")
    from_node: Mapped[GraphNodeRow] = relationship(
        "GraphNodeRow", foreign_keys=[from_node_id], back_populates="outgoing_edges"
    )
    to_node: Mapped[GraphNodeRow] = relationship(
        "GraphNodeRow", foreign_keys=[to_node_id], back_populates="incoming_edges"
    )


class AnswerRow(Base):
    """Persisted Q&A. citations + evidence are immutable JSONB snapshots (ADR-003)."""

    __tablename__ = "answers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repo_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    evidence: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    follow_ups: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    retrieval_source: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    repo: Mapped[RepoRow] = relationship("RepoRow", back_populates="answers")


class MagicLinkTokenRow(Base):
    """Single-use passwordless sign-in tokens (GIT-ADR-021 Phase 1c).

    token_hash is SHA-256 of the 32-byte CSPRNG raw token — a DB read never
    yields a replayable value. used_at is set atomically with session creation.
    """

    __tablename__ = "magic_link_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LoginAttemptRow(Base):
    """Records every POST /auth/login attempt for per-email + per-IP rate limiting (GIT-ADR-025)."""

    __tablename__ = "login_attempts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    ip: Mapped[str] = mapped_column(Text, nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EvalRecordRow(Base):
    """Reserved for future evaluation harness (ADR-007)."""

    __tablename__ = "eval_records"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FileExplanationRow(Base):
    """Cache of LLM-generated or structural file explanations (F-file-eli5)."""

    __tablename__ = "file_explanations"
    __table_args__ = (
        UniqueConstraint("repo_id", "path", "content_hash", name="uq_file_explanation_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repo_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    explanation_source: Mapped[str] = mapped_column(Text, nullable=False)
    explanation_model: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
