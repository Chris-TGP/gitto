"""Verify that core/errors.py is the single source of truth for error→status mapping."""
from __future__ import annotations

import pytest

from app.core.cloner import CloneError, FetchError, InvalidRepoUrlError
from app.core.embedding import EmbeddingConfigError
from app.core.file_reader import FileReadError
from app.core.history import HistoryError
from app.core.llm import LlmConfigError
from app.core.scanner import ScanLimitExceeded
from app.core.errors import _HANDLERS


def _mapping() -> dict[type, int | None]:
    return {exc_cls: status for exc_cls, status in _HANDLERS}


def test_scan_limit_exceeded_maps_to_400() -> None:
    assert _mapping()[ScanLimitExceeded] == 400


def test_invalid_repo_url_maps_to_400() -> None:
    assert _mapping()[InvalidRepoUrlError] == 400


def test_fetch_error_maps_to_502() -> None:
    assert _mapping()[FetchError] == 502


def test_clone_error_maps_to_422() -> None:
    assert _mapping()[CloneError] == 422


def test_history_error_maps_to_422() -> None:
    assert _mapping()[HistoryError] == 422


def test_llm_config_error_maps_to_503() -> None:
    assert _mapping()[LlmConfigError] == 503


def test_embedding_config_error_maps_to_503() -> None:
    assert _mapping()[EmbeddingConfigError] == 503


def test_file_read_error_maps_to_dynamic_status() -> None:
    assert _mapping()[FileReadError] is None


def test_subclasses_listed_before_base() -> None:
    """InvalidRepoUrlError and FetchError must appear before CloneError in _HANDLERS."""
    classes = [exc_cls for exc_cls, _ in _HANDLERS]
    clone_idx = classes.index(CloneError)
    assert classes.index(InvalidRepoUrlError) < clone_idx
    assert classes.index(FetchError) < clone_idx


def test_invalid_repo_url_is_subclass_of_clone_error() -> None:
    assert issubclass(InvalidRepoUrlError, CloneError)


def test_fetch_error_is_subclass_of_clone_error() -> None:
    assert issubclass(FetchError, CloneError)
