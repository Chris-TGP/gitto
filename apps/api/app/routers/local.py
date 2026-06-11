"""Local filesystem repo endpoints — analyse a repo by path, no DB required.

GET  /repos/local/overview   — analyse a directory and return the full overview
POST /repos/local/questions  — ask a question against a local path
GET  /repos/local/files      — read a file from a local path

These endpoints work without cloning or indexing: they scan on every request.
Useful for quick one-off analysis or local development. When AUTH_ENABLED these
endpoints are disabled — use URL ingest instead (security: path-based access
can't be tenant-scoped without a DB-backed ownership model).
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.answering import answer_question
from app.core.auth import get_current_user_id, is_auth_enabled
from app.core.database import get_db
from app.core.file_reader import read_repo_file
from app.core.indexer import index_repo
from app.core.retrieval import retrieve_chunks_from_db
from app.core.store import persist_answer


def _require_local_access() -> None:
    if is_auth_enabled():
        raise HTTPException(
            status_code=400,
            detail="Local filesystem access is not available when authentication is enabled — use URL ingest",
        )


router = APIRouter(dependencies=[Depends(_require_local_access)])


class LocalQuestionRequest(BaseModel):
    path: str
    question: str = Field(min_length=1)
    repo_id: str = "local"


def _get_base_repo_dir() -> Path:
    return Path(os.environ.get("GITTO_BASE_REPO_DIR", "/repos")).resolve()


def _resolve_repo_path(path: str) -> Path:
    """Resolve and validate repo path against the configured base directory (ADR-008 §7.7)."""
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = _get_base_repo_dir() / p
    resolved = p.resolve()
    if not resolved.is_relative_to(_get_base_repo_dir()):
        raise HTTPException(status_code=400, detail="Repository path is outside the permitted base directory")
    return resolved


@router.get("/repos/local/overview")
def local_repo_overview(
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
    path: str = Query(..., description="Local repository path to inspect."),
    repo_id: str = Query(default="local"),
    repo_name: str | None = Query(default=None),
) -> dict:
    repo_path = _resolve_repo_path(path)
    if not repo_path.exists():
        raise HTTPException(status_code=404, detail="Repository path does not exist")
    if not repo_path.is_dir():
        raise HTTPException(status_code=400, detail="Repository path is not a directory")

    name = repo_name or repo_path.name
    repo_row = index_repo(db, repo_id=repo_id, repo_name=name, repo_path=repo_path, owner_id=owner_id)
    return repo_row.overview


@router.post("/repos/local/questions")
def ask_local_repo(
    request: LocalQuestionRequest,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    repo_path = _resolve_repo_path(request.path)
    if not repo_path.exists():
        raise HTTPException(status_code=404, detail="Repository path does not exist")
    if not repo_path.is_dir():
        raise HTTPException(status_code=400, detail="Repository path is not a directory")

    repo_row = index_repo(db, repo_id=request.repo_id, repo_name=repo_path.name, repo_path=repo_path, owner_id=owner_id)
    retrieved, retrieval_source = retrieve_chunks_from_db(request.question, db, repo_row.id, owner_id)
    result = answer_question(
        repo_path=repo_path,
        repo_id=request.repo_id,
        question=request.question,
        retrieved_chunks=retrieved,
    )
    result["retrievalSource"] = retrieval_source
    persist_answer(db, repo_row.id, result)
    return result


@router.get("/repos/local/files")
def get_local_repo_file(
    path: str = Query(..., description="Local repository path that owns the file."),
    file_path: str = Query(..., description="Repository-relative file path to read."),
) -> dict:
    repo_path = _resolve_repo_path(path)
    if not repo_path.exists():
        raise HTTPException(status_code=404, detail="Repository path does not exist")
    if not repo_path.is_dir():
        raise HTTPException(status_code=400, detail="Repository path is not a directory")

    file = read_repo_file(repo_path, file_path)

    return {
        "path": file.path,
        "language": file.language,
        "sizeBytes": file.size_bytes,
        "lineCount": file.line_count,
        "content": file.content,
    }
