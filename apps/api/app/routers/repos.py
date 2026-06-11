"""Remote repo read endpoints.

GET  /repos                      — list all indexed repos for the current user
GET  /repos/{id}/overview        — full analysis: graph, modules, routes, summary
GET  /repos/{id}/files           — raw file content with syntax metadata
GET  /repos/{id}/explain-file    — plain-English ELI5 explanation of a file
POST /repos/{id}/questions       — ask a question; returns a grounded answer + citations
GET  /repos/{id}/answers         — browse past Q&A for a repo
POST /repos/{id}/upstream-diff   — entity-level semantic diff vs upstream HEAD
GET  /repos/{id}/staleness       — check whether the cached clone is current
"""
from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime

import app.routers._common as _common
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.answering import answer_question
from app.core.auth import get_current_user_id
from app.core.capabilities import compute_capabilities
from app.core.cloner import check_upstream_status, is_hosted_url, ttl_expired
from app.core.database import get_db
from app.core.file_reader import read_repo_file
from app.core.retrieval import retrieve_chunks_from_db
from app.core.store import (
    get_file_explanation,
    get_repo,
    list_all_repos,
    list_answers,
    persist_answer,
    set_file_explanation,
)

logger = logging.getLogger("gitto")

router = APIRouter()


class RepoQuestionRequest(BaseModel):
    question: str = Field(min_length=1)


def _overview_list_fields(overview: dict | None) -> dict:
    """Extract summary/languages/fileCount from a persisted overview JSONB."""
    if not overview:
        return {"summary": None, "languages": [], "fileCount": None}
    langs = overview.get("languages", [])
    return {
        "summary": overview.get("summary"),
        "languages": [l["language"] for l in langs[:2] if l.get("language")],
        "fileCount": sum(l.get("fileCount", 0) for l in langs) or None,
    }


@router.get("/repos")
def list_repos(
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> list[dict]:
    rows = list_all_repos(db, owner_id)
    return [
        {
            "repoId": r.repo_id,
            "name": r.name,
            "sourceUrl": r.source_url,
            "status": r.status,
            "indexedAt": r.indexed_at.isoformat() if r.indexed_at else None,
            "ingestKind": r.ingest_kind or "local",
            "upstreamStatus": r.upstream_status or "unknown",
            **_overview_list_fields(r.overview),
        }
        for r in rows
    ]


@router.get("/repos/{repo_id}/summary")
def get_repo_summary(
    repo_id: str,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    """Return cached summary or compute on demand (README → LLM → structural fallback)."""
    from app.core.overview import compute_repo_summary

    repo_row = _common._get_ready_repo(repo_id, db, owner_id)
    overview = repo_row.overview or {}

    if overview.get("summary") is not None:
        return {
            "summary": overview["summary"],
            "summarySource": overview.get("summarySource"),
            "summaryModel": overview.get("summaryModel"),
        }

    repo_root = _common._repo_fs_root(repo_row)
    summary, source, model_id = compute_repo_summary(overview, repo_root)

    updated = dict(overview)
    updated["summary"] = summary
    updated["summarySource"] = source
    updated["summaryModel"] = model_id
    repo_row.overview = updated
    db.commit()
    return {"summary": summary, "summarySource": source, "summaryModel": model_id}


@router.get("/repos/{repo_id}/answers")
def get_repo_answers(
    repo_id: str,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
    limit: int = Query(default=20, ge=1, le=100),
) -> list[dict]:
    """Return prior answers for a repo, most-recent-first (ADR-007 answers table)."""
    repo_row = _common._get_ready_repo(repo_id, db, owner_id)
    rows = list_answers(db, repo_row.id, limit=limit)
    return [
        {
            "id": str(row.id),
            "repoId": repo_id,
            "question": row.question,
            "answer": row.answer,
            "citations": row.citations or [],
            "evidence": row.evidence or [],
            "followUps": row.follow_ups or [],
            "retrievalSource": row.retrieval_source,
            "confidence": row.confidence,
            "model": row.model,
            "createdAt": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.get("/repos/{repo_id}/overview")
def repo_overview(
    repo_id: str,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
    refresh: bool = Query(default=False),
) -> dict:
    """Return the cached overview augmented with live provenance (GIT-ADR-015).

    For hosted repos, re-checks upstream staleness when the cached verdict is older
    than 1h (or when ?refresh=true). Staleness-check failures never 500 — the
    cached verdict is returned unchanged.
    """
    repo_row = _common._get_ready_repo(repo_id, db, owner_id)

    if is_hosted_url(repo_row.source_url):
        if refresh or ttl_expired(repo_row.last_upstream_check_at):
            try:
                verdict, remote_sha = check_upstream_status(
                    repo_row.source_url, repo_row.commit_sha or ""
                )
                now = datetime.now(UTC)
                repo_row.upstream_status = verdict
                repo_row.last_upstream_check_at = now
                if remote_sha:
                    repo_row.last_known_upstream_head = remote_sha
                db.commit()
            except Exception:
                logger.warning("Upstream staleness check failed for %s; marking unknown", repo_id, exc_info=True)
                repo_row.upstream_status = "unknown"
                repo_row.last_upstream_check_at = None
                try:
                    db.commit()
                except Exception:
                    db.rollback()

    overview = dict(repo_row.overview)
    overview["ingestKind"] = repo_row.ingest_kind or "local"
    overview["indexedAt"] = repo_row.indexed_at.isoformat() if repo_row.indexed_at else None
    overview["commitSha"] = repo_row.commit_sha
    overview["isShallow"] = repo_row.is_shallow
    overview["cloneDepth"] = repo_row.clone_depth
    overview["upstreamStatus"] = repo_row.upstream_status or "unknown"
    overview["lastUpstreamCheckAt"] = (
        repo_row.last_upstream_check_at.isoformat()
        if repo_row.last_upstream_check_at
        else None
    )
    overview["lastKnownUpstreamHead"] = repo_row.last_known_upstream_head
    overview["capabilities"] = compute_capabilities(repo_row)
    return overview


@router.post("/repos/{repo_id}/questions")
def ask_repo(
    repo_id: str,
    request: RepoQuestionRequest,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    repo_row = _common._get_ready_repo(repo_id, db, owner_id)
    repo_root = _common._repo_fs_root(repo_row)
    retrieved, retrieval_source = retrieve_chunks_from_db(request.question, db, repo_row.id, owner_id)
    result = answer_question(
        repo_path=repo_root,
        repo_id=repo_id,
        question=request.question,
        retrieved_chunks=retrieved,
    )
    result["retrievalSource"] = retrieval_source
    persist_answer(db, repo_row.id, result)
    return result


@router.get("/repos/{repo_id}/files")
def get_repo_file(
    repo_id: str,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
    file_path: str = Query(..., description="Repository-relative file path to read."),
) -> dict:
    repo_row = get_repo(db, repo_id, owner_id)
    if repo_row is None:
        raise HTTPException(status_code=404, detail=f"Repo {repo_id!r} not found.")
    if repo_row.status != "ready":
        raise HTTPException(
            status_code=202,
            detail=f"Repo is not ready (status: {repo_row.status})",
        )
    repo_root = _common._repo_fs_root(repo_row)
    file = read_repo_file(repo_root, file_path)
    return {
        "path": file.path,
        "language": file.language,
        "sizeBytes": file.size_bytes,
        "lineCount": file.line_count,
        "content": file.content,
    }


@router.get("/repos/{repo_id}/explain-file")
def explain_file(
    repo_id: str,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
    path: str = Query(..., description="Repository-relative file path to explain."),
) -> dict:
    from app.core.overview import compute_file_explanation

    repo_row = _common._get_ready_repo(repo_id, db, owner_id)
    repo_root = _common._repo_fs_root(repo_row)
    file = read_repo_file(repo_root, path)
    content_hash = hashlib.sha1(file.content.encode()).hexdigest()  # noqa: S324
    cached = get_file_explanation(db, repo_id, path, content_hash)
    if cached:
        return {
            "path": path,
            "explanation": cached.explanation,
            "explanationSource": cached.explanation_source,
            "explanationModel": cached.explanation_model,
        }
    text, source, model_id = compute_file_explanation(path, file.content)
    set_file_explanation(db, repo_id, path, content_hash, text, source, model_id)
    return {
        "path": path,
        "explanation": text,
        "explanationSource": source,
        "explanationModel": model_id,
    }
