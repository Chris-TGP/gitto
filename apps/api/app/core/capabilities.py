"""
Compute the capabilities block for a repo in its current state (GIT-ADR-017).

Returns a raw dict (camelCase) ready to merge into the GET /repos/{id}/overview response.
"""
from __future__ import annotations

import os

from app.core.llm import (
    ANTHROPIC_DEFAULT_MODEL,
    DEFAULT_OLLAMA_MODEL,
    OPENAI_DEFAULT_MODEL,
)
from app.core.embedding import (
    OLLAMA_EMBEDDING_DEFAULT_MODEL,
    OPENAI_EMBEDDING_DEFAULT_MODEL,
)


# ---------------------------------------------------------------------------
# Provider info helpers
# ---------------------------------------------------------------------------

def _llm_provider_info() -> dict:
    provider = os.getenv("GITTO_LLM_PROVIDER", "ollama").lower()
    if provider == "anthropic":
        model = os.getenv("GITTO_ANTHROPIC_MODEL") or ANTHROPIC_DEFAULT_MODEL
        return {"provider": "anthropic", "model": model, "onPrem": False}
    if provider == "openai":
        model = os.getenv("GITTO_OPENAI_MODEL") or OPENAI_DEFAULT_MODEL
        return {"provider": "openai", "model": model, "onPrem": False}
    # ollama (default) — treat as on-prem regardless of base_url
    model = os.getenv("GITTO_OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL
    return {"provider": "ollama", "model": model, "onPrem": True}


def _embedding_provider_info() -> dict:
    provider = os.getenv("GITTO_EMBEDDING_PROVIDER", "noop").lower()
    if provider == "ollama":
        model = os.getenv("GITTO_OLLAMA_EMBEDDING_MODEL") or OLLAMA_EMBEDDING_DEFAULT_MODEL
        return {"provider": "ollama", "model": model, "onPrem": True}
    if provider == "openai":
        model = os.getenv("GITTO_OPENAI_EMBEDDING_MODEL") or OPENAI_EMBEDDING_DEFAULT_MODEL
        return {"provider": "openai", "model": model, "onPrem": False}
    return {"provider": "noop", "model": "none", "onPrem": True}


# ---------------------------------------------------------------------------
# Op-state helpers
# ---------------------------------------------------------------------------

def _history_op(repo_row: object) -> str:
    """
    History op state:
      is_shallow=True  → available_on_demand (shallow clone; user can pull full history)
      is_shallow=False → available (full clone or already fetched)
      is_shallow=None  → available (local repo, assumed full)
    """
    is_shallow = getattr(repo_row, "is_shallow", None)
    if is_shallow is True:
        return "available_on_demand"
    return "available"


def _graph_op(repo_row: object) -> str:
    """
    Graph op state: available if the overview already contains graph nodes,
    otherwise available_on_demand (graph is built during indexing but may be empty).
    """
    overview = getattr(repo_row, "overview", None) or {}
    graph_data = overview.get("graph") or {}
    nodes = graph_data.get("nodes") or []
    return "available" if nodes else "available_on_demand"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_capabilities(repo_row: object) -> dict:
    """Return the capabilities dict for a repo (raw camelCase, ready for the wire)."""
    return {
        "ops": {
            "ask": "available",
            "history": _history_op(repo_row),
            "graph": _graph_op(repo_row),
            "journeys": "available_on_demand",
        },
        "activeProviders": {
            "llm": _llm_provider_info(),
            "embedding": _embedding_provider_info(),
        },
    }
