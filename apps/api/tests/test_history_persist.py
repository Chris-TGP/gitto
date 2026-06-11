"""Tests for gitto/history-persist-backend: history persistence and GET /repos/{id}/history."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.core.auth import LOCAL_USER_ID


def _make_repo_row(git_history=None, status="ready"):
    row = MagicMock()
    row.repo_id = "github-owner-repo"
    row.name = "repo"
    row.source_url = "https://github.com/owner/repo"
    row.status = status
    row.git_history = git_history
    row.overview = {"graph": {"nodes": [], "edges": []}}
    row.is_shallow = False
    return row


def _make_history_result(total_commits=50):
    from app.core.history import ActivityBucketData, FileHistoryData, ContributorData, HistoryResult

    return HistoryResult(
        files=[FileHistoryData(path="foo.py", churn=5, last_commit_date="2026-06-07", hotspot_rank=1)],
        top_contributors=[ContributorData(name="Alice", commit_count=30)],
        activity_buckets=[ActivityBucketData(period="2026-W23", count=5)],
        total_commits=total_commits,
    )


class TestHistoryPersistence:
    def test_pull_history_stores_result_on_repo_row(self):
        """After POST /history the history payload is written to repo_row.git_history."""
        from app.routers.history import pull_repo_history

        repo_row = _make_repo_row()
        history = _make_history_result()
        db = MagicMock()

        with (
            patch("app.routers._common._get_ready_repo", return_value=repo_row),
            patch("app.routers._common._repo_fs_root", return_value=MagicMock()),
            patch("app.routers.history.is_hosted_url", return_value=False),
            patch("app.core.history.extract_git_history", return_value=history),
            patch("app.core.history.deepen_clone"),
        ):
            result = pull_repo_history("github-owner-repo", db=db, owner_id=LOCAL_USER_ID)

        assert result["totalCommits"] == 50
        assert result["status"] == "done"
        assert repo_row.git_history is not None
        assert repo_row.git_history["totalCommits"] == 50

    def test_pull_history_payload_structure(self):
        """Stored payload has expected keys."""
        from app.routers.history import pull_repo_history

        repo_row = _make_repo_row()
        history = _make_history_result()
        db = MagicMock()

        with (
            patch("app.routers._common._get_ready_repo", return_value=repo_row),
            patch("app.routers._common._repo_fs_root", return_value=MagicMock()),
            patch("app.routers.history.is_hosted_url", return_value=False),
            patch("app.core.history.extract_git_history", return_value=history),
            patch("app.core.history.deepen_clone"),
        ):
            result = pull_repo_history("github-owner-repo", db=db, owner_id=LOCAL_USER_ID)

        assert set(result.keys()) == {"status", "totalCommits", "files", "topContributors", "activityBuckets"}
        assert result["files"][0]["path"] == "foo.py"
        assert result["topContributors"][0]["name"] == "Alice"
        assert result["activityBuckets"][0]["period"] == "2026-W23"


class TestGetHistoryEndpoint:
    def test_returns_stored_history(self):
        """GET /history returns the stored git_history JSONB when present."""
        from app.routers.history import get_repo_history

        stored = {
            "status": "done",
            "totalCommits": 42,
            "files": [],
            "topContributors": [{"name": "Bob", "commitCount": 20}],
            "activityBuckets": [],
        }
        repo_row = _make_repo_row(git_history=stored)
        db = MagicMock()

        with patch("app.routers._common._get_ready_repo", return_value=repo_row):
            result = get_repo_history("github-owner-repo", db=db, owner_id=LOCAL_USER_ID)

        assert result["totalCommits"] == 42
        assert result["topContributors"][0]["name"] == "Bob"

    def test_returns_404_when_not_pulled(self):
        """GET /history raises 404 when git_history is None."""
        from fastapi import HTTPException

        from app.routers.history import get_repo_history

        repo_row = _make_repo_row(git_history=None)
        db = MagicMock()

        with patch("app.routers._common._get_ready_repo", return_value=repo_row):
            with pytest.raises(HTTPException) as exc_info:
                get_repo_history("github-owner-repo", db=db, owner_id=LOCAL_USER_ID)

        assert exc_info.value.status_code == 404

    def test_returns_404_when_git_history_empty_dict(self):
        """GET /history raises 404 when git_history is falsy."""
        from fastapi import HTTPException

        from app.routers.history import get_repo_history

        repo_row = _make_repo_row(git_history={})
        db = MagicMock()

        with patch("app.routers._common._get_ready_repo", return_value=repo_row):
            with pytest.raises(HTTPException) as exc_info:
                get_repo_history("github-owner-repo", db=db, owner_id=LOCAL_USER_ID)

        assert exc_info.value.status_code == 404


class TestCloneStatePersist:
    def test_pull_history_clears_is_shallow_for_hosted_repo(self):
        """After deepening a hosted clone, is_shallow=False + clone_depth=None are written."""
        from app.routers.history import pull_repo_history

        repo_row = _make_repo_row()
        repo_row.is_shallow = True
        repo_row.clone_depth = 1
        history = _make_history_result()
        db = MagicMock()

        with (
            patch("app.routers._common._get_ready_repo", return_value=repo_row),
            patch("app.routers._common._repo_fs_root", return_value=MagicMock()),
            patch("app.routers.history.is_hosted_url", return_value=True),
            patch("app.core.cloner.get_max_clone_bytes", return_value=500_000_000),
            patch("app.core.history.deepen_clone"),
            patch("app.core.history.extract_git_history", return_value=history),
        ):
            pull_repo_history("github-owner-repo", db=db, owner_id=LOCAL_USER_ID)

        assert repo_row.is_shallow is False
        assert repo_row.clone_depth is None

    def test_pull_history_does_not_touch_is_shallow_for_local_repo(self):
        """Local repos skip deepening — is_shallow is untouched."""
        from app.routers.history import pull_repo_history

        repo_row = _make_repo_row()
        repo_row.is_shallow = False
        repo_row.clone_depth = None
        history = _make_history_result()
        db = MagicMock()

        with (
            patch("app.routers._common._get_ready_repo", return_value=repo_row),
            patch("app.routers._common._repo_fs_root", return_value=MagicMock()),
            patch("app.routers.history.is_hosted_url", return_value=False),
            patch("app.core.history.extract_git_history", return_value=history),
        ):
            pull_repo_history("github-owner-repo", db=db, owner_id=LOCAL_USER_ID)

        assert repo_row.is_shallow is False
        assert repo_row.clone_depth is None
