from __future__ import annotations

import json
import os
import urllib.request


OPENAI_EMBEDDING_DEFAULT_MODEL = "text-embedding-3-small"
_OPENAI_EMBEDDING_BASE_URL = "https://api.openai.com"

OLLAMA_EMBEDDING_DEFAULT_MODEL = "embeddinggemma"
_OLLAMA_EMBEDDING_BASE_URL = "http://localhost:11434"

# Named constant shared by migration 0002 — must stay in sync with the Alembic file.
EMBEDDING_DIM = 768


class EmbeddingConfigError(Exception):
    pass


class EmbeddingClient:
    def embed(self, text: str) -> list[float] | None:
        raise NotImplementedError


class NoopEmbeddingClient(EmbeddingClient):
    """Development placeholder — returns None; no vectors stored until a real provider is wired."""

    def embed(self, text: str) -> list[float] | None:
        return None


class OpenAIEmbeddingClient(EmbeddingClient):
    """text-embedding-3-small via OpenAI. Reuses GITTO_OPENAI_API_KEY (ADR-010, §7.10)."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_seconds: int = 30,
    ) -> None:
        self.api_key = api_key or os.getenv("GITTO_OPENAI_API_KEY")
        if not self.api_key:
            raise EmbeddingConfigError(
                "GITTO_OPENAI_API_KEY is required when GITTO_EMBEDDING_PROVIDER=openai"
            )
        self.model = (
            model
            or os.getenv("GITTO_OPENAI_EMBEDDING_MODEL")
            or OPENAI_EMBEDDING_DEFAULT_MODEL
        )
        self.base_url = (
            base_url or os.getenv("GITTO_OPENAI_BASE_URL") or _OPENAI_EMBEDDING_BASE_URL
        ).rstrip("/")
        self.timeout_seconds = timeout_seconds

    def embed(self, text: str) -> list[float] | None:
        payload = {"model": self.model, "input": text, "dimensions": EMBEDDING_DIM}
        req = urllib.request.Request(
            f"{self.base_url}/v1/embeddings",
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
            data = json.load(resp)
        return data["data"][0]["embedding"]


class OllamaEmbeddingClient(EmbeddingClient):
    """On-prem Ollama embedding via /api/embed (ADR-012). Embeds ALL repos — nothing leaves the box."""

    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        timeout_seconds: int = 30,
    ) -> None:
        self.model = (
            model
            or os.getenv("GITTO_OLLAMA_EMBEDDING_MODEL")
            or OLLAMA_EMBEDDING_DEFAULT_MODEL
        )
        self.base_url = (
            base_url or os.getenv("GITTO_OLLAMA_BASE_URL") or _OLLAMA_EMBEDDING_BASE_URL
        ).rstrip("/")
        self.timeout_seconds = timeout_seconds

    def embed(self, text: str) -> list[float] | None:
        payload = {"model": self.model, "input": text}
        req = urllib.request.Request(
            f"{self.base_url}/api/embed",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
            data = json.load(resp)
        return data["embeddings"][0]


def get_embedding_client() -> EmbeddingClient:
    provider = os.getenv("GITTO_EMBEDDING_PROVIDER", "noop").lower()
    if provider == "noop":
        return NoopEmbeddingClient()
    if provider == "ollama":
        return OllamaEmbeddingClient()
    if provider == "openai":
        return OpenAIEmbeddingClient()
    raise EmbeddingConfigError(
        f"Unknown GITTO_EMBEDDING_PROVIDER: {provider!r}. Supported: noop, ollama, openai"
    )


def describe_embedding_boundary() -> tuple[str, str]:
    provider = os.getenv("GITTO_EMBEDDING_PROVIDER", "noop").lower()
    if provider == "ollama":
        base_url = (
            os.getenv("GITTO_OLLAMA_BASE_URL") or _OLLAMA_EMBEDDING_BASE_URL
        ).rstrip("/")
        return (
            "info",
            f"data-boundary: embedding on-prem — provider=ollama ({base_url});"
            " all repos embedded, nothing off-box (ADR-012)",
        )
    if provider == "openai":
        base_url = (
            os.getenv("GITTO_OPENAI_BASE_URL") or _OPENAI_EMBEDDING_BASE_URL
        ).rstrip("/")
        return (
            "warning",
            f"data-boundary: embedding off-prem — provider=openai ({base_url});"
            " chunk content will leave the host for vectorisation. Ensure this is intentional.",
        )
    return ("info", "data-boundary: embedding noop (no off-box vectorisation)")
