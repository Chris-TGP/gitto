from __future__ import annotations

from subprocess import TimeoutExpired
from unittest.mock import MagicMock, patch

import pytest

from app.core.auth import LOCAL_USER_ID
from app.core.cloner import CloneError
from app.core.embedding import OllamaEmbeddingClient
from app.core.indexer import (
    CHUNK_OVERLAP_LINES,
    CHUNK_WINDOW_LINES,
    _IN_PROGRESS,
    _build_file_chunks,
    _build_line_window_chunks,
    _extract_js_symbol_chunks,
    _extract_python_symbol_chunks,
    _run_embedding_phase,
    index_remote_repo,
)


@pytest.mark.parametrize("in_progress_status", sorted(_IN_PROGRESS))
def test_index_remote_repo_returns_immediately_when_already_in_progress(in_progress_status: str) -> None:
    # Concurrent duplicate POST /repos for the same URL must not race through _run_index —
    # the second request hitting a row that's already in-progress returns it as-is, avoiding
    # the CASCADE-delete race that causes FK violations in the embedding phase.
    db = MagicMock()
    fake_row = MagicMock()
    fake_row.status = in_progress_status
    fake_row.overview = None

    with (
        patch("app.core.indexer.upsert_repo", return_value=fake_row),
        patch("app.core.cloner.clone_repo") as mock_clone,
    ):
        result = index_remote_repo(db, "https://github.com/owner/repo", "owner-repo", LOCAL_USER_ID)

    mock_clone.assert_not_called()
    assert result is fake_row


def test_index_remote_repo_non_clone_error_does_not_strand_at_cloning() -> None:
    # a44d266: when clone_repo raises a non-CloneError (TimeoutExpired, OSError, etc.)
    # the row must transition to "failed" — never left stranded at "cloning" — and the
    # caller receives a CloneError wrapping the original exception.
    db = MagicMock()
    fake_row = MagicMock()
    fake_row.status = "open"
    fake_row.overview = None

    with (
        patch("app.core.indexer.upsert_repo", return_value=fake_row),
        patch("app.core.cloner.clone_repo", side_effect=TimeoutExpired(["git"], 120)),
        pytest.raises(CloneError, match="TimeoutExpired"),
    ):
        index_remote_repo(db, "https://github.com/owner/repo", "owner-repo", LOCAL_USER_ID)

    assert fake_row.status == "failed"
    assert "TimeoutExpired" in fake_row.last_error
    db.commit.assert_called()


def test_run_embedding_phase_reuses_cached_vector_for_known_content_hash() -> None:
    # F-incremental (ADR-010): a chunk whose content_hash is in the snapshot must be
    # restored from the cache — embed() must NOT be called again across re-index.
    db = MagicMock()
    repo_row = MagicMock()
    repo_row.source_url = "https://github.com/owner/repo"

    chunk = MagicMock()
    chunk.content_hash = "sha1_abc123"
    db.query.return_value.filter.return_value.all.return_value = [chunk]

    cached = {"sha1_abc123": ([0.1, 0.2, 0.3], "text-embedding-3-small")}
    embed_mock = MagicMock()

    class FakeEmbeddingClient:
        model = "text-embedding-3-small"
        embed = embed_mock

    with patch("app.core.embedding.get_embedding_client", return_value=FakeEmbeddingClient()), \
         patch("app.core.indexer.upsert_chunk_embedding") as mock_upsert:
        _run_embedding_phase(db, repo_row, cached)

    embed_mock.assert_not_called()
    mock_upsert.assert_called_once_with(db, chunk.id, [0.1, 0.2, 0.3], "text-embedding-3-small")


def test_run_embedding_phase_embeds_new_chunks_not_in_cache() -> None:
    # F-incremental (ADR-010): a chunk whose content_hash is NOT in the snapshot must be
    # sent to the embedding client and the new vector stored.
    db = MagicMock()
    repo_row = MagicMock()
    repo_row.source_url = "https://github.com/owner/repo"

    chunk = MagicMock()
    chunk.content_hash = "sha1_new"
    chunk.content = "def hello(): return 'world'"
    db.query.return_value.filter.return_value.all.return_value = [chunk]

    new_vector = [0.9, 0.8, 0.7]
    embed_mock = MagicMock(return_value=new_vector)

    class FakeEmbeddingClient:
        model = "text-embedding-3-small"
        embed = embed_mock

    with patch("app.core.embedding.get_embedding_client", return_value=FakeEmbeddingClient()), \
         patch("app.core.indexer.upsert_chunk_embedding") as mock_upsert:
        _run_embedding_phase(db, repo_row, {})

    embed_mock.assert_called_once_with(chunk.content)
    mock_upsert.assert_called_once_with(db, chunk.id, new_vector, "text-embedding-3-small")


def test_run_embedding_phase_skips_non_github_repos() -> None:
    # ADR-010 §7.10 / SEC-009: the OpenAI (off-box) path must never embed local/private
    # repos — the public-github-only gate must exit before any embed() call.
    # FakeEmbeddingClient is not OllamaEmbeddingClient, so it exercises the hosted path.
    db = MagicMock()
    repo_row = MagicMock()
    repo_row.source_url = "/home/user/local-repo"  # non-GitHub URL
    embed_mock = MagicMock()

    class FakeEmbeddingClient:
        model = "text-embedding-3-small"
        embed = embed_mock

    with patch("app.core.embedding.get_embedding_client", return_value=FakeEmbeddingClient()):
        _run_embedding_phase(db, repo_row, {})

    embed_mock.assert_not_called()


def test_run_embedding_phase_ollama_embeds_non_github_repos() -> None:
    # ADR-012 / SEC-009 gate-lift: the on-prem Ollama path embeds ALL repos (local,
    # private, any URL) — nothing leaves the box, so the public-github-only gate dissolves.
    # embed() MUST be called even for a non-github source_url.
    db = MagicMock()
    repo_row = MagicMock()
    repo_row.source_url = "/tmp/repos/GITTO"  # local non-github path

    chunk = MagicMock()
    chunk.content_hash = "sha1_local"
    chunk.content = "def local(): pass"
    db.query.return_value.filter.return_value.all.return_value = [chunk]

    new_vector = [0.1] * 768  # 768-dim Ollama vector
    embed_mock = MagicMock(return_value=new_vector)

    fake_ollama = OllamaEmbeddingClient.__new__(OllamaEmbeddingClient)
    fake_ollama.model = "embeddinggemma"
    fake_ollama.embed = embed_mock

    with patch("app.core.embedding.get_embedding_client", return_value=fake_ollama), \
         patch("app.core.indexer.upsert_chunk_embedding") as mock_upsert:
        _run_embedding_phase(db, repo_row, {})

    embed_mock.assert_called_once_with(chunk.content)
    mock_upsert.assert_called_once_with(db, chunk.id, new_vector, "embeddinggemma")


# ── GIT-ADR-013 chunking tests ──────────────────────────────────────────────


def test_build_line_window_chunks_single_window() -> None:
    # File shorter than CHUNK_WINDOW_LINES → exactly one chunk covering all lines.
    lines = [f"line{i}" for i in range(10)]
    chunks = _build_line_window_chunks(lines, "Python")
    assert len(chunks) == 1
    assert chunks[0]["start_line"] == 1
    assert chunks[0]["end_line"] == 10
    assert chunks[0]["chunk_type"] == "window"
    assert chunks[0]["symbol_name"] is None


def test_build_line_window_chunks_overlap() -> None:
    # File longer than CHUNK_WINDOW_LINES → overlapping windows; second chunk
    # starts at (CHUNK_WINDOW_LINES - CHUNK_OVERLAP_LINES + 1).
    n = CHUNK_WINDOW_LINES + 10
    lines = [str(i) for i in range(n)]
    chunks = _build_line_window_chunks(lines, "Python")
    assert len(chunks) == 2
    assert chunks[0]["start_line"] == 1
    assert chunks[0]["end_line"] == CHUNK_WINDOW_LINES
    expected_second_start = CHUNK_WINDOW_LINES - CHUNK_OVERLAP_LINES + 1
    assert chunks[1]["start_line"] == expected_second_start
    assert chunks[1]["end_line"] == n


def test_build_line_window_chunks_offset() -> None:
    # start_offset shifts 1-indexed line numbers by the offset.
    lines = ["x", "y", "z"]
    chunks = _build_line_window_chunks(lines, "Python", start_offset=9)
    assert chunks[0]["start_line"] == 10
    assert chunks[0]["end_line"] == 12


def test_extract_python_symbol_chunks_function() -> None:
    # A top-level function produces a symbol chunk with the function's line range.
    content = "x = 1\n\ndef foo():\n    return x\n"
    lines = content.splitlines()
    chunks = _extract_python_symbol_chunks(lines, content, "Python")
    assert chunks is not None
    sym = next((c for c in chunks if c["symbol_name"] == "foo"), None)
    assert sym is not None
    assert sym["chunk_type"] == "symbol"
    assert sym["start_line"] == 3


def test_extract_python_symbol_chunks_gap_filled() -> None:
    # Module-level constants before the first function must appear in a gap-fill window.
    content = "EMBEDDING_DIM = 768\n\ndef get_client():\n    return None\n"
    lines = content.splitlines()
    chunks = _extract_python_symbol_chunks(lines, content, "Python")
    assert chunks is not None
    gap_chunks = [c for c in chunks if c["symbol_name"] is None]
    assert any("EMBEDDING_DIM" in c["content"] for c in gap_chunks)


def test_extract_python_symbol_chunks_class_and_methods() -> None:
    # A class produces its own chunk; methods >= MIN_SYMBOL_CHUNK_LINES get sub-chunks.
    content = (
        "class Foo:\n"
        "    def bar(self):\n"
        "        pass\n"
        "\n"
        "    def baz(self):\n"
        "        x = 1\n"
        "        return x\n"   # 3 lines → meets MIN_SYMBOL_CHUNK_LINES threshold
    )
    lines = content.splitlines()
    chunks = _extract_python_symbol_chunks(lines, content, "Python")
    assert chunks is not None
    names = {c["symbol_name"] for c in chunks}
    assert "Foo" in names
    assert "Foo.baz" in names


def test_extract_python_symbol_chunks_syntax_error_returns_none() -> None:
    # Unparseable Python → None; caller falls back to line windows.
    content = "def foo(:\n    pass\n"
    lines = content.splitlines()
    assert _extract_python_symbol_chunks(lines, content, "Python") is None


def test_extract_python_symbol_chunks_no_symbols_returns_none() -> None:
    # Pure module-level code (no functions/classes) → None; line windows handle it.
    content = "X = 1\nY = 2\nZ = X + Y\n"
    lines = content.splitlines()
    assert _extract_python_symbol_chunks(lines, content, "Python") is None


def test_extract_js_symbol_chunks_function_declaration() -> None:
    # Top-level `function` declaration → split into sections.
    content = "import x from 'y';\n\nfunction hello() {\n  return 1;\n}\n"
    lines = content.splitlines()
    chunks = _extract_js_symbol_chunks(lines, "JavaScript")
    assert chunks is not None
    sym = next((c for c in chunks if c["symbol_name"] == "hello"), None)
    assert sym is not None


def test_extract_js_symbol_chunks_no_declarations_returns_none() -> None:
    # File with no detectable top-level declarations → None → line-window fallback.
    content = "const x = 1;\nconst y = 2;\n"
    lines = content.splitlines()
    assert _extract_js_symbol_chunks(lines, "JavaScript") is None


def test_build_file_chunks_python_uses_symbols() -> None:
    # Python file with a function → produces at least one symbol chunk.
    content = "def my_func():\n    return 42\n"
    chunks = _build_file_chunks(content, "Python")
    assert any(c["chunk_type"] == "symbol" for c in chunks)
    assert any(c["symbol_name"] == "my_func" for c in chunks)


def test_build_file_chunks_fallback_for_unknown_language() -> None:
    # Non-code file → falls back to window chunks.
    content = "\n".join(f"line {i}" for i in range(20))
    chunks = _build_file_chunks(content, "Markdown")
    assert all(c["chunk_type"] == "window" for c in chunks)


def test_build_file_chunks_python_syntax_error_falls_back() -> None:
    # Unparseable Python → falls back to line windows (no symbol chunks).
    content = "def foo(:\n    pass\n"
    chunks = _build_file_chunks(content, "Python")
    assert all(c["chunk_type"] == "window" for c in chunks)


def test_build_file_chunks_content_hash_deterministic() -> None:
    # Same content → same content_hash regardless of how many times called.
    content = "def foo():\n    return 1\n"
    chunks_a = _build_file_chunks(content, "Python")
    chunks_b = _build_file_chunks(content, "Python")
    hashes_a = {c["content_hash"] for c in chunks_a}
    hashes_b = {c["content_hash"] for c in chunks_b}
    assert hashes_a == hashes_b


def test_build_line_window_chunks_skips_blank_windows() -> None:
    # 05cb1c4: all-blank windows (gap-fill artefacts) must be excluded from
    # the output — blank embeddings are noisy and inflate unrelated query scores.
    blank_lines = ["", "   ", "\t", ""]
    chunks = _build_line_window_chunks(blank_lines, "Python")
    assert chunks == [], "blank-only window must produce no chunks"
