"""Indexing pipeline — the core of what GITTO does.

When you paste a repo URL (or point GITTO at a local path), this module runs the
full analysis and stores the results in Postgres so every other endpoint can read
them without re-scanning.

Pipeline stages (in order):
  1. scanning   — walk the filesystem, filter excluded files  (scanner.py)
  2. parsing    — build the repo model: graph, routes, modules (model.py)
  3. embedding  — chunk files into searchable pieces, vectorise (best-effort)
  4. summarising — call the LLM to write a plain-English README summary (best-effort)
  5. ready      — flip status; the repo is now queryable

Stages 3 and 4 are best-effort: a failure there never flips the repo to "failed" —
the repo is still fully usable for Ask and graph navigation, just without vector
search or an AI summary.

Public entry points:
  index_repo()        — local path
  index_remote_repo() — URL (clones first via cloner.py)
"""
from __future__ import annotations

import ast
import hashlib
import logging
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.cloner import is_hosted_url
from app.core.model import detect_file_role
from app.core.models import ChunkRow, RepoRow
from app.core.overview import build_repo_overview, repo_model_to_overview
from app.core.scanner import ScannedFile, scan_repository
from app.core.store import replace_repo_files_and_chunks, upsert_chunk_embedding, upsert_repo

logger = logging.getLogger("gitto")

# Phase 1 — whole-file overlapping line windows (GIT-ADR-013)
CHUNK_WINDOW_LINES = 60
CHUNK_OVERLAP_LINES = 10

# Phase 2 — symbol-boundary size bounds
MAX_SYMBOL_CHUNK_LINES = 120
MIN_SYMBOL_CHUNK_LINES = 3

_PYTHON_LANGUAGES = frozenset({"Python"})
_JS_LANGUAGES = frozenset({"JavaScript", "JavaScript React", "TypeScript", "TypeScript React"})
_IN_PROGRESS = frozenset({"cloning", "scanning", "parsing", "embedding", "summarising"})

# Matches top-level function/class declarations in JS/TS (line-start anchored).
# Group 1: name from function/class keyword; Group 2: name from const/let/var assignment.
_JS_DECL_RE = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function|class)\s+(\w+)"
    r"|^(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?(?:function\b|\(|\w[\w$]*\s*=>)"
)


def index_repo(db: Session, repo_id: str, repo_name: str, repo_path: Path, owner_id: uuid.UUID) -> RepoRow:
    """Scan, parse, store, and mark the repo ready. Idempotent: if already ready, returns immediately."""
    repo_row = upsert_repo(db, repo_id=repo_id, name=repo_name, source_url=str(repo_path), owner_id=owner_id, ingest_kind="local")
    db.commit()

    if repo_row.status == "ready" and repo_row.overview is not None:
        return repo_row

    _run_index(db, repo_row, repo_id, repo_name, repo_path)
    return repo_row


def index_remote_repo(db: Session, source_url: str, repo_id: str, owner_id: uuid.UUID) -> RepoRow:
    """Clone a public repo from an allowlisted host and run the index pipeline. Idempotent: ready repos skip re-clone."""
    from app.core.cloner import CloneError, clone_repo, parse_repo_url

    _, _tag, parts = parse_repo_url(source_url)
    repo_name = parts[-1]
    repo_row = upsert_repo(db, repo_id=repo_id, name=repo_name, source_url=source_url, owner_id=owner_id, ingest_kind="remote")
    db.commit()

    if repo_row.status == "ready" and repo_row.overview is not None:
        return repo_row

    if repo_row.status in _IN_PROGRESS:
        return repo_row  # concurrent request already processing; avoid CASCADE-delete race

    repo_row.status = "cloning"
    db.commit()

    try:
        clone_path, commit_sha, is_shallow, clone_depth, commit_date = clone_repo(source_url, repo_id)
    except CloneError as exc:
        repo_row.status = "failed"
        repo_row.last_error = str(exc)
        db.commit()
        raise
    except Exception as exc:
        # TimeoutExpired, OSError on rmtree/mkdir, etc. — must not strand the row at "cloning"
        msg = f"{type(exc).__name__}: {exc}"
        repo_row.status = "failed"
        repo_row.last_error = msg
        db.commit()
        raise CloneError(msg) from exc

    if commit_sha:
        repo_row.commit_sha = commit_sha
    repo_row.is_shallow = is_shallow
    repo_row.clone_depth = clone_depth
    db.commit()

    _run_index(db, repo_row, repo_id, repo_name, clone_path, commit_date=commit_date)
    return repo_row


def _snapshot_embeddings(
    db: Session, repo_row_id: object
) -> dict[str, tuple[list[float], str]]:
    """Snapshot existing content_hash → (embedding, model) before the CASCADE delete."""
    from app.core.models import ChunkEmbeddingRow
    rows = (
        db.query(ChunkRow.content_hash, ChunkEmbeddingRow.embedding, ChunkEmbeddingRow.model)
        .join(ChunkEmbeddingRow, ChunkEmbeddingRow.chunk_id == ChunkRow.id)
        .filter(ChunkRow.repo_id == repo_row_id)
        .filter(ChunkEmbeddingRow.embedding.isnot(None))
        .all()
    )
    return {r.content_hash: (r.embedding, r.model) for r in rows}


def _run_embedding_phase(
    db: Session,
    repo_row: RepoRow,
    cached_embeddings: dict[str, tuple[list[float], str]],
) -> None:
    """Embed all chunks for eligible repos.
    Best-effort: failures leave chunks un-embedded but never fail the index.
    Privacy binding (ADR-010 §7.10): public GitHub repos only.
    """
    try:
        from app.core.embedding import NoopEmbeddingClient, OllamaEmbeddingClient, get_embedding_client

        emb_client = get_embedding_client()
        if isinstance(emb_client, NoopEmbeddingClient):
            return

        # Ollama is on-prem — embed all repos (ADR-012, nothing leaves the box).
        # OpenAI path: public repos on allowlisted hosts only (ADR-010 §7.10, SEC-009).
        if not isinstance(emb_client, OllamaEmbeddingClient):
            if not is_hosted_url(repo_row.source_url):
                return

        repo_row.status = "embedding"
        db.commit()

        chunks = db.query(ChunkRow).filter(ChunkRow.repo_id == repo_row.id).all()
        embedded, reused, skipped = 0, 0, 0

        for chunk in chunks:
            cached = cached_embeddings.get(chunk.content_hash)
            if cached is not None:
                vector, model_name = cached
                upsert_chunk_embedding(db, chunk.id, vector, model_name)
                reused += 1
            else:
                try:
                    vector = emb_client.embed(chunk.content)
                    if vector is not None:
                        upsert_chunk_embedding(db, chunk.id, vector, emb_client.model)
                        embedded += 1
                except Exception as exc:
                    logger.warning("embedding chunk %s failed: %s", chunk.id, exc)
                    skipped += 1

        db.commit()
        logger.info("embedding: %d new, %d reused, %d skipped", embedded, reused, skipped)

    except Exception as exc:
        logger.warning("embedding phase skipped: %s", exc)


def _run_summarising_phase(db: Session, repo_row: RepoRow, repo_path: Path) -> None:
    """Generate and cache a repo summary. Best-effort — failure never fails the index."""
    try:
        from app.core.overview import compute_repo_summary

        if repo_row.overview is None:
            return

        repo_row.status = "summarising"
        db.commit()

        summary, source, model_id = compute_repo_summary(repo_row.overview, repo_path)

        updated = dict(repo_row.overview)
        updated["summary"] = summary
        updated["summarySource"] = source
        updated["summaryModel"] = model_id
        repo_row.overview = updated
        db.commit()
        logger.info("summarising: source=%s len=%d model=%s", source, len(summary), model_id)

    except Exception as exc:
        logger.warning("summarising phase skipped: %s", exc)


def _run_index(
    db: Session, repo_row: RepoRow, repo_id: str, repo_name: str, repo_path: Path, *, commit_date: str = ""
) -> None:
    # ── Stage 1: scanning ──────────────────────────────────────────────────
    # Walk the filesystem; apply exclusions and size/count caps (scanner.py).
    repo_row.status = "scanning"
    db.commit()
    cached_embeddings: dict[str, tuple[list[float], str]] = {}

    try:
        scan = scan_repository(repo_path)

        # ── Stage 2: parsing ───────────────────────────────────────────────
        # Build the repo model (graph nodes/edges, modules, routes) and store
        # the overview JSON. This is what the frontend graph and panels show.
        repo_row.status = "parsing"
        db.commit()

        cached_embeddings = _snapshot_embeddings(db, repo_row.id)
        files_data = _build_files_data(scan.files)
        replace_repo_files_and_chunks(db, repo_row, files_data)

        from app.core.model import build_repo_model
        model = build_repo_model(repo_name, scan.files)
        overview = repo_model_to_overview(repo_id, model)
        if commit_date:
            overview["commitDate"] = commit_date

        repo_row.overview = overview
        db.commit()

    except Exception as exc:
        repo_row.status = "failed"
        repo_row.last_error = str(exc)
        db.commit()
        raise

    # ── Stages 3 & 4: embedding + summarising (best-effort) ───────────────
    # Failures here never flip the repo to "failed" — Ask still works via
    # keyword retrieval, and the graph/overview are already stored above.
    _run_embedding_phase(db, repo_row, cached_embeddings)   # stage 3
    _run_summarising_phase(db, repo_row, repo_path)         # stage 4

    # ── Stage 5: ready ─────────────────────────────────────────────────────
    repo_row.status = "ready"
    repo_row.indexed_at = datetime.now(UTC)
    db.commit()


def _build_line_window_chunks(
    lines: list[str], language: str | None, start_offset: int = 0
) -> list[dict]:
    """Emit overlapping line-window chunks for a slice of lines.

    start_offset: 0-indexed position of lines[0] in the original file, used to
    compute absolute 1-indexed start_line/end_line for ADR-003 citation integrity.
    """
    if not lines:
        return []

    n = len(lines)
    step = max(1, CHUNK_WINDOW_LINES - CHUNK_OVERLAP_LINES)
    chunks: list[dict] = []
    pos = 0

    while pos < n:
        end_pos = min(pos + CHUNK_WINDOW_LINES, n)
        content = "\n".join(lines[pos:end_pos])
        # Skip blank/whitespace-only gap-fill windows (e.g. blank lines between symbols)
        if not content.strip():
            if end_pos == n:
                break
            pos += step
            continue
        chunk_hash = hashlib.sha1(content.encode()).hexdigest()
        chunks.append({
            "chunk_type": "window",
            "content": content,
            "start_line": start_offset + pos + 1,   # 1-indexed
            "end_line": start_offset + end_pos,      # 1-indexed
            "content_hash": chunk_hash,
            "language": language,
            "symbol_name": None,
        })
        if end_pos == n:
            break
        pos += step

    return chunks


def _emit_symbol_chunk(
    lines: list[str],
    start_line: int,
    end_line: int,
    language: str,
    symbol_name: str,
    skip_if_tiny: bool = False,
) -> list[dict]:
    """Emit chunk(s) for a symbol's line range (both 1-indexed, inclusive).

    Oversized symbols (> MAX_SYMBOL_CHUNK_LINES) are split into line windows.
    Tiny symbols (< MIN_SYMBOL_CHUNK_LINES) are skipped when skip_if_tiny is True.
    """
    size = end_line - start_line + 1
    if skip_if_tiny and size < MIN_SYMBOL_CHUNK_LINES:
        return []

    symbol_lines = lines[start_line - 1:end_line]

    if size > MAX_SYMBOL_CHUNK_LINES:
        sub = _build_line_window_chunks(symbol_lines, language, start_offset=start_line - 1)
        for c in sub:
            c["symbol_name"] = symbol_name
        return sub

    content = "\n".join(symbol_lines)
    chunk_hash = hashlib.sha1(content.encode()).hexdigest()
    return [{
        "chunk_type": "symbol",
        "content": content,
        "start_line": start_line,
        "end_line": end_line,
        "content_hash": chunk_hash,
        "language": language,
        "symbol_name": symbol_name,
    }]


def _extract_python_symbol_chunks(
    lines: list[str], content: str, language: str
) -> list[dict] | None:
    """Extract symbol-boundary chunks for a Python file via AST.

    Emits top-level function/class chunks + class method sub-chunks, with
    line-window gap-filling for module-level code (imports, constants, etc.)
    that sits outside any symbol boundary. Returns None on SyntaxError so
    the caller can fall back to whole-file line windows.
    """
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return None

    # Collect top-level symbols with their method lists (for ClassDef nodes)
    top: list[tuple[int, int, str, list[tuple[int, int, str]]]] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            top.append((node.lineno, node.end_lineno, node.name, []))
        elif isinstance(node, ast.ClassDef):
            methods = [
                (item.lineno, item.end_lineno, f"{node.name}.{item.name}")
                for item in node.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            top.append((node.lineno, node.end_lineno, node.name, methods))

    if not top:
        return None

    chunks: list[dict] = []
    n = len(lines)
    prev_end = 0   # 0-indexed exclusive end of the last covered region

    for start_line, end_line, name, methods in sorted(top, key=lambda t: t[0]):
        # Gap before this symbol (module-level code: imports, constants, etc.)
        gap_end_0 = start_line - 1          # 0-indexed exclusive
        if gap_end_0 > prev_end:
            gap_lines = lines[prev_end:gap_end_0]
            chunks.extend(_build_line_window_chunks(gap_lines, language, start_offset=prev_end))

        # The top-level symbol itself (never skipped for being tiny)
        chunks.extend(_emit_symbol_chunk(lines, start_line, end_line, language, name))

        # Method sub-chunks (tiny stubs skipped to avoid noise)
        for m_start, m_end, m_name in methods:
            chunks.extend(
                _emit_symbol_chunk(lines, m_start, m_end, language, m_name, skip_if_tiny=True)
            )

        prev_end = end_line    # end_line is 1-indexed; lines[end_line] is the next uncovered line

    # Trailing gap after the last symbol
    if prev_end < n:
        chunks.extend(_build_line_window_chunks(lines[prev_end:], language, start_offset=prev_end))

    return chunks if chunks else None


def _extract_js_symbol_chunks(
    lines: list[str], language: str
) -> list[dict] | None:
    """Extract top-level declaration chunks for JS/TS files via regex line-scanning.

    Splits the file on detected function/class declaration boundaries. The preamble
    (imports, constants) becomes the first section. Returns None if no declarations
    are found so the caller can fall back to line windows.
    """
    decl_starts: list[tuple[int, str]] = []   # (0-indexed line, name)
    for i, line in enumerate(lines):
        m = _JS_DECL_RE.match(line)
        if m:
            name = m.group(1) or m.group(2) or "anonymous"
            decl_starts.append((i, name))

    if not decl_starts:
        return None

    # Build section boundaries: [0, decl1, decl2, ..., len(lines)]
    boundaries = [0] + [i for i, _ in decl_starts] + [len(lines)]
    names: list[str | None] = [None] + [name for _, name in decl_starts]

    chunks: list[dict] = []
    for idx in range(len(boundaries) - 1):
        start_0 = boundaries[idx]
        end_0 = boundaries[idx + 1]   # exclusive
        name = names[idx]

        if end_0 <= start_0:
            continue

        section_lines = lines[start_0:end_0]
        size = end_0 - start_0

        if size > MAX_SYMBOL_CHUNK_LINES:
            sub = _build_line_window_chunks(section_lines, language, start_offset=start_0)
            for c in sub:
                c["symbol_name"] = name
            chunks.extend(sub)
        else:
            content = "\n".join(section_lines)
            chunk_hash = hashlib.sha1(content.encode()).hexdigest()
            chunks.append({
                "chunk_type": "symbol" if name else "window",
                "content": content,
                "start_line": start_0 + 1,   # 1-indexed
                "end_line": end_0,            # 1-indexed
                "content_hash": chunk_hash,
                "language": language,
                "symbol_name": name,
            })

    return chunks if chunks else None


def _build_file_chunks(content: str, language: str | None) -> list[dict]:
    """Produce chunks for a single file's content.

    Strategy (GIT-ADR-013):
    - Python: AST symbol extraction with gap filling → line-window fallback on parse error.
    - JS/TS: regex declaration detection → line-window fallback if none found.
    - All others: whole-file overlapping line windows.
    """
    lines = content.splitlines()
    if not lines:
        return []

    if language in _PYTHON_LANGUAGES:
        chunks = _extract_python_symbol_chunks(lines, content, language)
        if chunks:
            return chunks

    elif language in _JS_LANGUAGES:
        chunks = _extract_js_symbol_chunks(lines, language)
        if chunks:
            return chunks

    return _build_line_window_chunks(lines, language)


def _build_files_data(files: list[ScannedFile]) -> list[dict]:
    result = []
    for file in files:
        try:
            content = file.absolute_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        file_hash = hashlib.sha1(content.encode()).hexdigest()
        chunks = _build_file_chunks(content, file.language)

        if not chunks:
            continue

        result.append({
            "path": file.path,
            "language": file.language,
            "size_bytes": file.size_bytes,
            "line_count": file.line_count,
            "role": detect_file_role(file.path),
            "content_hash": file_hash,
            "chunks": chunks,
        })
    return result
