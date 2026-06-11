from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.models import AnswerRow, ChunkEmbeddingRow, ChunkRow, FileExplanationRow, FileRow, GraphEdgeRow, GraphNodeRow, RepoRow

logger = logging.getLogger(__name__)


def get_repo(db: Session, repo_id: str, owner_id: uuid.UUID) -> RepoRow | None:
    return (
        db.query(RepoRow)
        .filter(RepoRow.repo_id == repo_id, RepoRow.owner_id == owner_id)
        .first()
    )


def list_all_repos(db: Session, owner_id: uuid.UUID) -> list[RepoRow]:
    return (
        db.query(RepoRow)
        .filter(RepoRow.status == "ready", RepoRow.owner_id == owner_id)
        .order_by(RepoRow.updated_at.desc())
        .all()
    )


def upsert_repo(
    db: Session, repo_id: str, name: str, source_url: str, owner_id: uuid.UUID, ingest_kind: str = "local"
) -> RepoRow:
    row = get_repo(db, repo_id, owner_id)
    if row is None:
        row = RepoRow(
            id=uuid.uuid4(),
            repo_id=repo_id,
            owner_id=owner_id,
            name=name,
            source_url=source_url,
            status="queued",
            ingest_kind=ingest_kind,
            upstream_status="unknown",
        )
        db.add(row)
        db.flush()
    return row


def replace_repo_files_and_chunks(
    db: Session,
    repo_row: RepoRow,
    files_data: list[dict[str, Any]],
) -> None:
    """Replace all files/chunks for a repo atomically. files_data is a list of dicts with
    keys: path, language, size_bytes, line_count, role, content_hash, chunks.
    Each chunk dict: chunk_type, content, start_line, end_line, content_hash, language, symbol_name.
    """
    # Delete existing (CASCADE removes chunks + embeddings)
    db.query(FileRow).filter(FileRow.repo_id == repo_row.id).delete()
    db.flush()

    # Dedupe by path: a duplicate path within one scan would violate the
    # uq_files_repo_path unique constraint and crash the whole ingest with a 500
    # (observed on swiftbar/swiftbar, 2026-06-09). Keep the first occurrence; warn
    # so the upstream scanner cause stays visible.
    seen_paths: set[str] = set()
    for fdata in files_data:
        if fdata["path"] in seen_paths:
            logger.warning(
                "indexer: skipping duplicate file path within scan: %s (repo_id=%s)",
                fdata["path"], repo_row.id,
            )
            continue
        seen_paths.add(fdata["path"])
        file_row = FileRow(
            id=uuid.uuid4(),
            repo_id=repo_row.id,
            path=fdata["path"],
            language=fdata.get("language"),
            size_bytes=fdata.get("size_bytes"),
            line_count=fdata.get("line_count"),
            role=fdata.get("role"),
            content_hash=fdata.get("content_hash"),
        )
        db.add(file_row)

        for cdata in fdata.get("chunks", []):
            chunk_row = ChunkRow(
                id=uuid.uuid4(),
                file_id=file_row.id,
                repo_id=repo_row.id,
                chunk_type=cdata["chunk_type"],
                content=cdata["content"],
                start_line=cdata["start_line"],
                end_line=cdata["end_line"],
                content_hash=cdata["content_hash"],
                language=cdata.get("language"),
                symbol_name=cdata.get("symbol_name"),
            )
            db.add(chunk_row)

    db.flush()


def replace_graph(
    db: Session,
    repo_row: RepoRow,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    file_path_to_id: dict[str, uuid.UUID],
) -> None:
    db.query(GraphEdgeRow).filter(GraphEdgeRow.repo_id == repo_row.id).delete()
    db.query(GraphNodeRow).filter(GraphNodeRow.repo_id == repo_row.id).delete()
    db.flush()

    node_id_map: dict[str, uuid.UUID] = {}
    for ndata in nodes:
        node_id = uuid.uuid4()
        node_id_map[ndata["node_id"]] = node_id
        row = GraphNodeRow(
            id=node_id,
            repo_id=repo_row.id,
            kind=ndata["kind"],
            name=ndata["name"],
            file_id=file_path_to_id.get(ndata.get("file_path", "")),
            line=ndata.get("line"),
            metadata_=ndata.get("metadata"),
        )
        db.add(row)
    db.flush()

    for edata in edges:
        from_id = node_id_map.get(edata["from_node_id"])
        to_id = node_id_map.get(edata["to_node_id"])
        if from_id is None or to_id is None:
            continue
        row = GraphEdgeRow(
            id=uuid.uuid4(),
            repo_id=repo_row.id,
            from_node_id=from_id,
            to_node_id=to_id,
            kind=edata["kind"],
        )
        db.add(row)
    db.flush()


def get_chunks_for_retrieval(
    db: Session, repo_row_id: uuid.UUID, owner_id: uuid.UUID
) -> list[tuple[ChunkRow, str, list[float] | None]]:
    """Return (chunk_row, file_path, embedding_or_none) triples for chunks in a repo owned by owner_id.

    The JOIN on RepoRow enforces tenant isolation at the DB layer: a caller who
    passes a repo_row_id belonging to a different owner gets an empty result set —
    impossible-by-construction cross-tenant leakage (SEC-005 / GIT-ADR-023).
    """
    # Fetch chunks + paths without the vector column — pgvector returns numpy arrays which are
    # unhashable, and SQLAlchemy's _allrows dedup would crash on them in a mixed-entity query.
    chunk_path_rows = (
        db.query(ChunkRow, FileRow.path)
        .join(FileRow, ChunkRow.file_id == FileRow.id)
        .join(RepoRow, ChunkRow.repo_id == RepoRow.id)
        .filter(ChunkRow.repo_id == repo_row_id, RepoRow.owner_id == owner_id)
        .all()
    )
    if not chunk_path_rows:
        return []

    chunk_ids = [chunk.id for chunk, _ in chunk_path_rows]
    emb_rows = (
        db.query(ChunkEmbeddingRow)
        .filter(ChunkEmbeddingRow.chunk_id.in_(chunk_ids))
        .all()
    )
    # .tolist() recursively converts numpy.ndarray + numpy.float32 scalars to Python-native types.
    # list() alone only unwraps the outer array; element dtype stays numpy.float32 which is
    # not JSON-serializable and breaks JSONB persistence.
    emb_map: dict[uuid.UUID, list[float]] = {
        r.chunk_id: r.embedding.tolist() for r in emb_rows if r.embedding is not None
    }
    return [(chunk, path, emb_map.get(chunk.id)) for chunk, path in chunk_path_rows]


def upsert_chunk_embedding(
    db: Session, chunk_id: uuid.UUID, embedding: list[float], model: str
) -> None:
    """Insert or update the embedding vector for a chunk."""
    existing = db.query(ChunkEmbeddingRow).filter(ChunkEmbeddingRow.chunk_id == chunk_id).first()
    if existing is None:
        db.add(ChunkEmbeddingRow(id=uuid.uuid4(), chunk_id=chunk_id, embedding=embedding, model=model))
    else:
        existing.embedding = embedding
        existing.model = model
    db.flush()


def list_answers(db: Session, repo_row_id: uuid.UUID, limit: int = 20) -> list[AnswerRow]:
    """Return the most-recent answers for a repo, newest first."""
    return (
        db.query(AnswerRow)
        .filter(AnswerRow.repo_id == repo_row_id)
        .order_by(AnswerRow.created_at.desc())
        .limit(limit)
        .all()
    )


def persist_answer(db: Session, repo_row_id: uuid.UUID, answer_dict: dict) -> None:
    row = AnswerRow(
        id=uuid.uuid4(),
        repo_id=repo_row_id,
        question=answer_dict["question"],
        answer=answer_dict["answer"],
        citations=answer_dict.get("citations", []),
        evidence=answer_dict.get("evidence", []),
        follow_ups=answer_dict.get("followUps", []),
        retrieval_source=answer_dict.get("retrievalSource"),
        confidence=answer_dict.get("confidence"),
        model=answer_dict.get("model"),
    )
    db.add(row)
    db.commit()


def get_file_explanation(
    db: Session, repo_id: str, path: str, content_hash: str
) -> FileExplanationRow | None:
    return (
        db.query(FileExplanationRow)
        .filter(
            FileExplanationRow.repo_id == repo_id,
            FileExplanationRow.path == path,
            FileExplanationRow.content_hash == content_hash,
        )
        .first()
    )


def set_file_explanation(
    db: Session,
    repo_id: str,
    path: str,
    content_hash: str,
    explanation: str,
    explanation_source: str,
    explanation_model: str | None,
) -> FileExplanationRow:
    row = FileExplanationRow(
        id=uuid.uuid4(),
        repo_id=repo_id,
        path=path,
        content_hash=content_hash,
        explanation=explanation,
        explanation_source=explanation_source,
        explanation_model=explanation_model,
    )
    db.add(row)
    db.commit()
    return row
