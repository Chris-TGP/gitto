from __future__ import annotations

import ast
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.core.scanner import ScannedFile


ENTRY_FILENAMES = {
    "app.py",
    "main.py",
    "server.py",
    "index.js",
    "index.jsx",
    "index.ts",
    "index.tsx",
    "main.js",
    "main.jsx",
    "main.ts",
    "main.tsx",
    "page.tsx",
    "layout.tsx",
}

CONFIG_FILENAMES = {
    "docker-compose.yml",
    "next.config.js",
    "next.config.mjs",
    "next.config.ts",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "tsconfig.json",
    "vite.config.js",
    "vite.config.ts",
}

ROUTE_MARKERS = {
    "routes",
    "controllers",
    "views",
    "endpoints",
    "handlers",
}

ROUTE_FILENAMES = {
    "urls.py",      # Django URL conf
    "router.py",    # FastAPI/Flask APIRouter
    "routers.py",
}

TEST_MARKERS = {
    "__tests__",
    "spec",
    "specs",
    "test",
    "tests",
}

JS_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[^'"]+\s+from\s+)?|export\s+[^'"]+\s+from\s+|require\()\s*['"]([^'"]+)['"]"""
)

JS_RESOLUTION_SUFFIXES = (
    "",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".json",
    "/index.ts",
    "/index.tsx",
    "/index.js",
    "/index.jsx",
)

PY_RESOLUTION_SUFFIXES = (
    ".py",
    "/__init__.py",
)


@dataclass(frozen=True)
class LanguageSummary:
    language: str
    file_count: int
    line_count: int
    percentage: float


@dataclass(frozen=True)
class FileSummary:
    path: str
    language: str | None
    role: str
    line_count: int


@dataclass(frozen=True)
class ModuleSummary:
    id: str
    label: str
    path: str
    file_count: int
    summary: str
    important_files: list[FileSummary]


@dataclass(frozen=True)
class GraphNodeSummary:
    id: str
    label: str
    kind: str
    importance: float
    path: str | None = None
    language: str | None = None
    summary: str | None = None


@dataclass(frozen=True)
class GraphEdgeSummary:
    source: str
    target: str
    kind: str
    weight: float


@dataclass(frozen=True)
class ImportSummary:
    source_path: str
    specifier: str
    target_path: str | None
    kind: str


@dataclass(frozen=True)
class JourneySummary:
    id: str
    title: str
    description: str
    kind: str
    focus_node_ids: list[str]
    suggested_questions: list[str]


@dataclass(frozen=True)
class RepoModel:
    name: str
    languages: list[LanguageSummary]
    files: list[FileSummary]
    entry_points: list[FileSummary]
    modules: list[ModuleSummary]
    graph_nodes: list[GraphNodeSummary]
    graph_edges: list[GraphEdgeSummary]
    imports: list[ImportSummary]
    suggested_journeys: list[JourneySummary]
    indexing_notes: list[str]


def build_repo_model(repo_name: str, files: list[ScannedFile]) -> RepoModel:
    file_summaries = [summarize_file(file) for file in files]
    entry_points = rank_entry_points(file_summaries)
    modules = summarize_modules(file_summaries)
    imports = extract_imports(files)
    graph_nodes, graph_edges = build_graph(file_summaries, modules, imports)

    return RepoModel(
        name=repo_name,
        languages=summarize_languages(file_summaries),
        files=file_summaries,
        entry_points=entry_points,
        modules=modules,
        graph_nodes=graph_nodes,
        graph_edges=graph_edges,
        imports=imports,
        suggested_journeys=build_starter_journeys(file_summaries, entry_points, modules, imports),
        indexing_notes=build_indexing_notes(file_summaries, imports),
    )


def summarize_file(file: ScannedFile) -> FileSummary:
    return FileSummary(
        path=file.path,
        language=file.language,
        role=detect_file_role(file.path),
        line_count=file.line_count,
    )


def detect_file_role(path: str) -> str:
    pure_path = PurePosixPath(path)
    parts = set(pure_path.parts)
    name = pure_path.name

    if name in CONFIG_FILENAMES or name.startswith(".env"):
        return "config"
    if is_test_path(pure_path):
        return "test"
    if name in ENTRY_FILENAMES:
        return "entry"
    if name in ROUTE_FILENAMES or "middleware" in name.lower() or is_route_path(pure_path):
        return "route"
    return "source"


def is_route_path(path: PurePosixPath) -> bool:
    parts = path.parts
    part_set = set(parts)
    if part_set.intersection(ROUTE_MARKERS):
        return True
    if has_segment_sequence(parts, ("app", "api")) or has_segment_sequence(parts, ("pages", "api")):
        return True
    return "route." in path.name or path.name.startswith("route.")


def has_segment_sequence(parts: tuple[str, ...], sequence: tuple[str, ...]) -> bool:
    sequence_length = len(sequence)
    return any(parts[index : index + sequence_length] == sequence for index in range(len(parts)))


def is_test_path(path: PurePosixPath) -> bool:
    parts = set(path.parts)
    if parts.intersection(TEST_MARKERS):
        return True
    lowered_name = path.name.lower()
    return ".test." in lowered_name or ".spec." in lowered_name


def summarize_languages(files: list[FileSummary]) -> list[LanguageSummary]:
    language_counts: Counter[str] = Counter()
    language_lines: Counter[str] = Counter()

    for file in files:
        language = file.language or "Unknown"
        language_counts[language] += 1
        language_lines[language] += file.line_count

    total_lines = sum(language_lines.values())
    summaries = []
    for language, line_count in language_lines.most_common():
        percentage = round((line_count / total_lines) * 100, 2) if total_lines else 0
        summaries.append(
            LanguageSummary(
                language=language,
                file_count=language_counts[language],
                line_count=line_count,
                percentage=percentage,
            )
        )
    return summaries


def rank_entry_points(files: list[FileSummary], limit: int = 8) -> list[FileSummary]:
    candidates = [file for file in files if file.role in {"entry", "route", "config"}]
    return sorted(candidates, key=entry_point_sort_key)[:limit]


def entry_point_sort_key(file: FileSummary) -> tuple[int, int, str]:
    role_rank = {"entry": 0, "route": 1, "config": 2}.get(file.role, 3)
    depth = len(PurePosixPath(file.path).parts)
    return role_rank, depth, file.path


def summarize_modules(files: list[FileSummary]) -> list[ModuleSummary]:
    grouped_files: dict[str, list[FileSummary]] = defaultdict(list)
    for file in files:
        grouped_files[module_path_for(file.path)].append(file)

    modules = []
    for module_path, module_files in sorted(grouped_files.items()):
        important_files = sorted(module_files, key=module_file_sort_key)[:5]
        modules.append(
            ModuleSummary(
                id=node_id("module", module_path),
                label=module_label_for(module_path),
                path=module_path,
                file_count=len(module_files),
                summary=summarize_module(module_path, module_files),
                important_files=important_files,
            )
        )
    return modules


def module_path_for(path: str) -> str:
    parts = PurePosixPath(path).parts
    if len(parts) == 1:
        return "."
    if parts[0] == "apps" and len(parts) >= 2:
        return "/".join(parts[:2])
    if parts[0] in {"src", "app", "pages", "api", "lib", "packages"} and len(parts) >= 2:
        return "/".join(parts[:2])
    return parts[0]


def module_label_for(path: str) -> str:
    if path == ".":
        return "Repository Root"
    return path.replace("/", " / ")


def module_file_sort_key(file: FileSummary) -> tuple[int, int, str]:
    role_rank = {"entry": 0, "route": 1, "config": 2, "test": 3, "source": 4}.get(file.role, 5)
    return role_rank, file.line_count * -1, file.path


def summarize_module(module_path: str, files: list[FileSummary]) -> str:
    role_counts = Counter(file.role for file in files)
    main_roles = ", ".join(f"{role}:{count}" for role, count in role_counts.most_common(3))
    return f"{module_label_for(module_path)} contains {len(files)} indexed files ({main_roles})."


def build_graph(
    files: list[FileSummary],
    modules: list[ModuleSummary],
    imports: list[ImportSummary],
) -> tuple[list[GraphNodeSummary], list[GraphEdgeSummary]]:
    nodes: list[GraphNodeSummary] = []
    edges: list[GraphEdgeSummary] = []

    for module in modules:
        nodes.append(
            GraphNodeSummary(
                id=module.id,
                label=module.label,
                kind="module",
                importance=importance_for_module(module),
                path=module.path,
                summary=module.summary,
            )
        )

    for file in files:
        file_node_id = node_id("file", file.path)
        module_node_id = node_id("module", module_path_for(file.path))
        nodes.append(
            GraphNodeSummary(
                id=file_node_id,
                label=PurePosixPath(file.path).name,
                kind=file.role if file.role in {"route", "config", "test"} else "file",
                importance=importance_for_file(file),
                path=file.path,
                language=file.language,
            )
        )
        edges.append(
            GraphEdgeSummary(
                source=module_node_id,
                target=file_node_id,
                kind="contains",
                weight=1,
            )
        )

    for imported in imports:
        if not imported.target_path:
            continue
        edges.append(
            GraphEdgeSummary(
                source=node_id("file", imported.source_path),
                target=node_id("file", imported.target_path),
                kind="imports",
                weight=0.8,
            )
        )

    return nodes, edges


def extract_imports(files: list[ScannedFile]) -> list[ImportSummary]:
    indexed_paths = {file.path for file in files}
    imports: list[ImportSummary] = []

    for file in files:
        content = read_file_content(file)
        if content is None:
            continue

        specifiers = extract_import_specifiers(file.path, content)
        for specifier in specifiers:
            imports.append(
                ImportSummary(
                    source_path=file.path,
                    specifier=specifier,
                    target_path=resolve_import(file.path, specifier, indexed_paths),
                    kind="relative" if specifier.startswith(".") else "package",
                )
            )

    return imports


def read_file_content(file: ScannedFile) -> str | None:
    try:
        return file.absolute_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def extract_import_specifiers(path: str, content: str) -> list[str]:
    extension = PurePosixPath(path).suffix
    if extension in {".js", ".jsx", ".ts", ".tsx"}:
        return extract_js_import_specifiers(content)
    if extension == ".py":
        return extract_python_import_specifiers(path, content)
    return []


def extract_js_import_specifiers(content: str) -> list[str]:
    return list(dict.fromkeys(match.group(1) for match in JS_IMPORT_RE.finditer(content)))


def extract_python_import_specifiers(path: str, content: str) -> list[str]:
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []

    specifiers: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            specifier = python_import_from_specifier(path, node)
            if specifier:
                specifiers.append(specifier)
        elif isinstance(node, ast.Import):
            specifiers.extend(alias.name for alias in node.names)

    return list(dict.fromkeys(specifiers))


def python_import_from_specifier(path: str, node: ast.ImportFrom) -> str | None:
    if node.level <= 0:
        return node.module

    prefix = "./" if node.level == 1 else "../" * (node.level - 1)
    if not node.module:
        return prefix.rstrip("/")
    return f"{prefix}{node.module.replace('.', '/')}"


def resolve_import(source_path: str, specifier: str, indexed_paths: set[str]) -> str | None:
    if not specifier.startswith("."):
        return None

    source_dir = PurePosixPath(source_path).parent
    raw_target = normalize_posix_path(source_dir.joinpath(specifier))
    suffixes = PY_RESOLUTION_SUFFIXES if source_path.endswith(".py") else JS_RESOLUTION_SUFFIXES

    for suffix in suffixes:
        candidate = f"{raw_target}{suffix}"
        if candidate in indexed_paths:
            return candidate

    return None


def normalize_posix_path(path: PurePosixPath) -> str:
    normalized_parts: list[str] = []
    for part in path.parts:
        if part in {"", "."}:
            continue
        if part == "..":
            if normalized_parts:
                normalized_parts.pop()
            continue
        normalized_parts.append(part)
    return "/".join(normalized_parts)


def importance_for_module(module: ModuleSummary) -> float:
    entry_bonus = sum(1 for file in module.important_files if file.role == "entry") * 0.12
    route_bonus = sum(1 for file in module.important_files if file.role == "route") * 0.08
    size_score = min(module.file_count / 30, 0.55)
    return round(min(0.25 + size_score + entry_bonus + route_bonus, 1), 2)


def importance_for_file(file: FileSummary) -> float:
    role_base = {
        "entry": 0.95,
        "route": 0.82,
        "config": 0.72,
        "test": 0.45,
        "source": 0.52,
    }.get(file.role, 0.4)
    size_bonus = min(file.line_count / 1000, 0.18)
    return round(min(role_base + size_bonus, 1), 2)


def build_starter_journeys(
    files: list[FileSummary],
    entry_points: list[FileSummary],
    modules: list[ModuleSummary],
    imports: list[ImportSummary],
) -> list[JourneySummary]:
    route_files = [file for file in files if file.role == "route"]
    test_files = [file for file in files if file.role == "test"]
    config_files = [file for file in files if file.role == "config"]
    resolved_imports = [import_ref for import_ref in imports if import_ref.target_path]

    # Architecture Tour: entry points first → top modules by size → config → test (max 6)
    tour_nodes: list[str] = []
    for f in entry_points[:2]:
        tour_nodes.append(node_id("file", f.path))
    for m in sorted(modules, key=lambda m: m.file_count, reverse=True)[:3]:
        tour_nodes.append(node_id("module", m.path))
    if config_files and len(tour_nodes) < 6:
        tour_nodes.append(node_id("file", config_files[0].path))
    if test_files and len(tour_nodes) < 6:
        tour_nodes.append(node_id("file", test_files[0].path))

    return [
        JourneySummary(
            id="architecture-tour",
            title="Architecture Tour",
            description="Walk from the entry point through the main modules, then see how the app is configured and tested.",
            kind="architecture",
            focus_node_ids=tour_nodes,
            suggested_questions=architecture_questions(entry_points, modules, route_files, config_files),
        ),
        JourneySummary(
            id="find-implementation",
            title="Find Implementation",
            description="Search for a feature or concept and inspect the most relevant files first.",
            kind="find_implementation",
            focus_node_ids=[],
            suggested_questions=implementation_questions(modules, route_files, test_files, resolved_imports),
        ),
    ]


def architecture_questions(
    entry_points: list[FileSummary],
    modules: list[ModuleSummary],
    route_files: list[FileSummary],
    config_files: list[FileSummary],
) -> list[str]:
    questions = []
    if entry_points:
        questions.append(f"What starts in `{entry_points[0].path}`?")
    if len(modules) >= 2:
        module_list = ", ".join(module.path for module in modules[:3])
        questions.append(f"How do the main areas fit together: {module_list}?")
    if route_files:
        questions.append(f"Which requests are handled by `{route_files[0].path}`?")
    if config_files:
        questions.append(f"What does `{config_files[0].path}` configure for this project?")

    return with_fallback_questions(
        questions,
        [
            "Where does the application start?",
            "What are the main architectural areas?",
            "Where are routes or API endpoints defined?",
        ],
    )


def implementation_questions(
    modules: list[ModuleSummary],
    route_files: list[FileSummary],
    test_files: list[FileSummary],
    imports: list[ImportSummary],
) -> list[str]:
    questions = []
    if route_files:
        questions.append(f"If I change `{route_files[0].path}`, what else should I inspect?")
    if imports:
        questions.append(f"Why does `{imports[0].source_path}` import `{imports[0].target_path}`?")
    if test_files:
        questions.append(f"What behaviour is covered by `{test_files[0].path}`?")
    if modules:
        largest_module = max(modules, key=lambda module: module.file_count)
        questions.append(f"Where would I add a feature inside `{largest_module.path}`?")

    return with_fallback_questions(
        questions,
        [
            "Where is authentication handled?",
            "Where is persistence or database access configured?",
            "Where would I add a new feature?",
        ],
    )


def with_fallback_questions(questions: list[str], fallback: list[str], limit: int = 3) -> list[str]:
    unique_questions = []
    for question in [*questions, *fallback]:
        if question not in unique_questions:
            unique_questions.append(question)
        if len(unique_questions) == limit:
            return unique_questions
    return unique_questions


def build_indexing_notes(files: list[FileSummary], imports: list[ImportSummary]) -> list[str]:
    notes = []
    if not any(file.role == "test" for file in files):
        notes.append("No obvious test files were detected in the indexed set.")
    if not any(file.role == "route" for file in files):
        notes.append("No obvious route files were detected using the current heuristics.")
    unresolved_relative = [
        imported for imported in imports if imported.kind == "relative" and imported.target_path is None
    ]
    if unresolved_relative:
        notes.append(f"{len(unresolved_relative)} relative imports could not be resolved by the current heuristics.")
    return notes


def node_id(kind: str, value: str) -> str:
    normalized = value.replace("/", ":").replace(".", "_")
    return f"{kind}:{normalized}"
