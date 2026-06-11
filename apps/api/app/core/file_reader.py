from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.scanner import detect_language, get_skip_reason


MAX_FILE_BYTES = 240_000


class FileReadError(ValueError):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class RepoFile:
    path: str
    language: str | None
    size_bytes: int
    line_count: int
    content: str


def read_repo_file(repo_root: Path, file_path: str) -> RepoFile:
    root = repo_root.resolve()
    target_path = (root / file_path).resolve()

    try:
        relative_path = target_path.relative_to(root).as_posix()
    except ValueError as error:
        raise FileReadError(400, "File path must stay inside the repository") from error

    if not target_path.exists():
        raise FileReadError(404, f"File path does not exist: {relative_path}")
    if not target_path.is_file():
        raise FileReadError(400, f"File path is not a file: {relative_path}")

    skip_reason = get_skip_reason(target_path, root)
    if skip_reason:
        raise FileReadError(400, f"File is excluded from inspection: {skip_reason}")

    size_bytes = target_path.stat().st_size
    if size_bytes > MAX_FILE_BYTES:
        raise FileReadError(413, f"File is too large to display: {size_bytes} bytes")

    try:
        content = target_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise FileReadError(415, "File is not valid UTF-8 text") from error

    return RepoFile(
        path=relative_path,
        language=detect_language(target_path),
        size_bytes=size_bytes,
        line_count=count_lines(content),
        content=content,
    )


def count_lines(content: str) -> int:
    if not content:
        return 0
    return content.count("\n") + (0 if content.endswith("\n") else 1)
