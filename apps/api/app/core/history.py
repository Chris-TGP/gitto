"""Git history extraction — GIT-ADR-014.

Security bindings (signed off 2026-06-06, audit.md):
  - GITTO_MAX_HISTORY_DEPTH named constant (default 1000) caps every git fetch
  - Post-fetch _check_total_bytes recheck; on fail: restore shallow + raise HistoryError
  - LOCAL repos skip both deepen and size guards (full history already available)
Privacy: on-box extraction of public repo data — no off-box flow.
Contributor profile URLs (ADR-014 clearance 2026-06-07):
  - %aE read transiently in-memory only — never stored or surfaced
  - profile_url derived only for GitHub noreply patterns; email discarded immediately
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

logger = logging.getLogger("gitto")

GITTO_MAX_HISTORY_DEPTH: int = int(os.environ.get("GITTO_MAX_HISTORY_DEPTH", "1000"))


def _git_env(clone_root: Path) -> dict[str, str]:
    """Git subprocess environment — suppresses interactive prompts and ownership checks.

    GIT_CONFIG_COUNT/KEY/VALUE: bypasses the 'dubious ownership' check (git ≥2.35.2)
    that fires when the container user (root) differs from the directory owner (ch uid 1000).
    Whitelists only the specific repo being operated on, not all directories.
    """
    return {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "safe.directory",
        "GIT_CONFIG_VALUE_0": str(clone_root),
    }

_TOP_CONTRIBUTORS_LIMIT = 10

# GitHub noreply patterns (ADR-014 clearance — no other email domains allowed)
# Matches: <id>+<user>@users.noreply.github.com  OR  <user>@users.noreply.github.com
_GITHUB_NOREPLY_RE = re.compile(
    r"^(?:\d+\+)?([A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)@users\.noreply\.github\.com$"
)


def _github_profile_url(email: str) -> str | None:
    m = _GITHUB_NOREPLY_RE.match(email)
    return f"https://github.com/{m.group(1)}" if m else None


class HistoryError(Exception):
    pass


@dataclass
class CommitRecord:
    sha: str
    author_name: str
    author_email: str  # read transiently for profile URL derivation — never stored
    date_str: str  # ISO short date YYYY-MM-DD
    files: list[str] = field(default_factory=list)


@dataclass
class FileHistoryData:
    path: str
    churn: int          # commits touching this file
    last_commit_date: str   # ISO date YYYY-MM-DD
    hotspot_rank: float     # 0-1, 1 = highest churn in repo


@dataclass
class ContributorData:
    name: str           # commit author name — never email (PII)
    commit_count: int
    profile_url: str | None = None   # public GitHub profile URL (None if not derivable)


@dataclass
class ActivityBucketData:
    period: str     # ISO week "YYYY-WNN"
    count: int


@dataclass
class HistoryResult:
    total_commits: int
    files: list[FileHistoryData]
    top_contributors: list[ContributorData]
    activity_buckets: list[ActivityBucketData]


@dataclass
class FileHistoryResult:
    path: str
    total_commits: int
    last_commit_date: str | None   # ISO date YYYY-MM-DD
    last_author_name: str | None
    activity_buckets: list[ActivityBucketData]


def _trailing_24_iso_weeks() -> list[str]:
    """Return 24 ISO week labels (oldest→newest) ending with the current week."""
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    weeks = []
    for i in range(23, -1, -1):
        d = monday - timedelta(weeks=i)
        year, week, _ = d.isocalendar()
        weeks.append(f"{year}-W{week:02d}")
    return weeks


def extract_file_history(repo_root: Path, path: str) -> FileHistoryResult:
    """Run git log --follow on a single file; return commit stats + 24-week activity buckets."""
    from datetime import datetime

    result = subprocess.run(
        ["git", "log", "--follow", "--pretty=format:%aI|%aN", "--", path],
        capture_output=True, text=True, timeout=30,
        env=_git_env(repo_root), cwd=str(repo_root),
    )
    if result.returncode != 0:
        if not result.stdout.strip():
            return FileHistoryResult(path=path, total_commits=0, last_commit_date=None,
                                     last_author_name=None, activity_buckets=[
                                         ActivityBucketData(period=w, count=0)
                                         for w in _trailing_24_iso_weeks()
                                     ])
        raise HistoryError(f"git log failed: {result.stderr[:500]}")

    records: list[tuple[date, str]] = []
    for line in result.stdout.splitlines():
        if not line:
            continue
        date_str, _, author = line.partition("|")
        try:
            records.append((datetime.fromisoformat(date_str).date(), author.strip()))
        except ValueError:
            continue

    total_commits = len(records)
    last_commit_date = records[0][0].isoformat() if records else None
    last_author_name = records[0][1] if records else None

    weeks = _trailing_24_iso_weeks()
    bucket: dict[str, int] = {w: 0 for w in weeks}
    week_set = set(weeks)
    for commit_date, _ in records:
        yr, wk, _ = commit_date.isocalendar()
        period = f"{yr}-W{wk:02d}"
        if period in week_set:
            bucket[period] += 1

    return FileHistoryResult(
        path=path,
        total_commits=total_commits,
        last_commit_date=last_commit_date,
        last_author_name=last_author_name,
        activity_buckets=[ActivityBucketData(period=w, count=bucket[w]) for w in weeks],
    )


def _is_shallow_clone(clone_root: Path) -> bool:
    return (clone_root / ".git" / "shallow").exists()


def _restore_shallow(clone_root: Path) -> None:
    """Re-shallow a deepened clone back to depth=1 (abort cleanup)."""
    try:
        subprocess.run(
            ["git", "-C", str(clone_root), "fetch", "--depth=1", "origin"],
            capture_output=True, text=True, timeout=60, env=_git_env(clone_root),
        )
        subprocess.run(
            ["git", "-C", str(clone_root), "gc", "--prune=now", "--quiet"],
            capture_output=True, text=True, timeout=60, env=_git_env(clone_root),
        )
    except Exception as exc:
        logger.warning("restore_shallow failed: %s", exc)


def deepen_clone(clone_root: Path, check_bytes_fn) -> None:
    """Deepen a shallow clone up to GITTO_MAX_HISTORY_DEPTH commits.

    Caller must skip this function for local repos (no guards apply there).
    """
    if not _is_shallow_clone(clone_root):
        return  # already has full (or unshallowed) history

    depth = GITTO_MAX_HISTORY_DEPTH
    result = subprocess.run(
        ["git", "-C", str(clone_root), "fetch", f"--depth={depth}", "origin"],
        capture_output=True, text=True, timeout=300, env=_git_env(clone_root),
    )
    if result.returncode != 0:
        raise HistoryError(f"git fetch failed: {result.stderr[:500]}")

    # Post-fetch byte recheck — on fail restore shallow state before raising
    try:
        check_bytes_fn(clone_root)
    except Exception as exc:
        _restore_shallow(clone_root)
        raise HistoryError(f"Repository exceeded size limit after history fetch: {exc}") from exc


def _parse_git_log(clone_root: Path, max_count: int) -> list[CommitRecord]:
    """Run git log and parse into CommitRecord list."""
    result = subprocess.run(
        [
            "git", "-C", str(clone_root), "log",
            f"--max-count={max_count}",
            "--format=>>%H%x1f%aN%x1f%aE%x1f%as",  # %x1f = ASCII unit separator — safe against '<<' in author names
            "--name-only",
            "--diff-filter=ACRM",        # added / copied / renamed / modified (exclude deletes)
        ],
        capture_output=True, text=True, timeout=120, env=_git_env(clone_root),
    )
    if result.returncode != 0:
        # An empty repo produces no stdout — distinguish from real failures.
        if not result.stdout.strip():
            return []
        raise HistoryError(f"git log failed: {result.stderr[:500]}")

    records: list[CommitRecord] = []
    current: CommitRecord | None = None

    for line in result.stdout.splitlines():
        if line.startswith(">>"):
            parts = line[2:].split("\x1f")
            if len(parts) >= 4:
                current = CommitRecord(
                    sha=parts[0], author_name=parts[1],
                    author_email=parts[2], date_str=parts[3],
                )
                records.append(current)
        elif current is not None and line.strip():
            current.files.append(line.strip())

    return records


def extract_git_history(clone_root: Path) -> HistoryResult:
    """Extract churn/recency, contributors, and activity series from git log."""
    records = _parse_git_log(clone_root, GITTO_MAX_HISTORY_DEPTH)
    if not records:
        return HistoryResult(total_commits=0, files=[], top_contributors=[], activity_buckets=[])

    file_churn: dict[str, int] = {}
    file_last_date: dict[str, str] = {}
    author_counts: dict[str, int] = {}
    author_profile: dict[str, str | None] = {}  # transient: name → profile URL (email discarded)
    week_counts: dict[str, int] = {}

    for rec in records:
        if rec.author_name:
            author_counts[rec.author_name] = author_counts.get(rec.author_name, 0) + 1
            if rec.author_name not in author_profile:
                author_profile[rec.author_name] = _github_profile_url(rec.author_email)

        if rec.date_str:
            try:
                d = date.fromisoformat(rec.date_str)
                iso = d.isocalendar()
                week_key = f"{iso.year}-W{iso.week:02d}"
                week_counts[week_key] = week_counts.get(week_key, 0) + 1
            except ValueError:
                pass

        for path in rec.files:
            file_churn[path] = file_churn.get(path, 0) + 1
            if path not in file_last_date or rec.date_str > file_last_date[path]:
                file_last_date[path] = rec.date_str

    max_churn = max(file_churn.values()) if file_churn else 1
    files = [
        FileHistoryData(
            path=path,
            churn=churn,
            last_commit_date=file_last_date.get(path, ""),
            hotspot_rank=round(churn / max_churn, 4),
        )
        for path, churn in sorted(file_churn.items(), key=lambda kv: -kv[1])
    ]

    top_contributors = [
        ContributorData(name=name, commit_count=count, profile_url=author_profile.get(name))
        for name, count in sorted(author_counts.items(), key=lambda kv: -kv[1])[:_TOP_CONTRIBUTORS_LIMIT]
    ]

    activity_buckets = [
        ActivityBucketData(period=period, count=count)
        for period, count in sorted(week_counts.items())
    ]

    return HistoryResult(
        total_commits=len(records),
        files=files,
        top_contributors=top_contributors,
        activity_buckets=activity_buckets,
    )
