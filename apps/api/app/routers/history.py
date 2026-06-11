"""Git history and semantic diff endpoints.

POST /repos/{id}/history         — deepen the clone and extract git signals
                                   (churn, contributors, activity — stored in DB)
GET  /repos/{id}/history         — return the stored history (404 if not pulled)
GET  /repos/{id}/history/file    — per-file commit stats + 24-week sparkline data
POST /repos/{id}/upstream-diff   — entity-level semantic diff vs upstream HEAD

History is on-demand: for remote repos you must POST /history once to pull it.
Local repos always have full history available without a separate pull step.
The extraction logic lives in core/history.py; these handlers validate and delegate.
"""
from __future__ import annotations

import logging
import uuid

import app.routers._common as _common
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.auth import get_current_user_id
from app.core.cloner import fetch_upstream_head, is_hosted_url
from app.core.database import get_db
from app.core.history import extract_file_history

logger = logging.getLogger("gitto")

router = APIRouter()


@router.post("/repos/{repo_id}/history")
def pull_repo_history(
    repo_id: str,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    """Deepen a shallow clone and extract git history signals (GIT-ADR-014).

    For GitHub-cloned repos: deepens to GITTO_MAX_HISTORY_DEPTH, rechecks byte cap,
    restores shallow state on abort, returns HTTP 422 if size exceeded.
    For local repos: extracts directly (already full history; skip fetch + size guards).
    Updates GraphNode.risk in the stored overview from churn×importance.
    """
    from app.core.cloner import _check_total_bytes, get_max_clone_bytes
    from app.core.history import deepen_clone, extract_git_history

    repo_row = _common._get_ready_repo(repo_id, db, owner_id)
    repo_root = _common._repo_fs_root(repo_row)
    is_hosted = is_hosted_url(repo_row.source_url)

    if is_hosted:
        max_bytes = get_max_clone_bytes()
        deepen_clone(repo_root, lambda p: _check_total_bytes(p, max_bytes))
        repo_row.is_shallow = False
        repo_row.clone_depth = None
        db.commit()

    history = extract_git_history(repo_root)

    overview = dict(repo_row.overview or {})
    graph = overview.get("graph", {})
    nodes = graph.get("nodes", [])

    if history.files and nodes and history.total_commits >= 3:
        max_churn = max(f.churn for f in history.files)
        churn_by_path = {f.path: f.churn for f in history.files}
        updated_nodes = []
        for node in nodes:
            node = dict(node)
            path = node.get("path")
            if path and path in churn_by_path:
                churn_norm = churn_by_path[path] / max_churn
                node["risk"] = round(churn_norm, 4)
            updated_nodes.append(node)
        overview["graph"] = {**graph, "nodes": updated_nodes}
        repo_row.overview = overview
        db.commit()
        logger.debug(
            "history: risk populated for %d/%d graph nodes",
            sum(1 for n in updated_nodes if n.get("risk") is not None),
            len(updated_nodes),
        )

    history_payload = {
        "status": "done",
        "totalCommits": history.total_commits,
        "files": [
            {
                "path": f.path,
                "churn": f.churn,
                "lastCommitDate": f.last_commit_date,
                "hotspotRank": f.hotspot_rank,
            }
            for f in history.files
        ],
        "topContributors": [
            {"name": c.name, "commitCount": c.commit_count, "profileUrl": c.profile_url}
            for c in history.top_contributors
        ],
        "activityBuckets": [
            {"period": b.period, "count": b.count}
            for b in history.activity_buckets
        ],
    }

    repo_row.git_history = history_payload
    db.commit()

    return history_payload


@router.get("/repos/{repo_id}/history")
def get_repo_history(
    repo_id: str,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    """Return persisted git history for a repo. 404 if history has not been pulled yet."""
    repo_row = _common._get_ready_repo(repo_id, db, owner_id)
    if not repo_row.git_history:
        raise HTTPException(
            status_code=404,
            detail="Git history not available — POST /repos/{repo_id}/history to pull it.",
        )
    return repo_row.git_history


@router.post("/repos/{repo_id}/upstream-diff")
def upstream_diff(
    repo_id: str,
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    """Entity-level semantic diff between the indexed commit and the upstream HEAD.

    Uses sem-cli v0.5.5 (GIT-ADR-019). Fetches the upstream tip without resetting
    the working tree (HEAD stays at the indexed commit), then runs sem diff between
    the two SHAs. Result is cached in upstream_diff_cache keyed on (from_sha:to_sha).
    Gracefully degrades to {available: false} if sem is unavailable or fetch fails.

    SEC-006: fetch uses parse_repo_url allowlist (same class as clone/sync egress).
    Local repos return 400.
    """
    from app.core.cloner import CloneError
    from app.core.sem_diff import SemUnavailableError, run_sem_diff

    repo_row = _common._get_ready_repo(repo_id, db, owner_id)

    if not is_hosted_url(repo_row.source_url):
        raise HTTPException(status_code=400, detail="Local repos have no upstream.")

    from_sha = repo_row.commit_sha
    if not from_sha:
        raise HTTPException(status_code=422, detail="Repo has no indexed commit SHA.")

    cache: dict = repo_row.upstream_diff_cache or {}
    for cached_key, cached_result in cache.items():
        cached_from, _, cached_to = cached_key.partition(":")
        if cached_from == from_sha:
            return cached_result

    try:
        to_sha = fetch_upstream_head(repo_row.source_url, repo_id)
    except CloneError:
        return {
            "repoId": repo_id,
            "fromSha": from_sha,
            "toSha": None,
            "available": False,
            "entities": [],
        }

    cache_key = f"{from_sha}:{to_sha}"
    if cache_key in cache:
        return cache[cache_key]

    clone_root = _common._repo_fs_root(repo_row)

    try:
        entity_changes = run_sem_diff(clone_root, from_sha, to_sha)
        result: dict = {
            "repoId": repo_id,
            "fromSha": from_sha,
            "toSha": to_sha,
            "available": True,
            "entities": [
                {
                    "entityName": ec.entity_name,
                    "entityType": ec.entity_type,
                    "filePath": ec.file_path,
                    "changeType": ec.change_type,
                }
                for ec in entity_changes
            ],
        }
    except SemUnavailableError:
        result = {
            "repoId": repo_id,
            "fromSha": from_sha,
            "toSha": to_sha,
            "available": False,
            "entities": [],
        }

    repo_row.upstream_diff_cache = {**(repo_row.upstream_diff_cache or {}), cache_key: result}
    db.commit()

    return result


@router.get("/repos/{repo_id}/history/file")
def get_file_history(
    repo_id: str,
    path: str = Query(..., description="Repository-relative file path."),
    db: Session = Depends(get_db),
    owner_id: uuid.UUID = Depends(get_current_user_id),
) -> dict:
    """Per-file commit history: totalCommits, lastCommitDate, lastAuthorName, 24-week activity.

    Remote repos: requires history to have been pulled (404 otherwise).
    Local repos: always available. Path traversal outside the repo root → 400.
    """
    repo_row = _common._get_ready_repo(repo_id, db, owner_id)

    if is_hosted_url(repo_row.source_url) and not repo_row.git_history:
        raise HTTPException(
            status_code=404,
            detail="Git history not available — POST /repos/{repo_id}/history to pull it.",
        )

    repo_root = _common._repo_fs_root(repo_row)

    try:
        full_path = (repo_root / path).resolve()
        full_path.relative_to(repo_root.resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail="File path must stay inside the repository.")

    fh = extract_file_history(repo_root, path)

    return {
        "path": fh.path,
        "totalCommits": fh.total_commits,
        "lastCommitDate": fh.last_commit_date,
        "lastAuthorName": fh.last_author_name,
        "activityBuckets": [{"period": b.period, "count": b.count} for b in fh.activity_buckets],
    }
