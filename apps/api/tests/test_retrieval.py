import json
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.core.retrieval import _cosine_similarity, fuzzy_intersection, retrieve_chunks, retrieve_chunks_from_db, tokenize
from app.core.scanner import scan_repository
from app.core.store import get_chunks_for_retrieval


def test_retrieve_chunks_scores_path_and_content_matches(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "auth.ts").write_text("export function authenticate() { return true }\n")
    (tmp_path / "src" / "billing.ts").write_text("export function charge() { return true }\n")

    scan = scan_repository(tmp_path)
    results = retrieve_chunks("Where is auth authenticate handled?", scan.files)

    assert results[0].chunk.file_path == "src/auth.ts"
    assert "auth" in results[0].match_reason


def test_retrieve_chunks_boosts_entry_points_over_tests(tmp_path: Path) -> None:
    # main.py (entry role, importance ~0.95) and tests/test_main.py (test role, importance ~0.45)
    # both have a content match on "start" — entry point should rank first after the metadata boost.
    (tmp_path / "main.py").write_text("def start_app():\n    pass\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_main.py").write_text("def start_test():\n    pass\n")

    scan = scan_repository(tmp_path)
    results = retrieve_chunks("start", scan.files)

    assert len(results) >= 2
    assert results[0].chunk.file_path == "main.py"
    assert all("role:" in r.match_reason for r in results)


def test_retrieve_chunks_returns_empty_for_no_match(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "billing.ts").write_text("export function charge() { return true }\n")

    scan = scan_repository(tmp_path)
    results = retrieve_chunks("xyzzy_impossible_query_xyz", scan.files)

    assert results == []


def test_retrieve_chunks_all_result_paths_are_scanned_files(tmp_path: Path) -> None:
    # Citation integrity: every returned chunk.file_path must be a path that was
    # actually in the scan — not a fabricated or out-of-scope reference.
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "auth.ts").write_text("export function authenticate() { return true }\n")
    (tmp_path / "src" / "billing.ts").write_text("export function charge() { return true }\n")

    scan = scan_repository(tmp_path)
    scanned_paths = {f.path for f in scan.files}
    results = retrieve_chunks("auth billing", scan.files)

    for result in results:
        assert result.chunk.file_path in scanned_paths


def test_retrieve_chunks_chunk_content_is_non_empty(tmp_path: Path) -> None:
    # Citation integrity: a cited snippet must carry actual content, not an empty string.
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "auth.ts").write_text("export function authenticate() { return true }\n")

    scan = scan_repository(tmp_path)
    results = retrieve_chunks("auth", scan.files)

    assert results
    for result in results:
        assert result.chunk.content.strip()


def test_retrieve_chunks_respects_limit_parameter(tmp_path: Path) -> None:
    for i in range(5):
        (tmp_path / f"auth_{i}.ts").write_text(f"export function auth{i}() {{}}\n")

    scan = scan_repository(tmp_path)
    results = retrieve_chunks("auth", scan.files, limit=2)

    assert len(results) <= 2


def test_retrieve_chunks_importance_cap_lets_source_beat_entry_on_keyword_count(tmp_path: Path) -> None:
    # Fix (a) non-DB path: without the 0.6 cap, main.py (importance ≈0.95, raw=4)
    # scores 4*(0.5+0.95)=5.80 and beats src/core.py (importance ≈0.54, raw=5 → 5.20).
    # With cap (importance capped at 0.6), main.py scores 4*1.10=4.40 and source wins.
    # 5 distinct query tokens needed — tokenize() dedupes, so repeated tokens don't help.
    (tmp_path / "src").mkdir()
    (tmp_path / "main.py").write_text(
        "embed authenticate encrypt compute\n"  # 4 distinct keyword hits
    )
    (tmp_path / "src" / "core.py").write_text(
        "embed authenticate encrypt compute generate\n"  # 5 distinct keyword hits
    )

    scan = scan_repository(tmp_path)
    results = retrieve_chunks("embed authenticate encrypt compute generate", scan.files)

    assert results, "at least one result expected"
    assert results[0].chunk.file_path == "src/core.py", (
        f"source (5 hits, capped importance) should beat entry (4 hits); "
        f"got {results[0].chunk.file_path!r} — cap may not be applied"
    )


# ---------------------------------------------------------------------------
# _cosine_similarity (ADR-010 — pure math, no DB)
# ---------------------------------------------------------------------------

def test_cosine_similarity_identical_vectors_return_one() -> None:
    v = [1.0, 2.0, 3.0]
    assert abs(_cosine_similarity(v, v) - 1.0) < 1e-9


def test_cosine_similarity_orthogonal_vectors_return_zero() -> None:
    assert _cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0


def test_cosine_similarity_zero_vector_does_not_divide() -> None:
    # Guard: either norm=0 must return 0.0 without ZeroDivisionError.
    assert _cosine_similarity([0.0, 0.0], [1.0, 2.0]) == 0.0
    assert _cosine_similarity([1.0, 0.0], [0.0, 0.0]) == 0.0


# ---------------------------------------------------------------------------
# retrieve_chunks_from_db — hybrid retrieval contract (ADR-010)
# ---------------------------------------------------------------------------

def _make_db_chunk_row(content: str = "def authenticate(): return True") -> MagicMock:
    row = MagicMock()
    row.id = uuid4()
    row.language = "Python"
    row.start_line = 1
    row.end_line = 3
    row.content = content
    return row


def test_retrieve_chunks_from_db_null_embedding_falls_back_to_keyword() -> None:
    # ADR-010: NULL stored_embedding must not crash and must yield retrievalSource='keyword'.
    from app.core.embedding import NoopEmbeddingClient

    db = MagicMock()
    row = _make_db_chunk_row("def authenticate(): return True")
    fake_rows = [(row, "auth.py", None)]  # stored_embedding=None

    with (
        patch("app.core.store.get_chunks_for_retrieval", return_value=fake_rows),
        patch("app.core.embedding.get_embedding_client", return_value=NoopEmbeddingClient()),
    ):
        results, source = retrieve_chunks_from_db("authenticate", db, uuid4(), uuid4())

    assert source == "keyword"
    assert results  # keyword match still surfaces the chunk


def test_retrieve_chunks_from_db_vector_above_threshold_emits_hybrid_source() -> None:
    # ADR-010: cosine >= 0.3 must flip retrievalSource to 'hybrid' and annotate match_reason.
    db = MagicMock()
    row = _make_db_chunk_row("some code")
    unit_vec = [1.0, 0.0, 0.0]  # cosine(unit_vec, unit_vec) = 1.0, well above 0.3

    class FakeEmbeddingClient:
        model = "text-embedding-3-small"
        def embed(self, text: str) -> list[float]:
            return unit_vec

    with (
        patch("app.core.store.get_chunks_for_retrieval", return_value=[(row, "main.py", unit_vec)]),
        patch("app.core.embedding.get_embedding_client", return_value=FakeEmbeddingClient()),
    ):
        results, source = retrieve_chunks_from_db("query", db, uuid4(), uuid4())

    assert source == "hybrid"
    assert results
    assert any("vector:" in r.match_reason for r in results)


# ---------------------------------------------------------------------------
# get_chunks_for_retrieval — numpy→list conversion (regression b74f7ef)
# ---------------------------------------------------------------------------

def test_get_chunks_for_retrieval_converts_numpy_embedding_to_python_list() -> None:
    # Regression for b74f7ef: pgvector returns embeddings as numpy.ndarray.
    # .tolist() must be used (not list()) — list() leaves numpy.float32 scalars
    # which are unhashable (SQLAlchemy dedup crash) and not JSON-serialisable
    # (JSONB persistence failure). This asserts the invariant holds.
    import numpy as np

    chunk_id = uuid4()
    repo_id = uuid4()

    chunk_mock = MagicMock()
    chunk_mock.id = chunk_id

    # Simulate pgvector returning a numpy array (float32 scalars inside)
    numpy_vector = np.array([0.1, 0.2, 0.3], dtype=np.float32)
    emb_row = MagicMock()
    emb_row.chunk_id = chunk_id
    emb_row.embedding = numpy_vector

    # Two separate query chains — first: chunks+paths; second: embeddings
    # The first chain now has two JOINs (FileRow + RepoRow for tenant isolation).
    first_chain = MagicMock()
    first_chain.join.return_value.join.return_value.filter.return_value.all.return_value = [(chunk_mock, "auth.py")]
    second_chain = MagicMock()
    second_chain.filter.return_value.all.return_value = [emb_row]

    db = MagicMock()
    db.query.side_effect = [first_chain, second_chain]

    results = get_chunks_for_retrieval(db, repo_id, uuid4())

    assert len(results) == 1
    _, path, embedding = results[0]
    assert path == "auth.py"
    assert isinstance(embedding, list), "must be Python list, not numpy.ndarray"
    assert all(isinstance(v, float) for v in embedding), "elements must be Python float, not numpy.float32"
    json.dumps(embedding)  # must not raise — JSONB serialisability invariant


# ---------------------------------------------------------------------------
# tokenize() — stop-word filtering (05cb1c4)
# ---------------------------------------------------------------------------

def test_tokenize_removes_stop_words() -> None:
    # 05cb1c4: question words (how/where/what/why) and function words must be
    # stripped — they appear in every user query but carry no retrieval signal.
    result = tokenize("how does GITTO enforce the privacy gate")
    assert "how" not in result
    assert "does" not in result
    assert "the" not in result
    assert "gitto" in result
    assert "enforce" in result
    assert "privacy" in result
    assert "gate" in result


def test_tokenize_preserves_content_words() -> None:
    # Content words with no stop-word overlap must pass through unchanged.
    result = tokenize("embedding client selection factory")
    assert "embedding" in result
    assert "client" in result
    assert "selection" in result
    assert "factory" in result


# ---------------------------------------------------------------------------
# fuzzy_intersection() — 4-char prefix guard (05cb1c4)
# ---------------------------------------------------------------------------

def test_fuzzy_intersection_blocks_short_candidate_prefix() -> None:
    # 05cb1c4: a 3-char candidate ("def") must NOT match a longer query term
    # ("defined") via prefix — would inflate Python keyword scores.
    result = fuzzy_intersection({"defined"}, {"def"})
    assert "defined" not in result


def test_fuzzy_intersection_allows_long_candidate_prefix() -> None:
    # 05cb1c4: a 4+ char candidate ("auth") CAN prefix-match "authenticate".
    result = fuzzy_intersection({"authenticate"}, {"auth"})
    assert "authenticate" in result


def test_fuzzy_intersection_exact_match_still_works() -> None:
    # Exact match is unaffected by the prefix-length guard.
    result = fuzzy_intersection({"embed"}, {"embed"})
    assert "embed" in result


# ---------------------------------------------------------------------------
# retrieve_chunks_from_db() — importance cap + keyword gate (retrieval-scoring-tuning)
# ---------------------------------------------------------------------------

def test_retrieve_chunks_from_db_importance_cap_lets_source_beat_entry_on_vector() -> None:
    # Fix (a): without the 0.6 cap, entry files (importance ≈ 0.95, multiplier 1.45x)
    # beat source files (1.02x) even when the source has a better combined score.
    # With cap (multiplier ≤ 1.10x), better vector similarity wins.
    #
    # entry:  combined = 1 + 8*0.50 = 5.0  →  old: 5.0*1.45 = 7.25; new: 5.0*1.10 = 5.50
    # source: combined = 1 + 8*0.70 = 6.6  →  old: 6.6*1.02 = 6.73; new: 6.6*1.02 = 6.73
    # Cap flips the ordering: source (6.73) > entry (5.50).
    db = MagicMock()
    entry_row  = _make_db_chunk_row("def start_app(): pass")  # main.py → entry role
    source_row = _make_db_chunk_row("def start(): pass")       # helper.py → source role

    # query_vec = [1,0]; entry_vec cosine ≈ 0.5; source_vec cosine ≈ 0.7
    query_vec  = [1.0, 0.0]
    entry_vec  = [0.5, 0.866]   # cosine([1,0], [0.5, 0.866]) = 0.5
    source_vec = [0.7, 0.714]   # cosine([1,0], [0.7, 0.714]) ≈ 0.7

    class FakeEmbeddingClient:
        model = "test"
        def embed(self, text: str) -> list[float]:
            return query_vec

    with (
        patch("app.core.store.get_chunks_for_retrieval",
              return_value=[(entry_row,  "main.py",   entry_vec),
                            (source_row, "helper.py", source_vec)]),
        patch("app.core.embedding.get_embedding_client",
              return_value=FakeEmbeddingClient()),
    ):
        results, _ = retrieve_chunks_from_db("start", db, uuid4(), uuid4())

    assert results, "at least one result expected"
    assert results[0].chunk.id == str(source_row.id), (
        "source file with better vector score must rank above entry after importance cap"
    )


def test_retrieve_chunks_from_db_keyword_gate_drops_zero_keyword_weak_vector() -> None:
    # Fix (b): a chunk with no keyword signal (raw_score=0) AND vector_sim < 0.5 is
    # dropped — prevents separator/comment windows from surfacing via moderate vector match.
    # Before this fix, combined = 0 + 8*0.4 = 3.2 > 0 would append the chunk.
    db = MagicMock()
    noise_row = _make_db_chunk_row("# ---\n\n# ---")          # zero keyword hits
    code_row  = _make_db_chunk_row("def authenticate(): return True")

    query_vec = [1.0, 0.0]
    noise_vec = [0.4, 0.917]  # cosine([1,0], [0.4, 0.917]) ≈ 0.40 — below 0.5 gate
    code_vec  = [1.0, 0.0]   # cosine = 1.0

    class FakeEmbeddingClient:
        model = "test"
        def embed(self, text: str) -> list[float]:
            return query_vec

    with (
        patch("app.core.store.get_chunks_for_retrieval",
              return_value=[(noise_row, "comments.py", noise_vec),
                            (code_row,  "auth.py",     code_vec)]),
        patch("app.core.embedding.get_embedding_client",
              return_value=FakeEmbeddingClient()),
    ):
        results, _ = retrieve_chunks_from_db("authenticate", db, uuid4(), uuid4())

    ids_returned = {r.chunk.id for r in results}
    assert str(noise_row.id) not in ids_returned, "zero-keyword + weak-vector chunk must be filtered"
    assert any(str(code_row.id) == r.chunk.id for r in results), "keyword-matched chunk must survive"


# ---------------------------------------------------------------------------
# retrieve_chunks_from_db() — blank chunk skip (05cb1c4)
# ---------------------------------------------------------------------------

def test_retrieve_chunks_from_db_skips_blank_content_chunks() -> None:
    # 05cb1c4: gap-fill windows between symbols may be blank/whitespace-only.
    # Their embeddings are noisy — skip them entirely rather than returning
    # misleadingly high-scoring matches for unrelated queries.
    from app.core.embedding import NoopEmbeddingClient

    db = MagicMock()
    blank_row = _make_db_chunk_row(content="   \n   \n")
    code_row = _make_db_chunk_row(content="def authenticate(): return True")
    fake_rows = [(blank_row, "auth.py", None), (code_row, "auth.py", None)]

    with (
        patch("app.core.store.get_chunks_for_retrieval", return_value=fake_rows),
        patch("app.core.embedding.get_embedding_client", return_value=NoopEmbeddingClient()),
    ):
        results, source = retrieve_chunks_from_db("authenticate", db, uuid4(), uuid4())

    ids_returned = {r.chunk.id for r in results}
    assert str(blank_row.id) not in ids_returned, "blank chunk must be skipped"
    assert any(str(code_row.id) == r.chunk.id for r in results), "code chunk must be returned"


# SEC-005: retrieval tenant isolation (GIT-ADR-023)
# ---------------------------------------------------------------------------


def test_retrieve_chunks_from_db_forwards_owner_id_to_store() -> None:
    # owner_id must reach get_chunks_for_retrieval so the DB JOIN can enforce tenant isolation.
    from app.core.embedding import NoopEmbeddingClient

    db = MagicMock()
    repo_id = uuid4()
    owner_id = uuid4()

    with (
        patch("app.core.store.get_chunks_for_retrieval", return_value=[]) as mock_get,
        patch("app.core.embedding.get_embedding_client", return_value=NoopEmbeddingClient()),
    ):
        retrieve_chunks_from_db("anything", db, repo_id, owner_id)

    mock_get.assert_called_once_with(db, repo_id, owner_id)
