"""Tests for sem_diff.py (GIT-ADR-019). Uses subprocess mocking — no real sem binary needed."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.core.sem_diff import EntityChange, SemUnavailableError, run_sem_diff


_FAKE_SEM_JSON = json.dumps({
    "changes": [
        {
            "entityName": "parse_config",
            "entityType": "function",
            "filePath": "src/config.py",
            "changeType": "modified",
            "beforeContent": "def parse_config(): ...",
            "afterContent": "def parse_config(path: str): ...",
        },
        {
            "entityName": "DatabaseClient",
            "entityType": "class",
            "filePath": "src/db.py",
            "changeType": "added",
            "beforeContent": None,
            "afterContent": "class DatabaseClient: ...",
        },
        {
            "entityName": "legacy_helper",
            "entityType": "function",
            "filePath": "src/utils.py",
            "changeType": "deleted",
            "beforeContent": "def legacy_helper(): ...",
            "afterContent": None,
        },
    ]
})


def _mock_run(stdout: str, returncode: int = 0, stderr: str = ""):
    mock = MagicMock()
    mock.returncode = returncode
    mock.stdout = stdout
    mock.stderr = stderr
    return mock


class TestRunSemDiff:
    def test_parses_entity_changes(self, tmp_path: Path) -> None:
        with patch("subprocess.run", return_value=_mock_run(_FAKE_SEM_JSON)):
            changes = run_sem_diff(tmp_path, "abc1234", "def5678")

        assert len(changes) == 3

        modified = changes[0]
        assert modified.entity_name == "parse_config"
        assert modified.entity_type == "function"
        assert modified.file_path == "src/config.py"
        assert modified.change_type == "modified"

        added = changes[1]
        assert added.entity_name == "DatabaseClient"
        assert added.change_type == "added"

        deleted = changes[2]
        assert deleted.entity_name == "legacy_helper"
        assert deleted.change_type == "deleted"

    def test_strips_content_fields(self, tmp_path: Path) -> None:
        with patch("subprocess.run", return_value=_mock_run(_FAKE_SEM_JSON)):
            changes = run_sem_diff(tmp_path, "abc1234", "def5678")

        for change in changes:
            assert not hasattr(change, "before_content")
            assert not hasattr(change, "after_content")

    def test_empty_changes_list(self, tmp_path: Path) -> None:
        with patch("subprocess.run", return_value=_mock_run(json.dumps({"changes": []}))):
            changes = run_sem_diff(tmp_path, "abc1234", "def5678")
        assert changes == []

    def test_raises_on_nonzero_exit(self, tmp_path: Path) -> None:
        with patch("subprocess.run", return_value=_mock_run("", returncode=1, stderr="fatal error")):
            with pytest.raises(SemUnavailableError, match="exited 1"):
                run_sem_diff(tmp_path, "abc1234", "def5678")

    def test_raises_on_invalid_json(self, tmp_path: Path) -> None:
        with patch("subprocess.run", return_value=_mock_run("not json")):
            with pytest.raises(SemUnavailableError, match="invalid JSON"):
                run_sem_diff(tmp_path, "abc1234", "def5678")

    def test_raises_on_binary_not_found(self, tmp_path: Path) -> None:
        with patch("subprocess.run", side_effect=FileNotFoundError("no such file")):
            with pytest.raises(SemUnavailableError, match="not found"):
                run_sem_diff(tmp_path, "abc1234", "def5678")

    def test_raises_on_timeout(self, tmp_path: Path) -> None:
        import subprocess
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="sem", timeout=60)):
            with pytest.raises(SemUnavailableError, match="timed out"):
                run_sem_diff(tmp_path, "abc1234", "def5678")

    def test_invokes_absolute_path(self, tmp_path: Path) -> None:
        """Ensure we call /usr/local/bin/sem (not bare 'sem') to avoid GNU Parallel collision."""
        with patch("subprocess.run", return_value=_mock_run(json.dumps({"changes": []}))) as mock_run:
            run_sem_diff(tmp_path, "abc1234", "def5678")

        call_args = mock_run.call_args[0][0]
        assert call_args[0] == "/usr/local/bin/sem"

    def test_passes_from_to_and_format(self, tmp_path: Path) -> None:
        with patch("subprocess.run", return_value=_mock_run(json.dumps({"changes": []}))) as mock_run:
            run_sem_diff(tmp_path, "fromsha", "tosha")

        args = mock_run.call_args[0][0]
        assert "--from" in args and "fromsha" in args
        assert "--to" in args and "tosha" in args
        assert "--format" in args and "json" in args

    def test_passes_cwd_flag(self, tmp_path: Path) -> None:
        with patch("subprocess.run", return_value=_mock_run(json.dumps({"changes": []}))) as mock_run:
            run_sem_diff(tmp_path, "fromsha", "tosha")

        args = mock_run.call_args[0][0]
        assert "-C" in args
        cwd_idx = args.index("-C")
        assert args[cwd_idx + 1] == str(tmp_path)
