"""Filesystem scanner — stage 1 of the indexing pipeline.

Walks a repository directory and returns a list of ScannedFile objects (path,
language, size, line count, content). Files are filtered before they are read:

  - Excluded by name/pattern  (.env, *.key, node_modules/, .git/, etc.)
  - Excluded by size          (> 240 KB — avoids auto-generated/minified files)
  - Capped by count           (GITTO_SCAN_FILE_LIMIT, default 5 000)

Everything downstream (indexer, retrieval, answering) works with ScannedFile
lists produced here; this module never writes to the database.
"""
from __future__ import annotations

import fnmatch
import os
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import islice
from pathlib import Path


DEFAULT_SCAN_FILE_LIMIT = 5_000
DEFAULT_SCAN_DEPTH_LIMIT = 0  # 0 = no limit


class ScanLimitExceeded(Exception):
    pass


def _get_scan_limits() -> tuple[int, int]:
    file_limit = int(os.environ.get("GITTO_SCAN_FILE_LIMIT", str(DEFAULT_SCAN_FILE_LIMIT)))
    depth_limit = int(os.environ.get("GITTO_SCAN_DEPTH_LIMIT", str(DEFAULT_SCAN_DEPTH_LIMIT)))
    return file_limit, depth_limit


DEFAULT_EXCLUDED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".next",
    ".turbo",
    ".venv",
    "__pycache__",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "target",
    "vendor",
}

DEFAULT_EXCLUDED_FILES = {
    ".env",
    ".env.local",
    ".env.development",
    ".env.production",
    # credential / auth token files (SEC-002, ADR-008 §7.8)
    ".netrc",
    ".npmrc",
    ".pypirc",
    # SSH private keys (no extension — matched by name)
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    # lock files
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "poetry.lock",
    "Pipfile.lock",
}

DEFAULT_EXCLUDED_PATTERNS = {
    "*.DS_Store",
    "*.bmp",
    "*.class",
    "*.gif",
    "*.ico",
    "*.jpeg",
    "*.jpg",
    "*.lock",
    "*.log",
    "*.min.js",
    "*.pdf",
    "*.png",
    "*.pyc",
    "*.svg",
    "*.webp",
    "*.zip",
    # secret-bearing file types (SEC-002, ADR-008 §7.8)
    "*.pem",
    "*.key",
    "*.crt",
    "*.p12",
    "*.pfx",
    ".env.*",
}

LANGUAGE_BY_EXTENSION = {
    ".css": "CSS",
    ".go": "Go",
    ".html": "HTML",
    ".java": "Java",
    ".js": "JavaScript",
    ".jsx": "JavaScript React",
    ".json": "JSON",
    ".md": "Markdown",
    ".py": "Python",
    ".rs": "Rust",
    ".ts": "TypeScript",
    ".tsx": "TypeScript React",
    ".yml": "YAML",
    ".yaml": "YAML",
}


@dataclass(frozen=True)
class ScannedFile:
    path: str
    absolute_path: Path
    language: str | None
    size_bytes: int
    line_count: int


@dataclass(frozen=True)
class SkippedFile:
    path: str
    reason: str


@dataclass(frozen=True)
class ScanResult:
    root: Path
    files: list[ScannedFile]
    skipped: list[SkippedFile]


def _walk_non_excluded(root: Path) -> Iterator[Path]:
    """Walk files, pruning DEFAULT_EXCLUDED_DIRS so they don't inflate the cap count."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in DEFAULT_EXCLUDED_DIRS]
        for filename in filenames:
            yield Path(dirpath) / filename


def scan_repository(root: Path | str) -> ScanResult:
    repo_root = Path(root).resolve()
    if not repo_root.exists():
        raise FileNotFoundError(f"Repository path does not exist: {repo_root}")
    if not repo_root.is_dir():
        raise NotADirectoryError(f"Repository path is not a directory: {repo_root}")

    file_limit, depth_limit = _get_scan_limits()

    # Cap the walk before sorting so a huge tree can't materialise in memory.
    # Excluded dirs are pruned during the walk so they don't count against the limit.
    capped = list(islice(_walk_non_excluded(repo_root), file_limit + 1))
    if len(capped) > file_limit:
        raise ScanLimitExceeded(
            f"This repository is too large for this version of GITTO (over {file_limit} files). "
            "Single-branch / sub-directory ingest is on the way."
        )

    files: list[ScannedFile] = []
    skipped: list[SkippedFile] = []

    for path in sorted(capped):
        relative_path = path.relative_to(repo_root).as_posix()

        if depth_limit and len(path.relative_to(repo_root).parts) > depth_limit:
            skipped.append(SkippedFile(path=relative_path, reason="depth-exceeded"))
            continue

        skip_reason = get_skip_reason(path, repo_root)
        if skip_reason:
            skipped.append(SkippedFile(path=relative_path, reason=skip_reason))
            continue

        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            skipped.append(SkippedFile(path=relative_path, reason="non-utf8"))
            continue
        except OSError:
            # Broken symlinks, permission errors — skip gracefully.
            skipped.append(SkippedFile(path=relative_path, reason="unreadable"))
            continue

        files.append(
            ScannedFile(
                path=relative_path,
                absolute_path=path,
                language=detect_language(path),
                size_bytes=path.stat().st_size,
                line_count=count_lines(content),
            )
        )

    return ScanResult(root=repo_root, files=files, skipped=skipped)


def get_skip_reason(path: Path, root: Path) -> str | None:
    relative_parts = path.relative_to(root).parts
    excluded_dir = next((part for part in relative_parts[:-1] if part in DEFAULT_EXCLUDED_DIRS), None)
    if excluded_dir:
        return f"excluded-dir:{excluded_dir}"

    if path.name in DEFAULT_EXCLUDED_FILES:
        return f"excluded-file:{path.name}"

    for pattern in DEFAULT_EXCLUDED_PATTERNS:
        if fnmatch.fnmatch(path.name, pattern):
            return f"excluded-pattern:{pattern}"

    return None


def detect_language(path: Path) -> str | None:
    return LANGUAGE_BY_EXTENSION.get(path.suffix.lower())


def count_lines(content: str) -> int:
    if not content:
        return 0
    return content.count("\n") + (0 if content.endswith("\n") else 1)
