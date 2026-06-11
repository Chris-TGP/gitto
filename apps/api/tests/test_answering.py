from pathlib import Path

from app.core.answering import answer_question, build_evidence_prompt
from app.core.llm import LlmResponse
from app.core.retrieval import RetrievedTextChunk, TextChunk


class FakeLlmClient:
    def generate(self, question: str, evidence_prompt: str) -> LlmResponse:
        assert "src/auth.ts" in evidence_prompt
        return LlmResponse(content="Answer\nAuth is handled in src/auth.ts.", provider="fake", model="fake")


def test_answer_question_retrieves_evidence_and_uses_llm(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "auth.ts").write_text("export function authenticate() { return true }\n")
    (tmp_path / "src" / "routes.ts").write_text("export const routes = []\n")

    answer = answer_question(
        repo_path=tmp_path,
        repo_id="demo",
        question="Where is auth handled?",
        llm_client=FakeLlmClient(),
    )

    assert answer["repoId"] == "demo"
    assert answer["answer"] == "Answer\nAuth is handled in src/auth.ts."
    assert answer["citations"][0]["filePath"] == "src/auth.ts"
    assert answer["evidence"][0]["retrievalSource"] == "metadata"


def test_answer_question_falls_back_when_no_evidence(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Demo\n")

    answer = answer_question(
        repo_path=tmp_path,
        repo_id="demo",
        question="Where is auth handled?",
        llm_client=FakeLlmClient(),
    )

    assert answer["confidence"] == "low"
    assert "not have enough evidence" in answer["answer"]


def test_answer_question_citation_paths_all_appear_in_evidence(tmp_path: Path) -> None:
    # ADR-003: every citation must trace back to a chunk that was actually retrieved.
    # citations[] and evidence[] must reference the same file paths — no fabricated citations.
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "auth.ts").write_text("export function authenticate() { return true }\n")
    (tmp_path / "src" / "routes.ts").write_text("export const routes = []\n")

    answer = answer_question(
        repo_path=tmp_path,
        repo_id="demo",
        question="Where is auth handled?",
        llm_client=FakeLlmClient(),
    )

    evidence_paths = {e["filePath"] for e in answer["evidence"]}
    for citation in answer["citations"]:
        assert citation["filePath"] in evidence_paths


def test_answer_question_no_evidence_produces_empty_citations(tmp_path: Path) -> None:
    # ADR-003 negative case: when retrieval finds nothing, the response must carry
    # zero citations and zero evidence — not fabricated references.
    (tmp_path / "README.md").write_text("# Demo\n")

    answer = answer_question(
        repo_path=tmp_path,
        repo_id="demo",
        question="Where is auth handled?",
        llm_client=FakeLlmClient(),
    )

    assert answer["citations"] == []
    assert answer["evidence"] == []


def test_answer_question_top_level_retrieval_source_and_model(tmp_path: Path) -> None:
    # 59697b0: top-level retrievalSource and model must be populated so persist_answer()
    # stores provenance rather than NULLs. retrievalSource="keyword" (current path);
    # model=None when client has no .model attr (FakeLlmClient).
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "auth.ts").write_text("export function authenticate() { return true }\n")

    answer = answer_question(
        repo_path=tmp_path,
        repo_id="demo",
        question="Where is auth handled?",
        llm_client=FakeLlmClient(),
    )

    assert answer["retrievalSource"] == "keyword"
    assert "model" in answer


def test_build_evidence_prompt_wraps_snippet_in_structural_delimiters() -> None:
    # SEC-003: snippet content is wrapped in <snippet>…</snippet> to bound prompt
    # injection from adversarially crafted file content.
    chunk = TextChunk(
        id="chunk:abc",
        file_path="src/auth.ts",
        language="TypeScript",
        start_line=1,
        end_line=3,
        content="export function authenticate() {\n  return true\n}",
    )
    result = RetrievedTextChunk(chunk=chunk, score=4.2, match_reason="content:auth, role:source")

    prompt = build_evidence_prompt([result])

    assert "<snippet>" in prompt
    assert "</snippet>" in prompt
    # The raw content appears between the delimiters, not naked in the prompt.
    snippet_start = prompt.index("<snippet>")
    snippet_end = prompt.index("</snippet>")
    assert "authenticate" in prompt[snippet_start:snippet_end]
    # The word "authenticate" must NOT appear before the opening tag (outside the boundary).
    assert "authenticate" not in prompt[:snippet_start]
