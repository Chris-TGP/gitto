"""Retrieval — finds the code chunks most relevant to a question.

GITTO uses hybrid retrieval: keyword scoring (TF-IDF-style) blended with vector
cosine similarity when embeddings are available. The blend means good results even
when only keyword search is active (the default for on-prem / no-key setups).

Two paths:
  retrieve_chunks()         — local/in-memory path (no DB); used by local-repo Q&A
  retrieve_chunks_from_db() — DB path; used by remote/indexed repos

Both return RetrievedTextChunk objects with a score, a retrieval_source label
("keyword", "vector", or "hybrid"), and the raw snippet — ready to pass to
answering.py as evidence.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.core.model import FileSummary, detect_file_role, importance_for_file
from app.core.scanner import ScannedFile

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


MAX_SNIPPET_LINES = 40
TOKEN_RE = re.compile(r"[a-zA-Z0-9_./-]+")

# English function words that inflate fuzzy matching against prose docs.
# Question words (where/what/how/why) are most important — they appear in
# every user query but carry no retrieval signal.
_STOP_WORDS = frozenset({
    # Articles / prepositions
    "a", "an", "the", "in", "on", "at", "to", "of", "for", "by", "as",
    # Conjunctions
    "and", "or", "but", "if", "so",
    # Copula / aux verbs
    "is", "are", "was", "were", "be", "been", "has", "had", "have",
    "do", "does", "did",
    # Pronouns
    "it", "its", "we", "me", "my",
    # Question words (highest priority — inflate question→prose-doc matches)
    "how", "who", "why", "what", "when", "where", "which",
    # Other common function words
    "not", "no", "via", "per", "vs",
    "this", "that", "from", "into", "with", "out", "up", "any", "all",
})


@dataclass(frozen=True)
class TextChunk:
    id: str
    file_path: str
    language: str | None
    start_line: int
    end_line: int
    content: str


@dataclass(frozen=True)
class RetrievedTextChunk:
    chunk: TextChunk
    score: float
    match_reason: str


def retrieve_chunks(question: str, files: list[ScannedFile], limit: int = 6) -> list[RetrievedTextChunk]:
    question_terms = tokenize(question)
    if not question_terms:
        return []

    results: list[RetrievedTextChunk] = []
    for file in files:
        chunk = build_file_chunk(file)
        raw_score, reasons = score_chunk(question_terms, chunk)
        if raw_score > 0:
            role, importance = _file_role_and_importance(file)
            # Cap importance at 0.6 so entry-file multiplier (was 1.45) can't dominate
            # source files (1.04) by 40% regardless of keyword signal.
            boosted_score = raw_score * (0.5 + min(importance, 0.6))
            reasons.append(f"role:{role}")
            results.append(RetrievedTextChunk(chunk=chunk, score=boosted_score, match_reason=", ".join(reasons)))

    return sorted(results, key=lambda result: (-result.score, result.chunk.file_path))[:limit]


def _file_role_and_importance(file: ScannedFile) -> tuple[str, float]:
    role = detect_file_role(file.path)
    summary = FileSummary(path=file.path, language=file.language, role=role, line_count=file.line_count)
    return role, importance_for_file(summary)


def build_file_chunk(file: ScannedFile) -> TextChunk:
    content = file.absolute_path.read_text(encoding="utf-8")
    lines = content.splitlines()
    snippet_lines = lines[:MAX_SNIPPET_LINES]
    snippet = "\n".join(snippet_lines)
    end_line = min(len(lines), MAX_SNIPPET_LINES) or 1
    chunk_hash = hashlib.sha1(f"{file.path}:{snippet}".encode()).hexdigest()[:12]

    return TextChunk(
        id=f"chunk:{chunk_hash}",
        file_path=file.path,
        language=file.language,
        start_line=1,
        end_line=end_line,
        content=snippet,
    )


def score_chunk(question_terms: set[str], chunk: TextChunk) -> tuple[float, list[str]]:
    path_terms = tokenize(chunk.file_path)
    content_terms = tokenize(chunk.content)
    filename = chunk.file_path.rsplit("/", maxsplit=1)[-1]
    filename_terms = tokenize(filename)

    path_hits = fuzzy_intersection(question_terms, path_terms)
    filename_hits = fuzzy_intersection(question_terms, filename_terms)
    content_hits = fuzzy_intersection(question_terms, content_terms)

    score = len(content_hits) + len(path_hits) * 3 + len(filename_hits) * 4
    reasons = []
    if filename_hits:
        reasons.append(f"filename:{','.join(sorted(filename_hits))}")
    if path_hits:
        reasons.append(f"path:{','.join(sorted(path_hits))}")
    if content_hits:
        reasons.append(f"content:{','.join(sorted(content_hits)[:6])}")

    return float(score), reasons


def tokenize(value: str) -> set[str]:
    return {
        t for t in (token.lower() for token in TOKEN_RE.findall(value))
        if len(t) > 1 and t not in _STOP_WORDS
    }


def fuzzy_intersection(query_terms: set[str], candidate_terms: set[str]) -> set[str]:
    hits = set()
    for query_term in query_terms:
        for candidate_term in candidate_terms:
            if query_term == candidate_term:
                hits.add(query_term)
                break
            if candidate_term.startswith(query_term):
                hits.add(query_term)
                break
            # Require candidate >= 4 chars when it's used as a prefix; blocks short
            # keywords (def/for/not) from matching longer query terms like "defined".
            if len(candidate_term) >= 4 and query_term.startswith(candidate_term):
                hits.add(query_term)
                break
    return hits


_VECTOR_SCALE = 8.0  # vector sim contribution, calibrated to the keyword score range


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(x * x for x in b) ** 0.5
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def retrieve_chunks_from_db(
    question: str, db: "Session", repo_row_id: uuid.UUID, owner_id: uuid.UUID, limit: int = 6
) -> tuple[list[RetrievedTextChunk], str]:
    """Hybrid retrieval over stored chunks: keyword + vector cosine (ADR-010).

    Returns (chunks, retrieval_source) where source is 'hybrid' when vector scores
    contributed to at least one result, otherwise 'keyword'.
    NULL-embedding chunks fall back to keyword+metadata — no regression for un-embedded repos.
    Tenant isolation is enforced at the store layer via owner_id (SEC-005 / GIT-ADR-023).
    """
    from app.core.embedding import NoopEmbeddingClient, get_embedding_client
    from app.core.store import get_chunks_for_retrieval

    question_terms = tokenize(question)
    rows = get_chunks_for_retrieval(db, repo_row_id, owner_id)

    # Attempt to embed the question; fall back to keyword on any failure
    q_embedding: list[float] | None = None
    try:
        emb_client = get_embedding_client()
        if not isinstance(emb_client, NoopEmbeddingClient):
            q_embedding = emb_client.embed(question)
    except Exception:
        pass

    if not question_terms and q_embedding is None:
        return [], "keyword"

    results: list[RetrievedTextChunk] = []
    used_vector = False

    for chunk_row, file_path, stored_embedding in rows:
        # Skip blank/whitespace-only gap-fill chunks — their embeddings are noisy
        # and produce misleadingly high cosine similarity for unrelated queries.
        if not chunk_row.content.strip():
            continue

        chunk = TextChunk(
            id=str(chunk_row.id),
            file_path=file_path,
            language=chunk_row.language,
            start_line=chunk_row.start_line,
            end_line=chunk_row.end_line,
            content=chunk_row.content,
        )
        raw_score, reasons = score_chunk(question_terms, chunk)

        vector_sim = 0.0
        if q_embedding is not None and stored_embedding is not None:
            vector_sim = _cosine_similarity(q_embedding, stored_embedding)
            if vector_sim >= 0.3:
                reasons.append(f"vector:{vector_sim:.2f}")
                used_vector = True

        combined = raw_score + _VECTOR_SCALE * vector_sim
        # Drop chunks with no keyword signal and weak vector — pure noise, not relevant.
        if raw_score == 0 and vector_sim < 0.5:
            continue
        if combined > 0:
            role = detect_file_role(file_path)
            summary = FileSummary(
                path=file_path,
                language=chunk_row.language,
                role=role,
                line_count=chunk_row.end_line,
            )
            importance = importance_for_file(summary)
            reasons.append(f"role:{role}")
            results.append(
                RetrievedTextChunk(
                    chunk=chunk,
                    score=combined * (0.5 + min(importance, 0.6)),
                    match_reason=", ".join(reasons),
                )
            )

    retrieval_source = "hybrid" if used_vector else "keyword"
    return sorted(results, key=lambda r: (-r.score, r.chunk.file_path))[:limit], retrieval_source
