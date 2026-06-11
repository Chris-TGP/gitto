from __future__ import annotations

from pathlib import Path

from app.core.model import FileSummary, JourneySummary, ModuleSummary, RepoModel, build_repo_model
from app.core.scanner import scan_repository

_README_NAMES = ("README.md", "README.rst", "README.txt", "README", "readme.md", "Readme.md")


def build_repo_overview(repo_id: str, repo_name: str, repo_path: Path | str) -> dict:
    scan = scan_repository(repo_path)
    model = build_repo_model(repo_name, scan.files)
    return repo_model_to_overview(repo_id, model)


def repo_model_to_overview(repo_id: str, model: RepoModel) -> dict:
    # Build edge-count and LOC lookups for GraphNode.metrics
    inbound: dict[str, int] = {}
    outbound: dict[str, int] = {}
    for edge in model.graph_edges:
        outbound[edge.source] = outbound.get(edge.source, 0) + 1
        inbound[edge.target] = inbound.get(edge.target, 0) + 1
    file_lines: dict[str, int] = {f.path: f.line_count for f in model.files if f.path}

    return {
        "repoId": repo_id,
        "name": model.name,
        "languages": [
            {
                "language": language.language,
                "fileCount": language.file_count,
                "lineCount": language.line_count,
                "percentage": language.percentage,
            }
            for language in model.languages
        ],
        "entryPoints": [file_ref(file) for file in model.entry_points],
        "modules": [module_summary(module) for module in model.modules],
        "routes": [file_route_ref(file) for file in model.files if file.role == "route"],
        "graph": {
            "nodes": [
                {
                    "id": node.id,
                    "label": node.label,
                    "kind": node.kind,
                    "importance": node.importance,
                    "path": node.path,
                    "language": node.language,
                    "summary": node.summary,
                    "metrics": {
                        "inboundEdges": inbound.get(node.id, 0),
                        "outboundEdges": outbound.get(node.id, 0),
                        "lines": file_lines.get(node.path) if node.path else None,
                    },
                }
                for node in model.graph_nodes
            ],
            "edges": [
                {
                    "source": edge.source,
                    "target": edge.target,
                    "kind": edge.kind,
                    "weight": edge.weight,
                }
                for edge in model.graph_edges
            ],
        },
        "suggestedJourneys": [journey_summary(journey) for journey in model.suggested_journeys],
        "indexingNotes": model.indexing_notes,
        "summary": None,
        "summarySource": None,
        "summaryModel": None,
        "imports": [
            {
                "sourcePath": imported.source_path,
                "specifier": imported.specifier,
                "targetPath": imported.target_path,
                "kind": imported.kind,
            }
            for imported in model.imports
        ],
    }


def file_ref(file: FileSummary) -> dict:
    return {
        "path": file.path,
        "language": file.language,
        "role": file.role,
        "startLine": 1 if file.line_count else None,
        "endLine": file.line_count or None,
    }


def module_summary(module: ModuleSummary) -> dict:
    return {
        "id": module.id,
        "label": module.label,
        "path": module.path,
        "fileCount": module.file_count,
        "summary": module.summary,
        "importantFiles": [file_ref(file) for file in module.important_files],
    }


def file_route_ref(file: FileSummary) -> dict:
    return {
        "routePath": route_path_for_file(file.path),
        "filePath": file.path,
        "method": None,
        "startLine": 1 if file.line_count else None,
        "handlerName": None,
    }


def route_path_for_file(path: str) -> str:
    parts = Path(path).parts
    if "api" in parts:
        api_index = parts.index("api")
        route_parts = list(parts[api_index + 1 :])
        if route_parts:
            route_parts[-1] = Path(route_parts[-1]).stem
        route_parts = [part for part in route_parts if part not in {"route", "index"}]
        return "/" + "/".join(route_parts)
    return "/" + Path(path).stem


def journey_summary(journey: JourneySummary) -> dict:
    return {
        "id": journey.id,
        "title": journey.title,
        "description": journey.description,
        "kind": journey.kind,
        "steps": [
            {
                "title": journey.title,
                "description": journey.description,
                "focusNodeIds": journey.focus_node_ids,
                "citations": [],
                "suggestedQuestions": journey.suggested_questions,
            }
        ],
    }


def compute_repo_summary(
    overview: dict, repo_root: Path, timeout_seconds: int = 25
) -> tuple[str, str, str | None]:
    """Return (summary_text, source, model_id).

    source ∈ 'readme' | 'structural'. model_id is the LLM model string on
    the README path, or None when the structural fallback is used.
    Tries README → LLM first; falls back to a structural description on any failure.
    The caller owns the best-effort wrapper — exceptions here propagate.
    """
    from app.core.llm import get_llm_client

    readme = _find_readme(repo_root)
    if readme:
        try:
            client = get_llm_client(timeout_seconds=timeout_seconds)
            response = client.generate(
                "In 2-3 sentences, what does this project do? Answer directly — no preamble.",
                f"README:\n{readme[:4000]}",
            )
            text = response.content.strip()
            if text:
                return text, "readme", response.model
        except Exception:
            pass

    return _structural_summary(overview), "structural", None


def _find_readme(repo_root: Path) -> str | None:
    for name in _README_NAMES:
        candidate = repo_root / name
        if candidate.is_file():
            try:
                return candidate.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
    return None


def _structural_summary(overview: dict) -> str:
    parts = []
    langs = overview.get("languages", [])
    if langs:
        parts.append(f"{langs[0]['language']} project")
    entry_count = len(overview.get("entryPoints", []))
    route_count = len(overview.get("routes", []))
    if entry_count:
        parts.append(f"{entry_count} entry point{'s' if entry_count != 1 else ''}")
    if route_count:
        parts.append(f"{route_count} route{'s' if route_count != 1 else ''}")
    return " · ".join(parts) if parts else "Multi-language project"


def _structural_file_explanation(path: str) -> str:
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    _TYPE_LABELS = {
        "py": "Python", "ts": "TypeScript", "tsx": "TypeScript/React",
        "js": "JavaScript", "jsx": "JavaScript/React", "go": "Go",
        "rs": "Rust", "java": "Java", "rb": "Ruby", "php": "PHP",
        "md": "Markdown documentation", "json": "JSON configuration",
        "yaml": "YAML configuration", "yml": "YAML configuration",
        "toml": "TOML configuration", "sql": "SQL", "sh": "shell script",
        "css": "stylesheet", "scss": "stylesheet",
    }
    kind = _TYPE_LABELS.get(ext, f"{ext.upper()} " if ext else "") + "file"
    name = path.rsplit("/", 1)[-1]
    return f"{name} is a {kind.strip()} at {path}."


def compute_file_explanation(
    path: str,
    content: str,
    timeout_seconds: int = 25,
) -> tuple[str, str, str | None]:
    """Compute an ELI5 explanation for a single file. Returns (explanation, source, model_id).

    Source is 'llm' when the LLM produced the explanation, 'structural' on fallback.
    """
    from app.core.llm import get_llm_client

    if not content.strip():
        return _structural_file_explanation(path), "structural", None

    try:
        client = get_llm_client(timeout_seconds=timeout_seconds)
        response = client.generate(
            (
                f"Explain this file in 2-3 plain-English sentences — "
                f"no jargon, no code examples. "
                f"Describe its purpose, what it contains, and how it fits the codebase. "
                f"File: {path}"
            ),
            f"File content:\n```\n{content[:4000]}\n```",
        )
        text = response.content.strip()
        if text:
            return text, "llm", response.model
    except Exception:
        pass

    return _structural_file_explanation(path), "structural", None
