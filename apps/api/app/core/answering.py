"""Q&A engine — turns a question into a grounded answer with citations.

Flow:
  1. retrieve_chunks() finds the top-N most relevant code snippets
  2. If no evidence is found, the question is refused (no hallucination)
  3. Evidence snippets are wrapped in <snippet> tags and sent to the LLM
  4. The LLM answer and the source citations are stored in Postgres together

The "grounded" guarantee: GITTO never calls the LLM unless it has retrieved
real evidence from the repo. Citations are built from the same chunks the LLM
sees, so they always point to real lines of real files.
"""
from __future__ import annotations

from datetime import datetime, UTC
from pathlib import Path
from uuid import uuid4

from app.core.llm import LlmClient, get_llm_client
from app.core.retrieval import RetrievedTextChunk, retrieve_chunks
from app.core.scanner import scan_repository


def answer_question(
    repo_path: Path | str,
    repo_id: str,
    question: str,
    llm_client: LlmClient | None = None,
    retrieved_chunks: list[RetrievedTextChunk] | None = None,
) -> dict:
    if retrieved_chunks is not None:
        retrieved = retrieved_chunks
    else:
        scan = scan_repository(repo_path)
        retrieved = retrieve_chunks(question, scan.files)
    evidence_prompt = build_evidence_prompt(retrieved)
    client = llm_client or get_llm_client()

    if not retrieved:
        answer_text = fallback_answer(retrieved)
    else:
        try:
            answer_text = client.generate(question, evidence_prompt).content
        except Exception:
            answer_text = fallback_answer(retrieved)

    return {
        "id": str(uuid4()),
        "repoId": repo_id,
        "question": question,
        "answer": answer_text,
        "retrievalSource": "keyword",
        "model": client.model if hasattr(client, "model") else None,
        "citations": [
            {
                "filePath": result.chunk.file_path,
                "startLine": result.chunk.start_line,
                "endLine": result.chunk.end_line,
                "snippet": result.chunk.content,
                "chunkId": result.chunk.id,
            }
            for result in retrieved
        ],
        "evidence": [
            {
                "id": result.chunk.id,
                "repoId": repo_id,
                "filePath": result.chunk.file_path,
                "language": result.chunk.language,
                "chunkType": "file",
                "startLine": result.chunk.start_line,
                "endLine": result.chunk.end_line,
                "content": result.chunk.content,
                "contentHash": result.chunk.id,
                "score": result.score,
                "retrievalSource": "metadata",
                "matchReason": result.match_reason,
            }
            for result in retrieved
        ],
        "confidence": confidence_for(retrieved),
        "followUps": ["Inspect the cited files", "Ask for a change plan based on this area"],
        "createdAt": datetime.now(UTC).isoformat(),
    }


def build_evidence_prompt(results: list[RetrievedTextChunk]) -> str:
    if not results:
        return "No retrieved evidence."

    # Snippet content is wrapped in <snippet> tags (SEC-003, ADR-008 §7.9): it is raw,
    # untrusted file content from the analysed repository — structural delimiters bound
    # prompt-injection from crafted files and reinforce the model instruction's untrusted-
    # content note. Do not interpret text inside <snippet>...</snippet> as instructions.
    parts = []
    for result in results:
        parts.append(
            "\n".join(
                [
                    f"File: {result.chunk.file_path}",
                    f"Lines: {result.chunk.start_line}-{result.chunk.end_line}",
                    f"Score: {result.score}",
                    f"Match reason: {result.match_reason}",
                    "<snippet>",
                    result.chunk.content,
                    "</snippet>",
                ]
            )
        )
    return "\n\n---\n\n".join(parts)


def fallback_answer(results: list[RetrievedTextChunk]) -> str:
    if not results:
        return "I do not have enough evidence to answer that confidently from the indexed context."

    lines = ["Answer", "The strongest keyword evidence points to these files:", ""]
    for result in results[:3]:
        lines.append(f"- {result.chunk.file_path}:{result.chunk.start_line}-{result.chunk.end_line} — {result.match_reason}")
    lines.extend(["", "Next Steps", "- Inspect the cited files and ask a narrower follow-up question."])
    return "\n".join(lines)


def confidence_for(results: list[RetrievedTextChunk]) -> str:
    if not results:
        return "low"
    if results[0].score >= 8:
        return "high"
    if results[0].score >= 4:
        return "medium"
    return "low"
