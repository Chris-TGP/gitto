from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.core.overview import (
    _find_readme,
    _structural_summary,
    compute_repo_summary,
)


# ---------------------------------------------------------------------------
# _find_readme
# ---------------------------------------------------------------------------

def test_find_readme_returns_content(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Hello\nThis is a test project.")
    result = _find_readme(tmp_path)
    assert result == "# Hello\nThis is a test project."


def test_find_readme_falls_back_to_rst(tmp_path: Path) -> None:
    (tmp_path / "README.rst").write_text("Test RST")
    assert _find_readme(tmp_path) == "Test RST"


def test_find_readme_lowercase(tmp_path: Path) -> None:
    (tmp_path / "readme.md").write_text("lowercase")
    assert _find_readme(tmp_path) == "lowercase"


def test_find_readme_returns_none_when_absent(tmp_path: Path) -> None:
    assert _find_readme(tmp_path) is None


def test_find_readme_skips_unreadable(tmp_path: Path) -> None:
    bad = tmp_path / "README.md"
    bad.write_bytes(b"\xff\xfe invalid utf-8 \x80")
    (tmp_path / "README.txt").write_text("fallback")
    result = _find_readme(tmp_path)
    assert result == "fallback"


# ---------------------------------------------------------------------------
# _structural_summary
# ---------------------------------------------------------------------------

def test_structural_summary_full(tmp_path: Path) -> None:
    overview = {
        "languages": [{"language": "Python"}],
        "entryPoints": [{}, {}],
        "routes": [{}],
    }
    assert _structural_summary(overview) == "Python project · 2 entry points · 1 route"


def test_structural_summary_no_routes(tmp_path: Path) -> None:
    overview = {
        "languages": [{"language": "TypeScript"}],
        "entryPoints": [{}],
        "routes": [],
    }
    assert _structural_summary(overview) == "TypeScript project · 1 entry point"


def test_structural_summary_empty_overview() -> None:
    assert _structural_summary({}) == "Multi-language project"


def test_structural_summary_singular_entry() -> None:
    overview = {"languages": [{"language": "Go"}], "entryPoints": [{}], "routes": []}
    result = _structural_summary(overview)
    assert "1 entry point" in result
    assert "entry points" not in result


# ---------------------------------------------------------------------------
# compute_repo_summary
# ---------------------------------------------------------------------------

def test_compute_repo_summary_uses_readme_via_llm(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# MyProject\nDoes cool things.")
    overview = {"languages": [{"language": "Python"}], "entryPoints": [], "routes": []}

    mock_response = MagicMock()
    mock_response.content = "MyProject does cool things very efficiently."
    mock_response.model = "ollama/mistral"
    mock_client = MagicMock()
    mock_client.generate.return_value = mock_response

    with patch("app.core.llm.get_llm_client", return_value=mock_client):
        summary, source, model_id = compute_repo_summary(overview, tmp_path)

    assert summary == "MyProject does cool things very efficiently."
    assert source == "readme"
    assert model_id == "ollama/mistral"
    mock_client.generate.assert_called_once()
    prompt_arg = mock_client.generate.call_args[0][0]
    assert "2-3 sentences" in prompt_arg


def test_compute_repo_summary_uses_timeout(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Test")
    overview = {}

    mock_response = MagicMock()
    mock_response.content = "Some summary."
    mock_response.model = "test-model"
    mock_client = MagicMock()
    mock_client.generate.return_value = mock_response

    with patch("app.core.llm.get_llm_client", return_value=mock_client) as mock_factory:
        compute_repo_summary(overview, tmp_path, timeout_seconds=5)

    mock_factory.assert_called_once_with(timeout_seconds=5)


def test_compute_repo_summary_default_timeout_is_25s(tmp_path: Path) -> None:
    # Regression for bug-summary-timeout: default was 8s (too tight for tailnet Ollama
    # at ~6.3s), raised to 25s. Suite must catch a revert to 8.
    (tmp_path / "README.md").write_text("# Test")
    overview = {}

    mock_response = MagicMock()
    mock_response.content = "A summary."
    mock_response.model = "test-model"
    mock_client = MagicMock()
    mock_client.generate.return_value = mock_response

    with patch("app.core.llm.get_llm_client", return_value=mock_client) as mock_factory:
        compute_repo_summary(overview, tmp_path)  # no explicit timeout — uses default

    mock_factory.assert_called_once_with(timeout_seconds=25)


def test_compute_repo_summary_falls_back_to_structural_on_llm_error(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Exists")
    overview = {"languages": [{"language": "Rust"}], "entryPoints": [{}], "routes": []}

    with patch("app.core.llm.get_llm_client", side_effect=Exception("LLM unavailable")):
        summary, source, model_id = compute_repo_summary(overview, tmp_path)

    assert source == "structural"
    assert model_id is None
    assert "Rust project" in summary


def test_compute_repo_summary_falls_back_on_empty_llm_response(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Exists")
    overview = {"languages": [{"language": "Go"}], "entryPoints": [], "routes": []}

    mock_response = MagicMock()
    mock_response.content = "   "  # blank
    mock_client = MagicMock()
    mock_client.generate.return_value = mock_response

    with patch("app.core.llm.get_llm_client", return_value=mock_client):
        summary, source, model_id = compute_repo_summary(overview, tmp_path)

    assert source == "structural"
    assert model_id is None


def test_compute_repo_summary_no_readme_gives_structural(tmp_path: Path) -> None:
    overview = {"languages": [{"language": "TypeScript"}], "entryPoints": [{}, {}], "routes": [{}]}
    with patch("app.core.llm.get_llm_client") as mock_factory:
        summary, source, model_id = compute_repo_summary(overview, tmp_path)
    mock_factory.assert_not_called()
    assert source == "structural"
    assert model_id is None
    assert "TypeScript project" in summary


def test_compute_repo_summary_caps_readme_at_4000_chars(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("A" * 8000)
    overview = {}

    mock_response = MagicMock()
    mock_response.content = "A short summary."
    mock_client = MagicMock()
    mock_client.generate.return_value = mock_response

    with patch("app.core.llm.get_llm_client", return_value=mock_client):
        compute_repo_summary(overview, tmp_path)

    evidence_arg = mock_client.generate.call_args[0][1]
    # README: prefix + 4000 chars; total evidence should not exceed ~4010
    assert len(evidence_arg) <= 4010


# ---------------------------------------------------------------------------
# get_llm_client timeout_seconds propagation (llm.py factory)
# ---------------------------------------------------------------------------

def test_get_llm_client_passes_timeout_to_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITTO_LLM_PROVIDER", raising=False)
    from app.core.llm import OllamaClient, get_llm_client

    client = get_llm_client(timeout_seconds=5)
    assert isinstance(client, OllamaClient)
    assert client.timeout_seconds == 5


def test_get_llm_client_passes_timeout_to_openai(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "openai")
    monkeypatch.setenv("GITTO_OPENAI_API_KEY", "sk-test")
    from app.core.llm import OpenAIClient, get_llm_client

    client = get_llm_client(timeout_seconds=7)
    assert isinstance(client, OpenAIClient)
    assert client.timeout_seconds == 7


def test_get_llm_client_default_timeout_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITTO_LLM_PROVIDER", raising=False)
    from app.core.llm import OllamaClient, get_llm_client

    client = get_llm_client()
    assert isinstance(client, OllamaClient)
    assert client.timeout_seconds == 30  # default unchanged


# ---------------------------------------------------------------------------
# GET /repos/{id}/summary endpoint
# ---------------------------------------------------------------------------

def test_summary_endpoint_returns_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from app.main import app

    cached_overview = {
        "summary": "Cached summary text.",
        "summarySource": "readme",
    }

    fake_repo = MagicMock()
    fake_repo.status = "ready"
    fake_repo.overview = cached_overview
    fake_repo.source_url = "https://github.com/owner/repo"

    with patch("app.routers._common.get_repo", return_value=fake_repo):
        client = TestClient(app)
        resp = client.get("/repos/owner-repo/summary")

    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"] == "Cached summary text."
    assert data["summarySource"] == "readme"


def test_summary_endpoint_computes_on_demand(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from app.main import app

    fake_repo = MagicMock()
    fake_repo.status = "ready"
    fake_repo.overview = {"summary": None, "summarySource": None, "languages": [], "entryPoints": [], "routes": []}
    fake_repo.source_url = "https://github.com/owner/repo"
    fake_repo.repo_id = "owner-repo"

    mock_db = MagicMock()

    with patch("app.routers._common.get_repo", return_value=fake_repo), \
         patch("app.routers._common.clone_root_for", return_value=tmp_path), \
         patch("app.core.llm.get_llm_client", side_effect=Exception("unavailable")):
        client = TestClient(app)
        resp = client.get("/repos/owner-repo/summary")

    assert resp.status_code == 200
    data = resp.json()
    assert data["summarySource"] == "structural"
    assert data["summary"]  # non-empty


def test_summary_endpoint_404_for_missing_repo() -> None:
    from fastapi.testclient import TestClient
    from app.main import app

    with patch("app.routers._common.get_repo", return_value=None):
        client = TestClient(app)
        resp = client.get("/repos/nonexistent/summary")

    assert resp.status_code == 404


def test_summary_endpoint_202_when_not_ready() -> None:
    from fastapi.testclient import TestClient
    from app.main import app

    fake_repo = MagicMock()
    fake_repo.status = "parsing"
    fake_repo.overview = None

    with patch("app.routers._common.get_repo", return_value=fake_repo):
        client = TestClient(app)
        resp = client.get("/repos/owner-repo/summary")

    assert resp.status_code == 202
