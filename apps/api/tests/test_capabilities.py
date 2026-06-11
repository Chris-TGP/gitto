from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.core.capabilities import compute_capabilities, _history_op, _graph_op


# ---------------------------------------------------------------------------
# _history_op — shallow flag → op state
# ---------------------------------------------------------------------------

def test_history_op_shallow_is_available_on_demand():
    row = MagicMock()
    row.is_shallow = True
    assert _history_op(row) == "available_on_demand"


def test_history_op_not_shallow_is_available():
    row = MagicMock()
    row.is_shallow = False
    assert _history_op(row) == "available"


def test_history_op_none_is_available():
    row = MagicMock()
    row.is_shallow = None
    assert _history_op(row) == "available"


# ---------------------------------------------------------------------------
# _graph_op — graph nodes present → available
# ---------------------------------------------------------------------------

def test_graph_op_with_nodes_is_available():
    row = MagicMock()
    row.overview = {"graph": {"nodes": [{"id": "n1"}]}}
    assert _graph_op(row) == "available"


def test_graph_op_empty_nodes_is_available_on_demand():
    row = MagicMock()
    row.overview = {"graph": {"nodes": []}}
    assert _graph_op(row) == "available_on_demand"


def test_graph_op_no_graph_key_is_available_on_demand():
    row = MagicMock()
    row.overview = {}
    assert _graph_op(row) == "available_on_demand"


def test_graph_op_none_overview_is_available_on_demand():
    row = MagicMock()
    row.overview = None
    assert _graph_op(row) == "available_on_demand"


# ---------------------------------------------------------------------------
# compute_capabilities — structure + fixed fields
# ---------------------------------------------------------------------------

def _make_row(*, is_shallow: bool | None = None, nodes: list | None = None) -> object:
    row = MagicMock()
    row.is_shallow = is_shallow
    row.overview = {"graph": {"nodes": nodes or []}}
    return row


def test_compute_capabilities_returns_ops_and_providers():
    caps = compute_capabilities(_make_row())
    assert "ops" in caps
    assert "activeProviders" in caps


def test_compute_capabilities_ask_always_available():
    assert compute_capabilities(_make_row()).get("ops", {}).get("ask") == "available"


def test_compute_capabilities_journeys_available_on_demand():
    assert compute_capabilities(_make_row()).get("ops", {}).get("journeys") == "available_on_demand"


def test_compute_capabilities_shallow_history():
    caps = compute_capabilities(_make_row(is_shallow=True))
    assert caps["ops"]["history"] == "available_on_demand"


def test_compute_capabilities_non_shallow_history():
    caps = compute_capabilities(_make_row(is_shallow=False))
    assert caps["ops"]["history"] == "available"


def test_compute_capabilities_graph_with_nodes():
    caps = compute_capabilities(_make_row(nodes=[{"id": "n1"}]))
    assert caps["ops"]["graph"] == "available"


def test_compute_capabilities_graph_without_nodes():
    caps = compute_capabilities(_make_row(nodes=[]))
    assert caps["ops"]["graph"] == "available_on_demand"


def test_compute_capabilities_active_providers_has_llm_and_embedding():
    providers = compute_capabilities(_make_row()).get("activeProviders", {})
    assert "llm" in providers
    assert "embedding" in providers


def test_compute_capabilities_llm_provider_info_has_required_keys():
    llm = compute_capabilities(_make_row())["activeProviders"]["llm"]
    assert "provider" in llm
    assert "model" in llm
    assert "onPrem" in llm


def test_compute_capabilities_embedding_provider_info_has_required_keys():
    emb = compute_capabilities(_make_row())["activeProviders"]["embedding"]
    assert "provider" in emb
    assert "model" in emb
    assert "onPrem" in emb


def test_compute_capabilities_ollama_llm_is_on_prem(monkeypatch):
    monkeypatch.delenv("GITTO_LLM_PROVIDER", raising=False)
    caps = compute_capabilities(_make_row())
    assert caps["activeProviders"]["llm"]["onPrem"] is True
    assert caps["activeProviders"]["llm"]["provider"] == "ollama"


def test_compute_capabilities_anthropic_llm_is_off_prem(monkeypatch):
    monkeypatch.setenv("GITTO_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("GITTO_ANTHROPIC_API_KEY", "sk-test")
    caps = compute_capabilities(_make_row())
    assert caps["activeProviders"]["llm"]["onPrem"] is False
    assert caps["activeProviders"]["llm"]["provider"] == "anthropic"


def test_compute_capabilities_noop_embedding_is_on_prem(monkeypatch):
    monkeypatch.delenv("GITTO_EMBEDDING_PROVIDER", raising=False)
    caps = compute_capabilities(_make_row())
    assert caps["activeProviders"]["embedding"]["onPrem"] is True
    assert caps["activeProviders"]["embedding"]["provider"] == "noop"


def test_compute_capabilities_ollama_embedding_is_on_prem(monkeypatch):
    monkeypatch.setenv("GITTO_EMBEDDING_PROVIDER", "ollama")
    caps = compute_capabilities(_make_row())
    assert caps["activeProviders"]["embedding"]["onPrem"] is True
    assert caps["activeProviders"]["embedding"]["provider"] == "ollama"
