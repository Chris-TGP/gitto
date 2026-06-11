from __future__ import annotations

import ipaddress
import json
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5-coder:7b"
OPENAI_DEFAULT_BASE_URL = "https://api.openai.com"
OPENAI_DEFAULT_MODEL = "gpt-4o-mini"
ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com"
ANTHROPIC_DEFAULT_MODEL = "claude-opus-4-8"
INSTRUCTION_RELATIVE_PATH = Path("docs/model-instructions/gitto-code-assistant.md")


class LlmConfigError(Exception):
    pass


@dataclass(frozen=True)
class LlmResponse:
    content: str
    provider: str
    model: str


class LlmClient:
    def generate(self, question: str, evidence_prompt: str) -> LlmResponse:
        raise NotImplementedError


class OllamaClient(LlmClient):
    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: int = 30,
    ) -> None:
        self.base_url = (base_url or os.getenv("GITTO_OLLAMA_BASE_URL") or DEFAULT_OLLAMA_BASE_URL).rstrip("/")
        self.model = model or os.getenv("GITTO_OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL
        self.timeout_seconds = timeout_seconds

    def generate(self, question: str, evidence_prompt: str) -> LlmResponse:
        payload = {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": load_model_instruction()},
                {"role": "user", "content": f"Question:\n{question}\n\nEvidence:\n{evidence_prompt}"},
            ],
        }
        request = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
            data = json.load(response)

        return LlmResponse(
            content=data.get("message", {}).get("content", "").strip(),
            provider="ollama",
            model=self.model,
        )


class OpenAIClient(LlmClient):
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_seconds: int = 60,
    ) -> None:
        self.api_key = api_key or os.getenv("GITTO_OPENAI_API_KEY")
        if not self.api_key:
            raise LlmConfigError(
                "GITTO_OPENAI_API_KEY is required when GITTO_LLM_PROVIDER=openai"
            )
        self.model = model or os.getenv("GITTO_OPENAI_MODEL") or OPENAI_DEFAULT_MODEL
        self.base_url = (base_url or os.getenv("GITTO_OPENAI_BASE_URL") or OPENAI_DEFAULT_BASE_URL).rstrip("/")
        self.timeout_seconds = timeout_seconds

    def generate(self, question: str, evidence_prompt: str) -> LlmResponse:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": load_model_instruction()},
                {"role": "user", "content": f"Question:\n{question}\n\nEvidence:\n{evidence_prompt}"},
            ],
        }
        request = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
            data = json.load(response)
        return LlmResponse(
            content=data["choices"][0]["message"]["content"].strip(),
            provider="openai",
            model=self.model,
        )


class AnthropicClient(LlmClient):
    """Claude via Anthropic Messages API. Raw urllib — no SDK (ADR-004). SEC-008: key env-only, never logged."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_seconds: int = 60,
    ) -> None:
        self.api_key = api_key or os.getenv("GITTO_ANTHROPIC_API_KEY")
        if not self.api_key:
            raise LlmConfigError(
                "GITTO_ANTHROPIC_API_KEY is required when GITTO_LLM_PROVIDER=anthropic"
            )
        self.model = model or os.getenv("GITTO_ANTHROPIC_MODEL") or ANTHROPIC_DEFAULT_MODEL
        self.base_url = (base_url or os.getenv("GITTO_ANTHROPIC_BASE_URL") or ANTHROPIC_DEFAULT_BASE_URL).rstrip("/")
        self.timeout_seconds = timeout_seconds

    def generate(self, question: str, evidence_prompt: str) -> LlmResponse:
        payload = {
            "model": self.model,
            "max_tokens": 2048,
            "system": load_model_instruction(),
            "messages": [
                {"role": "user", "content": f"Question:\n{question}\n\nEvidence:\n{evidence_prompt}"},
            ],
        }
        request = urllib.request.Request(
            f"{self.base_url}/v1/messages",
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            },
        )
        with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
            data = json.load(response)
        text = next(
            (block["text"] for block in data.get("content", []) if block.get("type") == "text"),
            "",
        )
        return LlmResponse(
            content=text.strip(),
            provider="anthropic",
            model=self.model,
        )


def get_llm_client(timeout_seconds: int | None = None) -> LlmClient:
    """Factory: reads GITTO_LLM_PROVIDER (default: ollama). Raises LlmConfigError on misconfiguration."""
    provider = os.getenv("GITTO_LLM_PROVIDER", "ollama").lower()
    kwargs: dict = {} if timeout_seconds is None else {"timeout_seconds": timeout_seconds}
    if provider == "ollama":
        return OllamaClient(**kwargs)
    if provider == "openai":
        return OpenAIClient(**kwargs)
    if provider == "anthropic":
        return AnthropicClient(**kwargs)
    raise LlmConfigError(f"Unknown GITTO_LLM_PROVIDER: {provider!r}. Supported: ollama, openai, anthropic")


def describe_llm_boundary() -> tuple[str, str]:
    """Return (log_level, message) for the startup data-boundary log.

    Single source of truth for provider selection — keeps the boundary log and the actual
    client factory in sync so the log can't claim on-prem while the client calls OpenAI.
    """
    provider = os.getenv("GITTO_LLM_PROVIDER", "ollama").lower()
    if provider == "anthropic":
        base_url = (os.getenv("GITTO_ANTHROPIC_BASE_URL") or ANTHROPIC_DEFAULT_BASE_URL).rstrip("/")
        return (
            "warning",
            f"data-boundary: off-prem — provider=anthropic ({base_url}); "
            "repository content will leave the host. Ensure this is intentional.",
        )
    if provider == "openai":
        base_url = (os.getenv("GITTO_OPENAI_BASE_URL") or OPENAI_DEFAULT_BASE_URL).rstrip("/")
        return (
            "warning",
            f"data-boundary: off-prem — provider=openai ({base_url}); "
            "repository content will leave the host. Ensure this is intentional.",
        )
    # Ollama (default) — derive boundary from the Ollama URL
    base_url = (os.getenv("GITTO_OLLAMA_BASE_URL") or DEFAULT_OLLAMA_BASE_URL).rstrip("/")
    if _is_private_endpoint(base_url):
        return ("info", f"data-boundary: on-prem (Ollama at {base_url})")
    return (
        "warning",
        f"data-boundary: off-prem — GITTO_OLLAMA_BASE_URL ({base_url}) appears to route "
        "off-network; repository content will leave the host. Ensure this is intentional.",
    )


def load_model_instruction() -> str:
    for path in candidate_instruction_paths():
        if path.is_file():
            return path.read_text(encoding="utf-8")

    return "You are Gitto's grounded codebase onboarding assistant. Cite evidence and say when evidence is insufficient."


def candidate_instruction_paths() -> list[Path]:
    configured_path = os.getenv("GITTO_MODEL_INSTRUCTION_PATH")
    if configured_path:
        return [Path(configured_path).expanduser()]

    current_path = Path(__file__).resolve()
    candidates: list[Path] = []
    for parent in current_path.parents:
        candidates.append(parent / INSTRUCTION_RELATIVE_PATH)

    candidates.append(Path("/app") / INSTRUCTION_RELATIVE_PATH)
    return candidates


def _is_private_endpoint(url: str) -> bool:
    """Return True when url's host is a private/loopback/Tailscale address (on-prem)."""
    try:
        host = urlparse(url).hostname or ""
        if not host:
            return False
        addr = ipaddress.ip_address(host)
        # Python 3.11+ classifies CGNAT 100.64.0.0/10 (Tailscale's range) as private.
        # Explicit network check guards older Pythons where is_private omits CGNAT.
        return (
            addr.is_private
            or addr.is_loopback
            or addr in ipaddress.ip_network("100.64.0.0/10")
        )
    except ValueError:
        # Hostname, not a bare IP — private only when clearly local
        return host in ("localhost",) or host.endswith(".local") or host.endswith(".internal")
