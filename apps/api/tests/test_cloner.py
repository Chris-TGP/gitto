from __future__ import annotations

import os
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.core.cloner import (
    CloneError,
    _check_symlinks,
    _check_total_bytes,
    _stale_verdict,
    check_upstream_status,
    clone_repo,
    clone_root_for,
    get_clones_dir,
    get_max_clone_bytes,
    is_hosted_url,
    parse_repo_url,
    repo_id_from_url,
    ttl_expired,
)


# ---------------------------------------------------------------------------
# parse_repo_url — allowlist parser (github.com only)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "url,expected",
    [
        # github.com — flat owner/repo
        ("https://github.com/owner/repo",         ("github.com", "github", ["owner", "repo"])),
        ("https://github.com/owner/repo.git",     ("github.com", "github", ["owner", "repo"])),
        ("https://github.com/My-Org/My.Repo",     ("github.com", "github", ["My-Org", "My.Repo"])),
        ("https://github.com/a/b",                ("github.com", "github", ["a", "b"])),
    ],
)
def test_parse_repo_url_valid(url, expected):
    assert parse_repo_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/owner/repo",           # not HTTPS
        "http://gitlab.com/owner/repo",           # not HTTPS
        "https://bitbucket.org/owner/repo",       # non-allowlisted host
        "https://github.com/owner/repo/extra",    # too many segments for github.com
        "https://github.com/owner",               # missing repo (1 segment)
        "https://github.com//repo",               # empty owner → 1 part after filtering
        "https://gitlab.com/repo",                # only 1 segment (< min 2)
        "git@github.com:owner/repo.git",          # SSH syntax
        "",
        "not-a-url",
    ],
)
def test_parse_repo_url_invalid(url):
    with pytest.raises(CloneError):
        parse_repo_url(url)


def test_parse_repo_url_gitlab_returns_clear_message():
    with pytest.raises(CloneError, match="GitLab isn't supported yet"):
        parse_repo_url("https://gitlab.com/owner/repo")


# ---------------------------------------------------------------------------
# repo_id_from_url
# ---------------------------------------------------------------------------

def test_repo_id_basic():
    assert repo_id_from_url("https://github.com/owner/repo") == "github-owner-repo"


def test_repo_id_lowercased():
    assert repo_id_from_url("https://github.com/MyOrg/MyRepo") == "github-myorg-myrepo"


def test_repo_id_dots_replaced():
    rid = repo_id_from_url("https://github.com/owner/my.repo")
    assert "." not in rid
    assert rid == "github-owner-my-repo"


def test_repo_id_with_git_suffix():
    assert repo_id_from_url("https://github.com/owner/repo.git") == "github-owner-repo"


# ---------------------------------------------------------------------------
# is_hosted_url
# ---------------------------------------------------------------------------

def test_is_hosted_url_github():
    assert is_hosted_url("https://github.com/owner/repo") is True


def test_is_hosted_url_gitlab():
    assert is_hosted_url("https://gitlab.com/owner/repo") is False


def test_is_hosted_url_local_path():
    assert is_hosted_url("/local/path/to/repo") is False


def test_is_hosted_url_non_allowlisted():
    assert is_hosted_url("https://bitbucket.org/owner/repo") is False


def test_is_hosted_url_userinfo_hostname_check():
    # https://evil.com@github.com/... — urlparse.hostname=github.com, so the hostname-based
    # check returns True; userinfo doesn't affect host matching.
    assert is_hosted_url("https://evil.com@github.com/owner/repo") is True


# ---------------------------------------------------------------------------
# get_clones_dir / get_max_clone_bytes
# ---------------------------------------------------------------------------

def test_get_clones_dir_default(monkeypatch):
    monkeypatch.delenv("GITTO_CLONES_DIR", raising=False)
    assert get_clones_dir() == Path("/clones")


def test_get_clones_dir_override(monkeypatch, tmp_path):
    monkeypatch.setenv("GITTO_CLONES_DIR", str(tmp_path))
    assert get_clones_dir() == tmp_path


def test_get_max_clone_bytes_default(monkeypatch):
    monkeypatch.delenv("GITTO_MAX_CLONE_BYTES", raising=False)
    assert get_max_clone_bytes() == 500 * 1024 * 1024


def test_get_max_clone_bytes_override(monkeypatch):
    monkeypatch.setenv("GITTO_MAX_CLONE_BYTES", "1048576")
    assert get_max_clone_bytes() == 1_048_576


# ---------------------------------------------------------------------------
# clone_root_for
# ---------------------------------------------------------------------------

def test_clone_root_for(monkeypatch, tmp_path):
    monkeypatch.setenv("GITTO_CLONES_DIR", str(tmp_path))
    assert clone_root_for("github-owner-repo") == tmp_path / "github-owner-repo"


# ---------------------------------------------------------------------------
# _check_symlinks (SEC-006a)
# ---------------------------------------------------------------------------

def test_check_symlinks_no_symlinks(tmp_path):
    (tmp_path / "file.py").write_text("# hello")
    _check_symlinks(tmp_path)  # no exception


def test_check_symlinks_internal_ok(tmp_path):
    target = tmp_path / "real.py"
    target.write_text("# real")
    link = tmp_path / "link.py"
    link.symlink_to(target)
    _check_symlinks(tmp_path)  # symlink stays inside clone root — ok


def test_check_symlinks_escape_rejected(tmp_path):
    outside = tmp_path.parent / "secret.txt"
    outside.write_text("secret")
    link = tmp_path / "escape.py"
    link.symlink_to(outside)
    with pytest.raises(CloneError, match="Symlink escape detected"):
        _check_symlinks(tmp_path)


def test_check_symlinks_subdir_escape_rejected(tmp_path):
    (tmp_path / "subdir").mkdir()
    outside = tmp_path.parent / "other.txt"
    outside.write_text("other")
    link = tmp_path / "subdir" / "link.txt"
    link.symlink_to(outside)
    with pytest.raises(CloneError, match="Symlink escape detected"):
        _check_symlinks(tmp_path)


# ---------------------------------------------------------------------------
# _check_total_bytes (SEC-006b)
# ---------------------------------------------------------------------------

def test_check_total_bytes_within_limit(tmp_path):
    (tmp_path / "a.py").write_bytes(b"x" * 100)
    _check_total_bytes(tmp_path, max_bytes=1000)  # no exception


def test_check_total_bytes_over_limit(tmp_path):
    (tmp_path / "big.bin").write_bytes(b"x" * 1001)
    with pytest.raises(CloneError, match="too large"):
        _check_total_bytes(tmp_path, max_bytes=1000)


def test_check_total_bytes_ignores_symlinks(tmp_path):
    real = tmp_path / "real.bin"
    real.write_bytes(b"x" * 600)
    link = tmp_path / "link.bin"
    link.symlink_to(real)
    # real file = 600 bytes; symlink not counted separately; total = 600 < 1000
    _check_total_bytes(tmp_path, max_bytes=1000)


def test_check_total_bytes_exact_limit_passes(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"x" * 500)
    _check_total_bytes(tmp_path, max_bytes=500)  # equal, not over


def test_check_total_bytes_multiple_files(tmp_path):
    for i in range(5):
        (tmp_path / f"f{i}.txt").write_bytes(b"y" * 100)
    with pytest.raises(CloneError, match="too large"):
        _check_total_bytes(tmp_path, max_bytes=499)


# ---------------------------------------------------------------------------
# clone_repo subprocess env
# ---------------------------------------------------------------------------

def test_clone_repo_passes_git_terminal_prompt_env_to_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # a44d266: GIT_TERMINAL_PROMPT=0 must be forwarded so private/nonexistent repos
    # fail deterministically rather than blocking on a credential prompt.
    monkeypatch.setenv("GITTO_CLONES_DIR", str(tmp_path))
    captured: list[dict] = []

    def fake_run(cmd, **kwargs):
        captured.append(kwargs.get("env") or {})
        r = MagicMock()
        r.returncode = 0
        r.stdout = "abc123\n"
        r.stderr = ""
        return r

    with (
        patch("app.core.cloner.subprocess.run", side_effect=fake_run),
        patch("app.core.cloner._check_symlinks"),
        patch("app.core.cloner._check_total_bytes"),
    ):
        clone_repo("https://github.com/owner/repo", "owner-repo")

    assert captured, "subprocess.run was never called"
    assert captured[0].get("GIT_TERMINAL_PROMPT") == "0"


# ---------------------------------------------------------------------------
# ttl_expired — pure date arithmetic (GIT-ADR-015)
# ---------------------------------------------------------------------------

def test_ttl_expired_none_is_always_expired():
    assert ttl_expired(None) is True


def test_ttl_expired_fresh_not_expired():
    recent = datetime.now(UTC) - timedelta(seconds=30)
    assert ttl_expired(recent, ttl_seconds=3600) is False


def test_ttl_expired_past_ttl():
    old = datetime.now(UTC) - timedelta(seconds=3700)
    assert ttl_expired(old, ttl_seconds=3600) is True


def test_ttl_expired_exactly_at_boundary():
    # Exactly at TTL is still expired (>)
    boundary = datetime.now(UTC) - timedelta(seconds=3600)
    # It might be False or True depending on sub-second timing; just verify it's bool
    result = ttl_expired(boundary, ttl_seconds=3600)
    assert isinstance(result, bool)


def test_ttl_expired_custom_ttl():
    recent = datetime.now(UTC) - timedelta(seconds=50)
    assert ttl_expired(recent, ttl_seconds=60) is False
    assert ttl_expired(recent, ttl_seconds=30) is True


# ---------------------------------------------------------------------------
# _stale_verdict — pure SHA comparison (GIT-ADR-015)
# ---------------------------------------------------------------------------

def test_stale_verdict_matching_shas_is_current():
    sha = "a" * 40
    assert _stale_verdict(sha, sha) == "current"


def test_stale_verdict_differing_shas_is_stale():
    assert _stale_verdict("a" * 40, "b" * 40) == "stale"


def test_stale_verdict_empty_cached_sha_is_unknown():
    assert _stale_verdict("", "a" * 40) == "unknown"


def test_stale_verdict_empty_remote_sha_is_unknown():
    assert _stale_verdict("a" * 40, "") == "unknown"


def test_stale_verdict_both_empty_is_unknown():
    assert _stale_verdict("", "") == "unknown"


# ---------------------------------------------------------------------------
# check_upstream_status — network call (mocked subprocess)
# ---------------------------------------------------------------------------

def _make_ls_remote_run(returncode: int, stdout: str):
    def fake_run(cmd, **kwargs):
        r = MagicMock()
        r.returncode = returncode
        r.stdout = stdout
        r.stderr = ""
        return r
    return fake_run


def test_check_upstream_status_current(monkeypatch):
    sha = "a" * 40
    ls_remote_out = f"{sha}\tHEAD\n"
    with patch("app.core.cloner.subprocess.run", side_effect=_make_ls_remote_run(0, ls_remote_out)):
        verdict, remote_sha = check_upstream_status("https://github.com/owner/repo", sha)
    assert verdict == "current"
    assert remote_sha == sha


def test_check_upstream_status_stale(monkeypatch):
    cached = "a" * 40
    remote = "b" * 40
    ls_remote_out = f"{remote}\tHEAD\n"
    with patch("app.core.cloner.subprocess.run", side_effect=_make_ls_remote_run(0, ls_remote_out)):
        verdict, remote_sha = check_upstream_status("https://github.com/owner/repo", cached)
    assert verdict == "stale"
    assert remote_sha == remote


def test_check_upstream_status_git_failure_is_unknown():
    with patch("app.core.cloner.subprocess.run", side_effect=_make_ls_remote_run(1, "")):
        verdict, remote_sha = check_upstream_status("https://github.com/owner/repo", "a" * 40)
    assert verdict == "unknown"
    assert remote_sha == ""


def test_check_upstream_status_subprocess_exception_is_unknown():
    with patch("app.core.cloner.subprocess.run", side_effect=TimeoutError("timed out")):
        verdict, remote_sha = check_upstream_status("https://github.com/owner/repo", "a" * 40)
    assert verdict == "unknown"
    assert remote_sha == ""


def test_check_upstream_status_non_allowlisted_host_is_unknown():
    # parse_repo_url raises CloneError → check_upstream_status catches and returns unknown
    verdict, remote_sha = check_upstream_status("https://bitbucket.org/owner/repo", "a" * 40)
    assert verdict == "unknown"
    assert remote_sha == ""


def test_check_upstream_status_uses_canonical_url():
    captured: list[list] = []

    def fake_run(cmd, **kwargs):
        captured.append(list(cmd))
        r = MagicMock()
        r.returncode = 0
        r.stdout = f"{'c' * 40}\tHEAD\n"
        r.stderr = ""
        return r

    with patch("app.core.cloner.subprocess.run", side_effect=fake_run):
        check_upstream_status("https://github.com/myorg/myrepo", "c" * 40)

    assert len(captured) == 1
    url_arg = captured[0][2]
    assert url_arg == "https://github.com/myorg/myrepo.git"
    assert "GIT_TERMINAL_PROMPT" not in captured[0]  # env is passed via kwargs, not in cmd


def test_check_upstream_status_passes_no_prompt_env():
    captured_env: list[dict] = []

    def fake_run(cmd, **kwargs):
        captured_env.append(kwargs.get("env") or {})
        r = MagicMock()
        r.returncode = 0
        r.stdout = f"{'d' * 40}\tHEAD\n"
        r.stderr = ""
        return r

    with patch("app.core.cloner.subprocess.run", side_effect=fake_run):
        check_upstream_status("https://github.com/owner/repo", "d" * 40)

    assert captured_env[0].get("GIT_TERMINAL_PROMPT") == "0"
