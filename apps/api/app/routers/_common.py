"""Shared router helpers — imported as a module so patch targets are stable.

  _get_ready_repo()  — look up a repo by id + owner; raise 404/422/202 if not usable
  _repo_fs_root()    — resolve the on-disk path for a repo (clone dir or local path)

Imported as `import app.routers._common as _common` (not `from … import`) so tests
can patch `app.routers._common._get_ready_repo` once and it applies to every router.
"""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.cloner import clone_root_for, is_hosted_url
from app.core.store import get_repo

_STATUS_PHRASES: dict[str, str] = {
    "scanning": "scanning files",
    "parsing": "analysing structure",
    "embedding": "generating search vectors",
    "summarising": "generating summary",
}


def _get_ready_repo(repo_id: str, db: Session, owner_id: uuid.UUID):
    """Look up a repo by repo_id scoped to owner; raise HTTP errors if not found, failed, or not yet ready."""
    repo_row = get_repo(db, repo_id, owner_id)
    if repo_row is None:
        raise HTTPException(
            status_code=404,
            detail=f"Repo {repo_id!r} not found. Use POST /repos to ingest it first.",
        )
    if repo_row.status == "failed":
        raw = repo_row.last_error or "unknown error"
        first_line = raw.splitlines()[0][:200]
        raise HTTPException(
            status_code=422,
            detail=f"Indexing failed: {first_line}",
        )
    if repo_row.status != "ready" or repo_row.overview is None:
        phrase = _STATUS_PHRASES.get(repo_row.status, repo_row.status)
        raise HTTPException(
            status_code=202,
            detail=f"Still indexing — {phrase}. Try again in a moment.",
        )
    return repo_row


def _repo_fs_root(repo_row) -> Path:
    """Resolve filesystem root for a repo: clone dir for hosted URLs, source_url for local."""
    if is_hosted_url(repo_row.source_url):
        return clone_root_for(repo_row.repo_id)
    return Path(repo_row.source_url)
