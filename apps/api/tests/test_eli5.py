"""Tests for F-file-eli5: file explanation endpoint logic."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.core.overview import _structural_file_explanation, compute_file_explanation


class TestStructuralFallback:
    def test_python_file(self):
        result = _structural_file_explanation("app/core/utils.py")
        assert "utils.py" in result
        assert "Python" in result
        assert "app/core/utils.py" in result

    def test_typescript_file(self):
        result = _structural_file_explanation("src/lib/client.ts")
        assert "TypeScript" in result

    def test_tsx_file(self):
        result = _structural_file_explanation("components/Button.tsx")
        assert "TypeScript/React" in result or "React" in result

    def test_markdown_file(self):
        result = _structural_file_explanation("docs/README.md")
        assert "Markdown" in result

    def test_yaml_file(self):
        result = _structural_file_explanation("config/settings.yaml")
        assert "YAML" in result or "configuration" in result

    def test_unknown_extension(self):
        result = _structural_file_explanation("some/file.xyz")
        assert "file.xyz" in result

    def test_no_extension(self):
        result = _structural_file_explanation("Makefile")
        assert "Makefile" in result


class TestComputeFileExplanation:
    def test_empty_content_returns_structural(self):
        text, source, model_id = compute_file_explanation("app/utils.py", "")
        assert source == "structural"
        assert model_id is None
        assert "utils.py" in text

    def test_whitespace_only_returns_structural(self):
        text, source, model_id = compute_file_explanation("app/utils.py", "   \n\t  ")
        assert source == "structural"
        assert model_id is None

    def test_llm_success_returns_llm_source(self):
        mock_response = MagicMock()
        mock_response.content = "This file handles database queries."
        mock_response.model = "ollama/llama3"
        mock_client = MagicMock()
        mock_client.generate.return_value = mock_response

        with patch("app.core.llm.get_llm_client", return_value=mock_client):
            text, source, model_id = compute_file_explanation("app/db.py", "def get_db(): pass")

        assert source == "llm"
        assert model_id == "ollama/llama3"
        assert text == "This file handles database queries."

    def test_llm_empty_response_falls_back_to_structural(self):
        mock_response = MagicMock()
        mock_response.content = "   "
        mock_response.model = "ollama/llama3"
        mock_client = MagicMock()
        mock_client.generate.return_value = mock_response

        with patch("app.core.llm.get_llm_client", return_value=mock_client):
            text, source, model_id = compute_file_explanation("app/db.py", "def get_db(): pass")

        assert source == "structural"
        assert model_id is None

    def test_llm_exception_falls_back_to_structural(self):
        mock_client = MagicMock()
        mock_client.generate.side_effect = RuntimeError("LLM unavailable")

        with patch("app.core.llm.get_llm_client", return_value=mock_client):
            text, source, model_id = compute_file_explanation("app/db.py", "def get_db(): pass")

        assert source == "structural"
        assert model_id is None
        assert "db.py" in text

    def test_prompt_includes_file_path(self):
        mock_response = MagicMock()
        mock_response.content = "Explanation."
        mock_response.model = "test-model"
        mock_client = MagicMock()
        mock_client.generate.return_value = mock_response

        with patch("app.core.llm.get_llm_client", return_value=mock_client):
            compute_file_explanation("src/special/file.py", "content here")

        call_args = mock_client.generate.call_args
        system_prompt = call_args[0][0]
        assert "src/special/file.py" in system_prompt

    def test_content_truncated_at_4000_chars(self):
        large_content = "x" * 8000
        mock_response = MagicMock()
        mock_response.content = "Big file."
        mock_response.model = "test"
        mock_client = MagicMock()
        mock_client.generate.return_value = mock_response

        with patch("app.core.llm.get_llm_client", return_value=mock_client):
            compute_file_explanation("big.py", large_content)

        call_args = mock_client.generate.call_args
        user_message = call_args[0][1]
        # The user message should contain the first 4000 chars but not the full 8000
        assert large_content[:4000] in user_message
        assert large_content not in user_message
