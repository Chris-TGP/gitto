import io
import json
import logging
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.llm import (
    AnthropicClient,
    LlmConfigError,
    OllamaClient,
    OpenAIClient,
    _is_private_endpoint,
    candidate_instruction_paths,
    describe_llm_boundary,
    get_llm_client,
    load_model_instruction,
)
from app.main import app


def test_load_model_instruction_uses_configured_path(monkeypatch, tmp_path: Path) -> None:
    instruction_path = tmp_path / "instruction.md"
    instruction_path.write_text("Use only grounded evidence.\n", encoding="utf-8")
    monkeypatch.setenv("GITTO_MODEL_INSTRUCTION_PATH", str(instruction_path))

    assert load_model_instruction() == "Use only grounded evidence.\n"


def test_candidate_instruction_paths_include_repo_and_docker_locations(monkeypatch) -> None:
    monkeypatch.delenv("GITTO_MODEL_INSTRUCTION_PATH", raising=False)

    candidates = candidate_instruction_paths()

    assert Path("/app/docs/model-instructions/gitto-code-assistant.md") in candidates
    assert any(path.match("*/docs/model-instructions/gitto-code-assistant.md") for path in candidates)


# SEC-007: LLM data-boundary enforcement (ADR-004, ADR-008 §7.10)

@pytest.mark.parametrize("url,expected", [
    # Private RFC 1918 and loopback
    ("http://localhost:11434", True),
    ("http://127.0.0.1:11434", True),
    ("http://192.168.1.100:11434", True),
    ("http://10.0.0.5:11434", True),
    ("http://172.16.0.1:11434", True),
    # Tailscale CGNAT (100.64.0.0/10)
    ("http://100.66.214.110:11434", True),   # the production default
    ("http://100.100.0.1:11434", True),
    # Public endpoints → off-prem (use genuinely routable IPs; TEST-NET ranges
    # like 203.0.113.0/24 are IANA-reserved and is_private=True in Python 3.11+)
    ("http://api.openai.com:443", False),
    ("http://8.8.8.8:11434", False),
    ("http://1.1.1.1:11434", False),
    # Local hostname conventions
    ("http://ollama.local:11434", True),
    ("http://ollama.internal:11434", True),
])
def test_is_private_endpoint(url: str, expected: bool) -> None:
    assert _is_private_endpoint(url) is expected


# get_llm_client() factory

def test_get_llm_client_default_returns_ollama(monkeypatch) -> None:
    monkeypatch.delenv("GITTO_LLM_PROVIDER", raising=False)
    client = get_llm_client()
    assert isinstance(client, OllamaClient)


def test_get_llm_client_ollama_explicit(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "ollama")
    client = get_llm_client()
    assert isinstance(client, OllamaClient)


def test_get_llm_client_openai_with_key(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "openai")
    monkeypatch.setenv("GITTO_OPENAI_API_KEY", "sk-test")
    client = get_llm_client()
    assert isinstance(client, OpenAIClient)
    assert client.model == "gpt-4o-mini"


def test_get_llm_client_openai_missing_key_raises(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "openai")
    monkeypatch.delenv("GITTO_OPENAI_API_KEY", raising=False)
    with pytest.raises(LlmConfigError, match="GITTO_OPENAI_API_KEY"):
        get_llm_client()


def test_get_llm_client_unknown_provider_raises(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "anthropic")
    with pytest.raises(LlmConfigError, match="anthropic"):
        get_llm_client()


def test_openai_client_respects_model_env(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("GITTO_OPENAI_MODEL", "gpt-4o")
    client = OpenAIClient()
    assert client.model == "gpt-4o"


def test_openai_client_generate_calls_api_and_returns_response(monkeypatch) -> None:
    # fb901d1: generate() must POST to /v1/chat/completions with Authorization: Bearer <key>
    # and parse the response into LlmResponse(provider="openai", model=..., content=...).
    monkeypatch.setenv("GITTO_OPENAI_API_KEY", "sk-test-key")

    body = json.dumps(
        {"choices": [{"message": {"content": "  The answer.  "}}]}
    ).encode()

    class FakeResponse(io.RawIOBase):
        def read(self, n=-1):
            return body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    captured: list = []

    def fake_urlopen(req, timeout=None):
        captured.append(req)
        return FakeResponse()

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        client = OpenAIClient(api_key="sk-test-key", model="gpt-4o-mini")
        result = client.generate("What is X?", "Evidence: X is in auth.ts")

    assert result.content == "The answer."
    assert result.provider == "openai"
    assert result.model == "gpt-4o-mini"
    assert captured, "urlopen was never called"
    # Authorization header must carry the API key (header keys are capitalize()-normalized)
    assert captured[0].get_header("Authorization") == "Bearer sk-test-key"


# describe_llm_boundary() — single source of truth for boundary log

def test_describe_llm_boundary_ollama_default_on_prem(monkeypatch) -> None:
    monkeypatch.delenv("GITTO_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("GITTO_OLLAMA_BASE_URL", raising=False)
    level, msg = describe_llm_boundary()
    assert level == "info"
    assert "on-prem" in msg


def test_describe_llm_boundary_openai_always_off_prem(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "openai")
    level, msg = describe_llm_boundary()
    assert level == "warning"
    assert "off-prem" in msg
    assert "openai" in msg


# Startup lifespan boundary log

def test_startup_logs_on_prem_for_default_endpoint(monkeypatch, caplog) -> None:
    # SEC-007: operator must see the data boundary in container logs at startup.
    monkeypatch.delenv("GITTO_OLLAMA_BASE_URL", raising=False)
    with caplog.at_level(logging.INFO, logger="gitto"):
        with TestClient(app):
            pass
    assert "data-boundary: on-prem" in caplog.text


def test_startup_logs_warning_for_public_endpoint(monkeypatch, caplog) -> None:
    monkeypatch.setenv("GITTO_OLLAMA_BASE_URL", "http://1.1.1.1:11434")
    with caplog.at_level(logging.WARNING, logger="gitto"):
        with TestClient(app):
            pass
    assert "data-boundary: off-prem" in caplog.text
    assert "1.1.1.1" in caplog.text


def test_startup_logs_warning_for_openai_provider(monkeypatch, caplog) -> None:
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "openai")
    with caplog.at_level(logging.WARNING, logger="gitto"):
        with TestClient(app):
            pass
    assert "data-boundary: off-prem" in caplog.text


# AnthropicClient (gitto/hosted-llm-api, ADR-004 + SEC-007/008)

def test_get_llm_client_anthropic_selected(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("GITTO_ANTHROPIC_API_KEY", "sk-ant-test")
    client = get_llm_client()
    assert isinstance(client, AnthropicClient)


def test_anthropic_client_missing_key_raises(monkeypatch) -> None:
    monkeypatch.delenv("GITTO_ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(LlmConfigError, match="GITTO_ANTHROPIC_API_KEY"):
        AnthropicClient()


def test_anthropic_client_default_model(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.delenv("GITTO_ANTHROPIC_MODEL", raising=False)
    client = AnthropicClient()
    assert client.model == "claude-opus-4-8"


def test_anthropic_client_respects_model_env(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("GITTO_ANTHROPIC_MODEL", "claude-haiku-4-5")
    client = AnthropicClient()
    assert client.model == "claude-haiku-4-5"


def test_anthropic_client_generate_calls_api_and_returns_response(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_ANTHROPIC_API_KEY", "sk-ant-live-key")

    body = json.dumps(
        {"content": [{"type": "text", "text": "  The answer.  "}, {"type": "tool_use", "id": "t1"}]}
    ).encode()

    class FakeResponse(io.RawIOBase):
        def read(self, n=-1):
            return body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    captured: list = []

    def fake_urlopen(req, timeout=None):
        captured.append(req)
        return FakeResponse()

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        client = AnthropicClient(api_key="sk-ant-live-key", model="claude-opus-4-8")
        result = client.generate("What is X?", "Evidence: X is in auth.ts")

    assert result.content == "The answer."
    assert result.provider == "anthropic"
    assert result.model == "claude-opus-4-8"
    assert captured, "urlopen was never called"
    # x-api-key header — capitalized by urllib
    assert captured[0].get_header("X-api-key") == "sk-ant-live-key"
    assert "/v1/messages" in captured[0].full_url


def test_anthropic_client_generate_no_restricted_params(monkeypatch) -> None:
    # SEC-008 + Opus 4.8 constraint: must NOT send temperature/thinking.budget_tokens
    monkeypatch.setenv("GITTO_ANTHROPIC_API_KEY", "sk-ant-test")
    sent_payloads: list = []

    body = json.dumps({"content": [{"type": "text", "text": "ok"}]}).encode()

    class FakeResponse(io.RawIOBase):
        def read(self, n=-1):
            return body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    def fake_urlopen(req, timeout=None):
        sent_payloads.append(json.loads(req.data))
        return FakeResponse()

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        AnthropicClient(api_key="sk-ant-test").generate("Q", "E")

    payload = sent_payloads[0]
    assert "temperature" not in payload
    assert "top_p" not in payload
    assert "top_k" not in payload
    assert "thinking" not in payload


def test_describe_llm_boundary_anthropic_is_off_prem(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "anthropic")
    level, msg = describe_llm_boundary()
    assert level == "warning"
    assert "off-prem" in msg
    assert "anthropic" in msg


def test_startup_logs_warning_for_anthropic_provider(monkeypatch, caplog) -> None:
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "anthropic")
    with caplog.at_level(logging.WARNING, logger="gitto"):
        with TestClient(app):
            pass
    assert "data-boundary: off-prem" in caplog.text
    assert "anthropic" in caplog.text
