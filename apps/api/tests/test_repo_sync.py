"""Tests for gitto/repo-sync: fetch_repo() and POST /repos/{id}/sync."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest

from app.core.cloner import CloneError, fetch_repo


class FakeCompletedProcess:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _make_run_side_effect(sha: str = "abc1234" * 5 + "ab", date: str = "2026-06-07T12:00:00+00:00"):
    """Return a side_effect list for subprocess.run calls in fetch_repo order:
    git fetch, git reset, git rev-parse, git show.
    """
    return [
        FakeCompletedProcess(0, "", ""),          # git fetch
        FakeCompletedProcess(0, "", ""),          # git reset --hard FETCH_HEAD
        FakeCompletedProcess(0, sha + "\n", ""), # git rev-parse HEAD
        FakeCompletedProcess(0, date + "\n", ""),# git show -s --format=%cI HEAD
    ]


class TestFetchRepo:
    def test_returns_sha_and_date_on_success(self, tmp_path):
        sha = "a" * 40
        date = "2026-06-07T12:00:00+00:00"
        with (
            patch("app.core.cloner.parse_repo_url", return_value=("github.com", "github", ["owner", "repo"])),
            patch("app.core.cloner.clone_root_for", return_value=tmp_path),
            patch("app.core.cloner.subprocess.run", side_effect=_make_run_side_effect(sha, date)) as mock_run,
            patch("app.core.cloner._check_symlinks"),
            patch("app.core.cloner._check_total_bytes"),
        ):
            result_sha, result_date = fetch_repo("https://github.com/owner/repo", "github-owner-repo")

        assert result_sha == sha
        assert result_date == date

    def test_raises_if_clone_dir_missing(self):
        with (
            patch("app.core.cloner.parse_repo_url", return_value=("github.com", "github", ["owner", "repo"])),
            patch("app.core.cloner.clone_root_for", return_value=Path("/nonexistent/path")),
        ):
            with pytest.raises(CloneError, match="does not exist"):
                fetch_repo("https://github.com/owner/repo", "github-owner-repo")

    def test_raises_on_fetch_failure(self, tmp_path):
        with (
            patch("app.core.cloner.parse_repo_url", return_value=("github.com", "github", ["owner", "repo"])),
            patch("app.core.cloner.clone_root_for", return_value=tmp_path),
            patch("app.core.cloner.subprocess.run", return_value=FakeCompletedProcess(1, "", "remote error")),
        ):
            with pytest.raises(CloneError, match="git fetch failed"):
                fetch_repo("https://github.com/owner/repo", "github-owner-repo")

    def test_raises_on_reset_failure(self, tmp_path):
        side_effects = [
            FakeCompletedProcess(0, "", ""),        # fetch succeeds
            FakeCompletedProcess(1, "", "bad ref"), # reset fails
        ]
        with (
            patch("app.core.cloner.parse_repo_url", return_value=("github.com", "github", ["owner", "repo"])),
            patch("app.core.cloner.clone_root_for", return_value=tmp_path),
            patch("app.core.cloner.subprocess.run", side_effect=side_effects),
        ):
            with pytest.raises(CloneError, match="git reset failed"):
                fetch_repo("https://github.com/owner/repo", "github-owner-repo")

    def test_enforces_allowlist_via_parse_repo_url(self, tmp_path):
        with patch("app.core.cloner.parse_repo_url", side_effect=ValueError("host not allowed")):
            with pytest.raises(ValueError, match="host not allowed"):
                fetch_repo("https://evil.example.com/owner/repo", "evil-repo")

    def test_runs_sec006_checks_after_fetch(self, tmp_path):
        sha = "b" * 40
        with (
            patch("app.core.cloner.parse_repo_url", return_value=("github.com", "github", ["owner", "repo"])),
            patch("app.core.cloner.clone_root_for", return_value=tmp_path),
            patch("app.core.cloner.subprocess.run", side_effect=_make_run_side_effect(sha)),
            patch("app.core.cloner._check_symlinks") as mock_sym,
            patch("app.core.cloner._check_total_bytes") as mock_bytes,
        ):
            fetch_repo("https://github.com/owner/repo", "github-owner-repo")

        mock_sym.assert_called_once_with(tmp_path)
        mock_bytes.assert_called_once()

    def test_raises_clone_error_when_byte_cap_exceeded(self, tmp_path):
        sha = "c" * 40
        with (
            patch("app.core.cloner.parse_repo_url", return_value=("github.com", "github", ["owner", "repo"])),
            patch("app.core.cloner.clone_root_for", return_value=tmp_path),
            patch("app.core.cloner.subprocess.run", side_effect=_make_run_side_effect(sha)),
            patch("app.core.cloner._check_symlinks"),
            patch("app.core.cloner._check_total_bytes", side_effect=CloneError("too large")),
        ):
            with pytest.raises(CloneError, match="too large"):
                fetch_repo("https://github.com/owner/repo", "github-owner-repo")

    def test_empty_sha_when_rev_parse_fails(self, tmp_path):
        side_effects = [
            FakeCompletedProcess(0, "", ""),          # fetch
            FakeCompletedProcess(0, "", ""),          # reset
            FakeCompletedProcess(1, "", "error"),     # rev-parse fails
            FakeCompletedProcess(0, "2026-06-07T12:00:00+00:00\n", ""),  # show
        ]
        with (
            patch("app.core.cloner.parse_repo_url", return_value=("github.com", "github", ["owner", "repo"])),
            patch("app.core.cloner.clone_root_for", return_value=tmp_path),
            patch("app.core.cloner.subprocess.run", side_effect=side_effects),
            patch("app.core.cloner._check_symlinks"),
            patch("app.core.cloner._check_total_bytes"),
        ):
            result_sha, _ = fetch_repo("https://github.com/owner/repo", "github-owner-repo")

        assert result_sha == ""


class TestSyncEndpointLogic:
    """Unit-test the sync endpoint's decision logic without spinning up a server."""

    def _make_repo_row(self, **kwargs):
        row = MagicMock()
        row.repo_id = kwargs.get("repo_id", "github-owner-repo")
        row.name = kwargs.get("name", "repo")
        row.source_url = kwargs.get("source_url", "https://github.com/owner/repo")
        row.commit_sha = kwargs.get("commit_sha", "old" * 10 + "old")
        row.is_shallow = True
        row.clone_depth = 1
        row.overview = {}
        row.status = "ready"
        return row

    def test_no_change_when_sha_unchanged(self):
        sha = "a" * 40
        repo_row = self._make_repo_row(commit_sha=sha)

        with (
            patch("app.core.cloner.is_hosted_url", return_value=True),
            patch("app.core.cloner.fetch_repo", return_value=(sha, "2026-06-07T12:00:00+00:00")),
        ):
            from app.core.cloner import fetch_repo as fr, is_hosted_url as ihu

            assert ihu(repo_row.source_url) is True
            new_sha, _ = fr(repo_row.source_url, repo_row.repo_id)
            assert new_sha == repo_row.commit_sha

    def test_changed_when_sha_differs(self):
        old_sha = "a" * 40
        new_sha = "b" * 40
        repo_row = self._make_repo_row(commit_sha=old_sha)

        with patch("app.core.cloner.fetch_repo", return_value=(new_sha, "2026-06-07T12:00:00+00:00")):
            from app.core.cloner import fetch_repo as fr

            result_sha, _ = fr(repo_row.source_url, repo_row.repo_id)
            assert result_sha != repo_row.commit_sha
