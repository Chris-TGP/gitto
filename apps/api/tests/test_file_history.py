"""Real-git integration tests for GET /repos/{repo_id}/history/file.

Uses git init + real commits so the test verifies the actual git invocation,
not just a string parser fed its own output.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
_REPO_ID = "fh-test-repo"
_GIT_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "Alice",
    "GIT_AUTHOR_EMAIL": "alice@example.com",
    "GIT_COMMITTER_NAME": "Alice",
    "GIT_COMMITTER_EMAIL": "alice@example.com",
}


def _init_repo(path: Path) -> None:
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True, env=_GIT_ENV)
    subprocess.run(["git", "config", "user.email", "alice@example.com"], cwd=path, check=True, capture_output=True, env=_GIT_ENV)
    subprocess.run(["git", "config", "user.name", "Alice"], cwd=path, check=True, capture_output=True, env=_GIT_ENV)


def _commit_file(path: Path, filename: str, content: str, msg: str) -> None:
    (path / filename).write_text(content)
    subprocess.run(["git", "add", filename], cwd=path, check=True, capture_output=True, env=_GIT_ENV)
    subprocess.run(["git", "commit", "-m", msg], cwd=path, check=True, capture_output=True, env=_GIT_ENV)


def _make_repo_row(repo_path: Path, *, hosted: bool = False, has_history: bool = True) -> MagicMock:
    row = MagicMock()
    row.source_url = "https://github.com/example/repo" if hosted else str(repo_path)
    row.git_history = {"status": "done"} if has_history else None
    row.status = "ready"
    row.overview = {}
    return row


def _get(repo_path: Path, file_path: str, *, hosted: bool = False, has_history: bool = True):
    row = _make_repo_row(repo_path, hosted=hosted, has_history=has_history)
    with (
        patch("app.routers._common._get_ready_repo", return_value=row),
        patch("app.routers._common._repo_fs_root", return_value=repo_path),
        patch("app.routers.history.is_hosted_url", return_value=hosted),
    ):
        return client.get(f"/repos/{_REPO_ID}/history/file", params={"path": file_path})


# ---------------------------------------------------------------------------
# Happy-path: real commits
# ---------------------------------------------------------------------------

def test_file_history_returns_correct_shape(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit_file(tmp_path, "target.py", "# v1\n", "first")
    _commit_file(tmp_path, "target.py", "# v2\n", "second")
    _commit_file(tmp_path, "target.py", "# v3\n", "third")

    resp = _get(tmp_path, "target.py")
    assert resp.status_code == 200
    body = resp.json()

    assert body["path"] == "target.py"
    assert body["totalCommits"] == 3
    assert body["lastAuthorName"] == "Alice"
    assert body["lastCommitDate"] is not None  # ISO date string present
    # 24 activity buckets with YYYY-WNN labels
    buckets = body["activityBuckets"]
    assert len(buckets) == 24
    assert all(re.match(r"^\d{4}-W\d{2}$", b["period"]) for b in buckets)
    # all 3 commits were made right now → they all land in the current week
    assert sum(b["count"] for b in buckets) == 3


def test_file_history_current_week_bucket_holds_commits(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit_file(tmp_path, "app.py", "x = 1\n", "c1")
    _commit_file(tmp_path, "app.py", "x = 2\n", "c2")

    resp = _get(tmp_path, "app.py")
    assert resp.status_code == 200
    body = resp.json()

    last_bucket = body["activityBuckets"][-1]  # current week is last
    assert last_bucket["count"] == 2


# ---------------------------------------------------------------------------
# Empty history: file not in the index
# ---------------------------------------------------------------------------

def test_file_history_unknown_file_returns_zero_commits(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit_file(tmp_path, "other.py", "pass\n", "init")

    resp = _get(tmp_path, "nonexistent.py")
    assert resp.status_code == 200
    body = resp.json()

    assert body["totalCommits"] == 0
    assert body["lastCommitDate"] is None
    assert body["lastAuthorName"] is None
    assert len(body["activityBuckets"]) == 24


# ---------------------------------------------------------------------------
# Local repo: always available even when git_history is None
# ---------------------------------------------------------------------------

def test_local_repo_does_not_require_git_history(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit_file(tmp_path, "lib.py", "# lib\n", "add lib")

    resp = _get(tmp_path, "lib.py", hosted=False, has_history=False)
    assert resp.status_code == 200
    assert resp.json()["totalCommits"] == 1


# ---------------------------------------------------------------------------
# Remote repo without history pulled → 404
# ---------------------------------------------------------------------------

def test_remote_repo_without_history_returns_404(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit_file(tmp_path, "main.py", "# main\n", "init")

    resp = _get(tmp_path, "main.py", hosted=True, has_history=False)
    assert resp.status_code == 404
    assert "history" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Path traversal → 400
# ---------------------------------------------------------------------------

def test_path_traversal_returns_400(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit_file(tmp_path, "safe.py", "x = 1\n", "init")

    resp = _get(tmp_path, "../outside.py")
    assert resp.status_code == 400
    assert "repository" in resp.json()["detail"].lower()


def test_absolute_path_traversal_returns_400(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit_file(tmp_path, "safe.py", "x = 1\n", "init")

    resp = _get(tmp_path, "/etc/passwd")
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# _get_ready_repo guard paths (404 / 202)
# ---------------------------------------------------------------------------

def test_file_history_returns_404_for_missing_repo() -> None:
    with patch("app.routers._common._get_ready_repo", side_effect=Exception("404")):
        pass  # _get_ready_repo raises HTTPException directly, use client directly
    with patch("app.routers._common.get_repo", return_value=None):
        resp = client.get("/repos/nobody-nowhere/history/file", params={"path": "main.py"})
    assert resp.status_code == 404


def test_file_history_returns_202_while_indexing() -> None:
    row = MagicMock()
    row.status = "cloning"
    row.overview = None
    with patch("app.routers._common.get_repo", return_value=row):
        resp = client.get("/repos/fh-test-repo/history/file", params={"path": "main.py"})
    assert resp.status_code == 202


# ---------------------------------------------------------------------------
# HistoryError → 422
# ---------------------------------------------------------------------------

def test_file_history_returns_422_on_history_error(tmp_path: Path) -> None:
    from app.core.history import HistoryError
    _init_repo(tmp_path)
    _commit_file(tmp_path, "src.py", "x = 1\n", "init")
    row = _make_repo_row(tmp_path, hosted=False)
    with (
        patch("app.routers._common._get_ready_repo", return_value=row),
        patch("app.routers._common._repo_fs_root", return_value=tmp_path),
        patch("app.routers.history.is_hosted_url", return_value=False),
        patch("app.routers.history.extract_file_history",
              side_effect=HistoryError("git log failed")),
    ):
        resp = client.get(f"/repos/{_REPO_ID}/history/file", params={"path": "src.py"})
    assert resp.status_code == 422
    assert "git log failed" in resp.json()["detail"]
