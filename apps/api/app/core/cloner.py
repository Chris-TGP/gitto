"""Remote repo cloner — safely fetches public repos from allowlisted hosts.

Only github.com is accepted (parse_repo_url enforces this).
Every clone goes through three safety checks before any file is read:
  - Symlink containment  — symlinks must resolve inside the repo root
  - Byte-bomb cap        — total clone size capped at GITTO_MAX_CLONE_BYTES (500 MB default)
  - No submodule recursion — --recurse-submodules is never passed

Clones are stored under GITTO_CLONES_DIR and reused across requests (idempotent).
Re-syncing an existing clone is handled by fetch_repo() (called from the /sync endpoint).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

# Host → (min_path_segments, max_path_segments or None)
# github.com: exactly /owner/repo (2 segments)
_ALLOWED_HOSTS: dict[str, tuple[int, int | None]] = {
    "github.com": (2, 2),
}

_SEGMENT_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]*$")

DEFAULT_CLONES_DIR = Path("/clones")
DEFAULT_MAX_CLONE_BYTES = 500 * 1024 * 1024  # 500 MB


class CloneError(Exception):
    pass


class InvalidRepoUrlError(CloneError):
    pass


class FetchError(CloneError):
    pass


def parse_repo_url(source_url: str) -> tuple[str, str, list[str]]:
    """Parse a public GitHub URL.

    Returns (host, host_tag, path_parts) where:
      host       = "github.com"
      host_tag   = "github"
      path_parts = ["owner", "repo"]

    Raises CloneError for: non-HTTPS, non-GitHub host, wrong segment count,
    invalid segment characters.
    """
    url = source_url.strip()
    parsed = urlparse(url)

    if parsed.scheme != "https":
        raise InvalidRepoUrlError(
            f"Repository URLs must use HTTPS. Got: {source_url!r}. "
            f"Supported hosts: {', '.join(sorted(_ALLOWED_HOSTS))}."
        )

    # Use parsed.hostname (strips userinfo + port) for the security-sensitive check.
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_HOSTS:
        if host == "gitlab.com":
            raise InvalidRepoUrlError(
                "GitLab isn't supported yet — GitHub only for now. "
                "GitLab support is on the roadmap."
            )
        raise InvalidRepoUrlError(
            f"Only public GitHub repositories are supported. Got: {source_url!r}."
        )

    raw_path = parsed.path.rstrip("/")
    if raw_path.endswith(".git"):
        raw_path = raw_path[:-4]

    parts = [p for p in raw_path.split("/") if p]
    min_parts, max_parts = _ALLOWED_HOSTS[host]

    if len(parts) < min_parts or (max_parts is not None and len(parts) > max_parts):
        raise InvalidRepoUrlError(
            f"Invalid GitHub URL: {source_url!r}. "
            f"Expected https://github.com/<owner>/<repo> (public repos only)."
        )

    for seg in parts:
        if not _SEGMENT_RE.match(seg):
            raise InvalidRepoUrlError(
                f"Invalid path segment {seg!r} in: {source_url!r}."
            )

    host_tag = host.split(".")[0]  # "github" or "gitlab"
    return host, host_tag, parts


def repo_id_from_url(source_url: str) -> str:
    """Stable, filesystem-safe repo identifier derived from the hosting URL.

    Format: <host_tag>-<path_segment_1>-...-<path_segment_n> (lowercased, [a-z0-9-]).
    Note: flattening is lossy — gitlab.com/a/b-c and gitlab.com/a-b/c both map to
    gitlab-a-b-c. Collision risk exists for nested GitLab paths; tolerated for now.
    """
    _host, host_tag, parts = parse_repo_url(source_url)
    raw = f"{host_tag}-" + "-".join(parts)
    return re.sub(r"[^a-z0-9-]", "-", raw.lower()).strip("-")


def is_hosted_url(source_url: str) -> bool:
    """Return True if source_url is an HTTPS URL on an allowlisted public git host.

    Uses urlparse.hostname (same as parse_repo_url) so the two checks agree on
    userinfo-bearing / port-bearing URLs (e.g. https://user@gitlab.com/... would
    pass parse_repo_url's host check but must not slip through as a hosted URL).
    """
    try:
        parsed = urlparse(source_url.strip())
        return parsed.scheme == "https" and (parsed.hostname or "").lower() in _ALLOWED_HOSTS
    except Exception:
        return False


def ttl_expired(last_check: datetime | None, ttl_seconds: int = 3600) -> bool:
    """Return True when last_check is None or older than ttl_seconds."""
    if last_check is None:
        return True
    return (datetime.now(UTC) - last_check).total_seconds() > ttl_seconds


def _stale_verdict(cached_sha: str, remote_sha: str) -> str:
    """Pure comparison — returns 'current', 'stale', or 'unknown'."""
    if not cached_sha or not remote_sha:
        return "unknown"
    return "current" if cached_sha == remote_sha else "stale"


def check_upstream_status(source_url: str, cached_sha: str) -> tuple[str, str]:
    """Run git ls-remote (10s timeout) to check upstream freshness.

    Returns (verdict, remote_sha):
      verdict ∈ 'current' | 'stale' | 'unknown'
      remote_sha = upstream HEAD SHA, or '' on failure

    Never raises. Host allowlist enforced via parse_repo_url() canonical URL.
    SEC-006/ADR-011: only allowlisted hosts reach the network.
    """
    try:
        host, _tag, parts = parse_repo_url(source_url)
        canonical_url = f"https://{host}/{'/'.join(parts)}.git"
        r = subprocess.run(
            ["git", "ls-remote", canonical_url, "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        if r.returncode != 0:
            return "unknown", ""
        remote_sha = ""
        for line in r.stdout.splitlines():
            cols = line.split("\t")
            if len(cols) == 2 and cols[1].strip() == "HEAD":
                sha = cols[0].strip()
                if len(sha) == 40:
                    remote_sha = sha
                    break
        return _stale_verdict(cached_sha, remote_sha), remote_sha
    except Exception:
        return "unknown", ""


def _get_clone_meta(clone_dest: Path) -> tuple[bool, int, str]:
    """Return (is_shallow, clone_depth, commit_date_iso) for a freshly cloned repo."""
    r = subprocess.run(
        ["git", "-C", str(clone_dest), "rev-parse", "--is-shallow-repository"],
        capture_output=True, text=True,
    )
    is_shallow = r.returncode == 0 and r.stdout.strip() == "true"

    r = subprocess.run(
        ["git", "-C", str(clone_dest), "show", "-s", "--format=%cI", "HEAD"],
        capture_output=True, text=True,
    )
    commit_date = r.stdout.strip() if r.returncode == 0 else ""

    return is_shallow, 1, commit_date  # clone_depth is always 1 for --depth 1 clones


def get_clones_dir() -> Path:
    return Path(os.environ.get("GITTO_CLONES_DIR", str(DEFAULT_CLONES_DIR)))


def get_max_clone_bytes() -> int:
    return int(os.environ.get("GITTO_MAX_CLONE_BYTES", str(DEFAULT_MAX_CLONE_BYTES)))


def clone_root_for(repo_id: str) -> Path:
    return get_clones_dir() / repo_id


def _check_symlinks(clone_root: Path) -> None:
    """Reject symlinks that resolve outside the clone root (SEC-006a, ADR-009 §5)."""
    resolved_root = clone_root.resolve()
    for dirpath, dirnames, filenames in os.walk(clone_root, followlinks=False):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            if p.is_symlink():
                try:
                    target = p.resolve()
                except OSError as exc:
                    raise CloneError(
                        f"Unresolvable symlink in clone: {p.relative_to(clone_root)}"
                    ) from exc
                if not target.is_relative_to(resolved_root):
                    raise CloneError(
                        f"Symlink escape detected: {p.relative_to(clone_root)} → {target}. "
                        "Repository rejected."
                    )


def _check_total_bytes(clone_root: Path, max_bytes: int) -> None:
    """Reject clones that exceed the byte cap (SEC-006b, ADR-009 §5)."""
    total = sum(
        f.stat().st_size
        for f in clone_root.rglob("*")
        if f.is_file() and not f.is_symlink()
    )
    if total > max_bytes:
        raise CloneError(
            f"Cloned repository is too large ({total // (1024 * 1024)} MB); "
            f"maximum is {max_bytes // (1024 * 1024)} MB. "
            "Raise GITTO_MAX_CLONE_BYTES or use a smaller repository."
        )


def fetch_repo(source_url: str, repo_id: str) -> tuple[str, str]:
    """Fetch the latest depth=1 tip for an already-cloned repo.

    Returns (commit_sha, commit_date_iso).
    Enforces the SEC-006 allowlist + byte cap — same egress class as clone_repo().
    Raises CloneError on failure.
    """
    parse_repo_url(source_url)  # enforces allowlist — raises on unlisted hosts
    clone_root = clone_root_for(repo_id)

    if not clone_root.exists():
        raise CloneError(f"Clone directory {clone_root} does not exist — repo must be cloned first.")

    result = subprocess.run(
        ["git", "-C", str(clone_root), "fetch", "--depth=1", "origin"],
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode != 0:
        raise FetchError(f"git fetch failed:\n{result.stderr[:1000]}")

    reset_result = subprocess.run(
        ["git", "-C", str(clone_root), "reset", "--hard", "FETCH_HEAD"],
        capture_output=True,
        text=True,
    )
    if reset_result.returncode != 0:
        raise FetchError(f"git reset failed:\n{reset_result.stderr[:500]}")

    sha_result = subprocess.run(
        ["git", "-C", str(clone_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
    )
    commit_sha = sha_result.stdout.strip() if sha_result.returncode == 0 else ""

    date_result = subprocess.run(
        ["git", "-C", str(clone_root), "show", "-s", "--format=%cI", "HEAD"],
        capture_output=True,
        text=True,
    )
    commit_date = date_result.stdout.strip() if date_result.returncode == 0 else ""

    # Re-run SEC-006 guards on the updated working tree
    _check_symlinks(clone_root)
    _check_total_bytes(clone_root, get_max_clone_bytes())

    return commit_sha, commit_date


def fetch_upstream_head(source_url: str, repo_id: str) -> str:
    """Fetch from upstream without resetting the working tree. Returns FETCH_HEAD sha.

    Used by the upstream-diff endpoint (GIT-ADR-019) to bring the upstream tip into
    the local object database so sem diff can reference both the cached sha and the
    upstream sha. The working tree is NOT modified — HEAD stays at the indexed commit.
    SEC-006: enforces the host allowlist; byte cap is not re-run (working tree unchanged).
    Raises CloneError on failure.
    """
    parse_repo_url(source_url)  # enforces allowlist
    clone_root = clone_root_for(repo_id)

    if not clone_root.exists():
        raise CloneError(f"Clone directory {clone_root} does not exist — repo must be cloned first.")

    result = subprocess.run(
        ["git", "-C", str(clone_root), "fetch", "--depth=1", "origin"],
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode != 0:
        raise FetchError(f"git fetch failed:\n{result.stderr[:1000]}")

    sha_result = subprocess.run(
        ["git", "-C", str(clone_root), "rev-parse", "FETCH_HEAD"],
        capture_output=True,
        text=True,
    )
    if sha_result.returncode != 0:
        raise FetchError("Could not resolve FETCH_HEAD after fetch")

    return sha_result.stdout.strip()


def clone_repo(source_url: str, repo_id: str) -> tuple[Path, str, bool, int, str]:
    """Clone a public repo from an allowlisted host, run SEC-006 safeguards.

    Returns (clone_path, commit_sha, is_shallow, clone_depth, commit_date_iso).
    Raises CloneError on validation failure or git error.

    Safeguards (SEC-006 / ADR-009 §5):
      a) symlinks escaping the clone root → CloneError (before index)
      b) total bytes > GITTO_MAX_CLONE_BYTES → CloneError (before index)
      c) SEC-002 exclusions applied by scanner (scan_repository, caller's pipeline)
    No --recurse-submodules: malicious .gitmodules stays inert.
    """
    host, _tag, parts = parse_repo_url(source_url)
    repo_name = parts[-1]

    clones_dir = get_clones_dir()
    clones_dir.mkdir(parents=True, exist_ok=True)

    clone_dest = clones_dir / repo_id
    if clone_dest.exists():
        shutil.rmtree(clone_dest)

    path_joined = "/".join(parts)
    canonical_url = f"https://{host}/{path_joined}.git"

    result = subprocess.run(
        ["git", "clone", "--depth", "1", canonical_url, str(clone_dest)],
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode != 0:
        raise CloneError(f"git clone failed:\n{result.stderr[:1000]}")

    sha_result = subprocess.run(
        ["git", "-C", str(clone_dest), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
    )
    commit_sha = sha_result.stdout.strip() if sha_result.returncode == 0 else ""

    is_shallow, clone_depth, commit_date = _get_clone_meta(clone_dest)

    # SEC-006a: symlink containment — resolve root once, check all symlinks against it
    _check_symlinks(clone_dest)

    # SEC-006b: byte-bomb cap
    _check_total_bytes(clone_dest, get_max_clone_bytes())

    return clone_dest, commit_sha, is_shallow, clone_depth, commit_date
