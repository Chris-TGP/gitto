"""SEM semantic diff — GIT-ADR-019.

Wraps the sem-cli v0.5.5 binary to produce entity-level diffs between two git SHAs.
Binary path is resolved from GITTO_SEM_BIN env var (default /usr/local/bin/sem).
The default is an absolute path to avoid collision with GNU Parallel's `sem` binary
which ships in many Linux distros and may appear earlier on PATH.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

_SEM_BIN = os.environ.get("GITTO_SEM_BIN", "/usr/local/bin/sem")
_TIMEOUT_S = 60


class SemUnavailableError(Exception):
    """sem-cli binary is absent, returned non-zero, or timed out."""


@dataclass
class EntityChange:
    entity_name: str
    entity_type: str
    file_path: str
    change_type: str  # "added" | "deleted" | "modified"


def run_sem_diff(clone_root: Path, from_sha: str, to_sha: str) -> list[EntityChange]:
    """Run `sem diff --from <from_sha> --to <to_sha> --format json` inside clone_root.

    Returns a list of EntityChange (content fields stripped — they are too large to
    surface via the API). Raises SemUnavailableError on any failure so callers can
    gracefully degrade.
    """
    try:
        result = subprocess.run(
            [
                _SEM_BIN, "diff",
                "--from", from_sha,
                "--to", to_sha,
                "--format", "json",
                "-C", str(clone_root),
            ],
            capture_output=True,
            text=True,
            timeout=_TIMEOUT_S,
        )
    except FileNotFoundError as exc:
        raise SemUnavailableError(f"sem binary not found at {_SEM_BIN}") from exc
    except PermissionError as exc:
        raise SemUnavailableError(f"sem binary not executable: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise SemUnavailableError(f"sem diff timed out after {_TIMEOUT_S}s") from exc

    if result.returncode != 0:
        raise SemUnavailableError(
            f"sem diff exited {result.returncode}: {result.stderr[:500]}"
        )

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SemUnavailableError(f"sem diff returned invalid JSON: {exc}") from exc

    changes: list[EntityChange] = []
    for item in data.get("changes", []):
        changes.append(
            EntityChange(
                entity_name=item.get("entityName", ""),
                entity_type=item.get("entityType", ""),
                file_path=item.get("filePath", ""),
                change_type=item.get("changeType", ""),
            )
        )
    return changes
