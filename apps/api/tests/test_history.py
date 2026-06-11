"""Tests for history.py — GIT-ADR-014. Network-free: uses fixture git repos in tmp_path."""
from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.history import (
    HistoryError,
    HistoryResult,
    _github_profile_url,
    _is_shallow_clone,
    _parse_git_log,
    _restore_shallow,
    deepen_clone,
    extract_git_history,
)


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

def _init_repo(path: Path) -> None:
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "test@test.local"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Test User"], check=True, capture_output=True)


def _commit(path: Path, message: str, files: dict[str, str], author: str = "Test User") -> str:
    """Write files, stage, and commit. Returns commit SHA."""
    for name, content in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(content)
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True, capture_output=True)
    env_extra = {
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": f"{author.replace(' ', '').lower()}@test.local",
        "GIT_COMMITTER_NAME": author,
        "GIT_COMMITTER_EMAIL": f"{author.replace(' ', '').lower()}@test.local",
    }
    import os
    env = {**os.environ, **env_extra}
    result = subprocess.run(
        ["git", "-C", str(path), "commit", "-m", message],
        check=True, capture_output=True, env=env,
    )
    sha = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    return sha


# ---------------------------------------------------------------------------
# _is_shallow_clone
# ---------------------------------------------------------------------------

def test_is_shallow_clone_false_for_normal_repo(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    assert not _is_shallow_clone(tmp_path)


def test_is_shallow_clone_true_when_shallow_file_present(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / ".git" / "shallow").write_text("abc\n")
    assert _is_shallow_clone(tmp_path)


# ---------------------------------------------------------------------------
# extract_git_history
# ---------------------------------------------------------------------------

def test_extract_git_history_empty_repo(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    result = extract_git_history(tmp_path)
    assert result.total_commits == 0
    assert result.files == []
    assert result.top_contributors == []
    assert result.activity_buckets == []


def test_extract_git_history_single_commit(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit(tmp_path, "initial", {"main.py": "print('hello')\n"})

    result = extract_git_history(tmp_path)

    assert result.total_commits == 1
    assert len(result.files) == 1
    assert result.files[0].path == "main.py"
    assert result.files[0].churn == 1
    assert result.files[0].hotspot_rank == 1.0
    assert result.files[0].last_commit_date != ""
    assert len(result.top_contributors) == 1
    assert result.top_contributors[0].name == "Test User"
    assert result.top_contributors[0].commit_count == 1
    assert len(result.activity_buckets) == 1


def test_extract_git_history_churn_counts_multiple_commits(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit(tmp_path, "add main", {"main.py": "v1\n", "util.py": "u1\n"})
    _commit(tmp_path, "edit main", {"main.py": "v2\n"})
    _commit(tmp_path, "edit main again", {"main.py": "v3\n"})

    result = extract_git_history(tmp_path)

    assert result.total_commits == 3
    churn_by_path = {f.path: f.churn for f in result.files}
    assert churn_by_path["main.py"] == 3
    assert churn_by_path["util.py"] == 1

    # main.py should be hotspot_rank = 1.0; util.py = 1/3 ≈ 0.3333
    main_entry = next(f for f in result.files if f.path == "main.py")
    util_entry = next(f for f in result.files if f.path == "util.py")
    assert main_entry.hotspot_rank == 1.0
    assert util_entry.hotspot_rank == pytest.approx(1 / 3, abs=0.001)


def test_extract_git_history_multiple_contributors(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit(tmp_path, "alice commit", {"a.py": "x\n"}, author="Alice Smith")
    _commit(tmp_path, "bob commit", {"b.py": "y\n"}, author="Bob Jones")
    _commit(tmp_path, "alice again", {"c.py": "z\n"}, author="Alice Smith")

    result = extract_git_history(tmp_path)

    by_name = {c.name: c.commit_count for c in result.top_contributors}
    assert by_name["Alice Smith"] == 2
    assert by_name["Bob Jones"] == 1
    # Alice should be listed first (highest count)
    assert result.top_contributors[0].name == "Alice Smith"


def test_extract_git_history_activity_buckets_non_empty(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit(tmp_path, "first", {"f.py": "1\n"})
    _commit(tmp_path, "second", {"g.py": "2\n"})

    result = extract_git_history(tmp_path)

    # Both commits land in the same ISO week (they're run in the same test)
    assert len(result.activity_buckets) >= 1
    total = sum(b.count for b in result.activity_buckets)
    assert total == result.total_commits


def test_extract_git_history_files_ordered_by_churn_desc(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit(tmp_path, "c1", {"hot.py": "1\n", "cold.py": "c\n"})
    _commit(tmp_path, "c2", {"hot.py": "2\n"})
    _commit(tmp_path, "c3", {"hot.py": "3\n"})

    result = extract_git_history(tmp_path)

    assert result.files[0].path == "hot.py"
    assert result.files[-1].path == "cold.py"


# ---------------------------------------------------------------------------
# deepen_clone — security guards (mocked to avoid real network)
# ---------------------------------------------------------------------------

def test_deepen_clone_skips_if_not_shallow(tmp_path: Path) -> None:
    """Non-shallow repo: deepen_clone returns without calling git fetch."""
    _init_repo(tmp_path)
    _commit(tmp_path, "init", {"x.py": "x\n"})
    # No .git/shallow → not shallow

    called = []
    def fake_check(p):
        called.append(p)

    # Should return immediately — no fetch subprocess
    deepen_clone(tmp_path, fake_check)

    assert called == []  # check_bytes_fn never called


def test_deepen_clone_raises_history_error_on_fetch_failure(tmp_path: Path) -> None:
    """If git fetch fails, HistoryError is raised."""
    _init_repo(tmp_path)
    _commit(tmp_path, "init", {"x.py": "x\n"})
    (tmp_path / ".git" / "shallow").write_text("fake\n")  # mark as shallow

    with patch("subprocess.run") as mock_run:
        mock_run.return_value.returncode = 128
        mock_run.return_value.stderr = "fatal: not a git repo"
        with pytest.raises(HistoryError, match="git fetch failed"):
            deepen_clone(tmp_path, lambda p: None)


def test_deepen_clone_restores_shallow_on_byte_check_failure(tmp_path: Path) -> None:
    """If byte check fails after fetch, shallow state is restored and HistoryError raised."""
    _init_repo(tmp_path)
    _commit(tmp_path, "init", {"x.py": "x\n"})
    (tmp_path / ".git" / "shallow").write_text("fake\n")

    restore_calls = []

    def fail_check(p):
        raise Exception("too big")

    with patch("subprocess.run") as mock_run, \
         patch("app.core.history._restore_shallow", side_effect=lambda p: restore_calls.append(p)) as mock_restore:
        # First call = successful fetch
        mock_run.return_value.returncode = 0
        mock_run.return_value.stderr = ""

        with pytest.raises(HistoryError, match="exceeded size limit"):
            deepen_clone(tmp_path, fail_check)

    assert len(restore_calls) == 1


# ---------------------------------------------------------------------------
# Endpoint integration — basic smoke test via _parse_git_log
# ---------------------------------------------------------------------------

def test_parse_git_log_returns_records(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _commit(tmp_path, "add file", {"hello.py": "print('hi')\n"})

    records = _parse_git_log(tmp_path, max_count=10)

    assert len(records) == 1
    assert records[0].author_name == "Test User"
    assert "hello.py" in records[0].files
    assert records[0].date_str != ""


def test_parse_git_log_respects_max_count(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    for i in range(5):
        _commit(tmp_path, f"commit {i}", {f"f{i}.py": f"{i}\n"})

    records = _parse_git_log(tmp_path, max_count=3)
    assert len(records) == 3


def test_parse_git_log_author_name_with_angle_brackets(tmp_path: Path) -> None:
    """If git log output contains '<<' in the author-name field (e.g. via a mailmap alias),
    the parser must still produce the correct CommitRecord (bug 5: use %x1f sentinel).

    Git sanitises <> from %aN in practice, so this test injects a crafted stdout to verify
    the parsing logic directly.  The fix replaces the '<<' delimiter in the --format string
    with git's %x1f (ASCII unit separator, 0x1f), which cannot appear in any real git field.
    """
    import unittest.mock as mock

    sha = "abc123def456abc123def456abc123def456abc123"
    # Crafted output in the fixed format: %x1f separates fields
    crafted_stdout = f">>{sha}\x1fAlice <<Alicia>>\x1falice@test.local\x1f2024-01-01\nhello.py\n"

    mock_result = mock.MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = crafted_stdout

    with mock.patch("app.core.history.subprocess.run", return_value=mock_result):
        records = _parse_git_log(tmp_path, max_count=10)

    assert len(records) == 1
    assert records[0].sha == sha
    assert records[0].author_name == "Alice <<Alicia>>"
    assert records[0].author_email == "alice@test.local"
    assert "hello.py" in records[0].files


# ---------------------------------------------------------------------------
# GitHub profile URL derivation (ADR-014 clearance 2026-06-07)
# ---------------------------------------------------------------------------

class TestGithubProfileUrl:
    def test_id_plus_username_noreply(self):
        assert _github_profile_url("12345+octocat@users.noreply.github.com") == "https://github.com/octocat"

    def test_username_only_noreply(self):
        assert _github_profile_url("octocat@users.noreply.github.com") == "https://github.com/octocat"

    def test_real_email_returns_none(self):
        assert _github_profile_url("user@gmail.com") is None

    def test_arbitrary_github_email_returns_none(self):
        assert _github_profile_url("user@github.com") is None

    def test_empty_string_returns_none(self):
        assert _github_profile_url("") is None

    def test_hyphenated_username(self):
        assert _github_profile_url("99+my-cool-user@users.noreply.github.com") == "https://github.com/my-cool-user"


def test_extract_git_history_contributor_has_profile_url(tmp_path: Path) -> None:
    """Contributor with GitHub noreply email gets a profile_url; local email gets None."""
    _init_repo(tmp_path)
    # Commit with a GitHub noreply email
    (tmp_path / "a.py").write_text("x")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True, capture_output=True)
    import os
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Octocat",
        "GIT_AUTHOR_EMAIL": "42+octocat@users.noreply.github.com",
        "GIT_COMMITTER_NAME": "Octocat",
        "GIT_COMMITTER_EMAIL": "42+octocat@users.noreply.github.com",
    }
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-m", "init"], check=True, capture_output=True, env=env)

    result = extract_git_history(tmp_path)
    assert result.top_contributors
    contrib = result.top_contributors[0]
    assert contrib.name == "Octocat"
    assert contrib.profile_url == "https://github.com/octocat"


def test_extract_git_history_local_email_no_profile_url(tmp_path: Path) -> None:
    """Contributor with a local/non-noreply email gets profile_url=None."""
    _init_repo(tmp_path)
    (tmp_path / "b.py").write_text("y")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True, capture_output=True)
    import os
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Local Dev",
        "GIT_AUTHOR_EMAIL": "dev@example.com",
        "GIT_COMMITTER_NAME": "Local Dev",
        "GIT_COMMITTER_EMAIL": "dev@example.com",
    }
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-m", "init"], check=True, capture_output=True, env=env)

    result = extract_git_history(tmp_path)
    assert result.top_contributors
    assert result.top_contributors[0].profile_url is None
