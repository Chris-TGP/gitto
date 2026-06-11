from __future__ import annotations

import io
import json
import logging
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.embedding import (
    EMBEDDING_DIM,
    EmbeddingConfigError,
    NoopEmbeddingClient,
    OllamaEmbeddingClient,
    OpenAIEmbeddingClient,
    describe_embedding_boundary,
    get_embedding_client,
)
from app.main import app


# get_embedding_client() factory

def test_get_embedding_client_default_returns_noop(monkeypatch) -> None:
    monkeypatch.delenv("GITTO_EMBEDDING_PROVIDER", raising=False)
    client = get_embedding_client()
    assert isinstance(client, NoopEmbeddingClient)


def test_get_embedding_client_noop_explicit(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_EMBEDDING_PROVIDER", "noop")
    client = get_embedding_client()
    assert isinstance(client, NoopEmbeddingClient)


def test_get_embedding_client_ollama(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_EMBEDDING_PROVIDER", "ollama")
    client = get_embedding_client()
    assert isinstance(client, OllamaEmbeddingClient)
    assert client.model == "embeddinggemma"


def test_get_embedding_client_ollama_respects_model_env(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("GITTO_OLLAMA_EMBEDDING_MODEL", "nomic-embed-text")
    client = get_embedding_client()
    assert isinstance(client, OllamaEmbeddingClient)
    assert client.model == "nomic-embed-text"


def test_get_embedding_client_openai_returns_client(monkeypatch) -> None:
    # ADR-012 amendment 2026-06-08: dimensions=768 via the v3 param — openai is now enabled.
    monkeypatch.setenv("GITTO_EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("GITTO_OPENAI_API_KEY", "sk-test")
    client = get_embedding_client()
    assert isinstance(client, OpenAIEmbeddingClient)


def test_get_embedding_client_unknown_provider_raises(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_EMBEDDING_PROVIDER", "cohere")
    with pytest.raises(EmbeddingConfigError, match="cohere"):
        get_embedding_client()


# NoopEmbeddingClient

def test_noop_embedding_client_returns_none() -> None:
    assert NoopEmbeddingClient().embed("anything") is None


# OllamaEmbeddingClient

def test_ollama_embedding_client_default_model() -> None:
    client = OllamaEmbeddingClient()
    assert client.model == "embeddinggemma"


def test_ollama_embedding_client_respects_base_url_env(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_OLLAMA_BASE_URL", "http://100.66.214.110:11434")
    client = OllamaEmbeddingClient()
    assert client.base_url == "http://100.66.214.110:11434"


def test_ollama_embedding_client_embed_calls_api_and_returns_vector() -> None:
    fake_vector = [0.1] * 768
    body = json.dumps({"embeddings": [fake_vector]}).encode()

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
        client = OllamaEmbeddingClient(model="embeddinggemma", base_url="http://localhost:11434")
        result = client.embed("What is authentication?")

    assert result == fake_vector
    assert captured, "urlopen was never called"
    assert "/api/embed" in captured[0].full_url
    # No Authorization header — on-prem, no key needed
    assert captured[0].get_header("Authorization") is None


def test_ollama_embedding_client_sends_correct_payload() -> None:
    body = json.dumps({"embeddings": [[0.5] * 768]}).encode()

    class FakeResponse(io.RawIOBase):
        def read(self, n=-1):
            return body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    sent_payloads: list = []

    def fake_urlopen(req, timeout=None):
        sent_payloads.append(json.loads(req.data))
        return FakeResponse()

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        OllamaEmbeddingClient(model="embeddinggemma").embed("some text")

    assert sent_payloads[0]["model"] == "embeddinggemma"
    assert sent_payloads[0]["input"] == "some text"


def test_embedding_dim_constant_is_768() -> None:
    # Regression guard: EMBEDDING_DIM must match migration 0002 (vector(768), ADR-012).
    assert EMBEDDING_DIM == 768


# OpenAIEmbeddingClient

def test_openai_embedding_client_respects_model_env(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("GITTO_OPENAI_EMBEDDING_MODEL", "text-embedding-ada-002")
    client = OpenAIEmbeddingClient()
    assert client.model == "text-embedding-ada-002"


def test_openai_embedding_client_embed_calls_api_and_returns_vector(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_OPENAI_API_KEY", "sk-embed-key")
    fake_vector = [0.1, 0.2, 0.3]
    body = json.dumps({"data": [{"embedding": fake_vector}]}).encode()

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
        client = OpenAIEmbeddingClient(api_key="sk-embed-key", model="text-embedding-3-small")
        result = client.embed("What is authentication?")

    assert result == fake_vector
    assert captured, "urlopen was never called"
    assert captured[0].get_header("Authorization") == "Bearer sk-embed-key"
    assert "/v1/embeddings" in captured[0].full_url
    payload = json.loads(captured[0].data)
    assert payload["dimensions"] == EMBEDDING_DIM  # ADR-012 amendment: 768-dim via v3 param


# describe_embedding_boundary() — matches SEC-007 pattern for embeddings

def test_describe_embedding_boundary_noop_is_info(monkeypatch) -> None:
    monkeypatch.delenv("GITTO_EMBEDDING_PROVIDER", raising=False)
    level, msg = describe_embedding_boundary()
    assert level == "info"
    assert "noop" in msg


def test_describe_embedding_boundary_ollama_is_info(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_EMBEDDING_PROVIDER", "ollama")
    level, msg = describe_embedding_boundary()
    assert level == "info"
    assert "on-prem" in msg
    assert "ollama" in msg
    assert "nothing off-box" in msg


def test_describe_embedding_boundary_openai_is_warning(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_EMBEDDING_PROVIDER", "openai")
    level, msg = describe_embedding_boundary()
    assert level == "warning"
    assert "off-prem" in msg
    assert "openai" in msg


# Startup log covers embedding boundary (ADR-010/ADR-012, mirrors SEC-007 startup-log tests)

def test_startup_logs_embedding_noop_for_default(monkeypatch, caplog) -> None:
    monkeypatch.delenv("GITTO_EMBEDDING_PROVIDER", raising=False)
    with caplog.at_level(logging.INFO, logger="gitto"):
        with TestClient(app):
            pass
    assert "embedding noop" in caplog.text


def test_startup_logs_embedding_on_prem_for_ollama(monkeypatch, caplog) -> None:
    monkeypatch.setenv("GITTO_EMBEDDING_PROVIDER", "ollama")
    with caplog.at_level(logging.INFO, logger="gitto"):
        with TestClient(app):
            pass
    assert "on-prem" in caplog.text
    assert "ollama" in caplog.text


def test_startup_logs_embedding_warning_for_openai(monkeypatch, caplog) -> None:
    monkeypatch.setenv("GITTO_EMBEDDING_PROVIDER", "openai")
    with caplog.at_level(logging.WARNING, logger="gitto"):
        with TestClient(app):
            pass
    assert "embedding off-prem" in caplog.text
    assert "openai" in caplog.text
