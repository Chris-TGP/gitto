"""Ingest and sync lifecycle endpoints.

POST /repos               — start indexing a URL (GitHub/GitLab) or local path
POST /repos/{id}/sync     — re-pull a remote repo and re-index changed files
POST /repos/{id}/reindex  — re-run the index pipeline on an already-cloned repo

These are the write endpoints that trigger the indexer (core/indexer.py).
Everything else — Q&A, history, graph — reads what these produce.
"""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

import app.routers._common as _common
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.auth import get_current_user_id
from app.core.cloner import fetch_repo, is_hosted_url, repo_id_from_url
from app.core.database import get_db
from app.core.indexer import index_remote_repo

logger = logging.getLogger("gitto")

router = APIRouter()


class IngestRequest(BaseModel):
    source_url: str


@router.post("/repos", status_code=201)
def ingest_repo(
    request: IngestRequest,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    repo_id = repo_id_from_url(request.source_url)
    repo_row = index_remote_repo(db, source_url=request.source_url, repo_id=repo_id, owner_id=owner_id)
    return {"repoId": repo_id, "status": repo_row.status}


@router.post("/repos/{repo_id}/reindex", status_code=202)
def reindex_repo_embeddings(
    repo_id: str,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    """Re-run the embedding phase for a ready repo (e.g., after a provider or schema change)."""
    from app.core.indexer import _run_embedding_phase

    repo_row = _common._get_ready_repo(repo_id, db, owner_id)
    _run_embedding_phase(db, repo_row, {})  # empty cache forces fresh re-embedding of all chunks
    repo_row.status = "ready"
    db.commit()
    return {"repoId": repo_id, "status": "ok"}


@router.post("/repos/{repo_id}/sync")
def sync_repo(
    repo_id: str,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    """Re-fetch and re-index a cached remote repo, reusing vectors for unchanged files.

    SEC-006: fetch honours the allowlist + byte cap. Incremental: unchanged chunks
    reuse existing embedding vectors (content_hash snapshot before CASCADE delete).
    Idempotent: if remote HEAD == stored commit_sha, returns no_change immediately.
    Local repos return 400 — they have no upstream to sync.
    """
    from app.core.indexer import _run_index

    repo_row = _common._get_ready_repo(repo_id, db, owner_id)

    if not is_hosted_url(repo_row.source_url):
        raise HTTPException(status_code=400, detail="Local repos have no upstream to sync.")

    commit_sha_before = repo_row.commit_sha or ""
    clone_root = _common._repo_fs_root(repo_row)

    new_sha, commit_date = fetch_repo(repo_row.source_url, repo_id)

    if new_sha and new_sha == commit_sha_before:
        return {
            "repoId": repo_id,
            "status": "no_change",
            "commitShaBefore": commit_sha_before,
            "commitShaAfter": new_sha,
            "changed": False,
        }

    repo_row.commit_sha = new_sha
    db.commit()

    _run_index(db, repo_row, repo_id, repo_row.name, clone_root, commit_date=commit_date)

    now = datetime.now(UTC)
    repo_row.last_upstream_check_at = now
    repo_row.last_known_upstream_head = new_sha
    repo_row.upstream_status = "current"
    db.commit()

    return {
        "repoId": repo_id,
        "status": "synced",
        "commitShaBefore": commit_sha_before,
        "commitShaAfter": new_sha,
        "changed": True,
    }
