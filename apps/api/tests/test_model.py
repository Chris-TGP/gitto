from pathlib import Path

from app.core.model import (
    FileSummary,
    GraphEdgeSummary,
    GraphNodeSummary,
    RepoModel,
    build_repo_model,
    detect_file_role,
    extract_js_import_specifiers,
    extract_python_import_specifiers,
    module_path_for,
)
from app.core.overview import repo_model_to_overview
from app.core.scanner import scan_repository


def test_build_repo_model_summarizes_languages_modules_and_entry_points(tmp_path: Path) -> None:
    (tmp_path / "apps" / "web" / "app").mkdir(parents=True)
    (tmp_path / "apps" / "api" / "app").mkdir(parents=True)
    (tmp_path / "apps" / "api" / "tests").mkdir(parents=True)
    (tmp_path / "apps" / "web" / "app" / "page.tsx").write_text("export default function Page() {}\n")
    (tmp_path / "apps" / "api" / "app" / "main.py").write_text("print('api')\n")
    (tmp_path / "apps" / "api" / "tests" / "test_main.py").write_text("def test_main(): pass\n")
    (tmp_path / "package.json").write_text("{}\n")

    scan = scan_repository(tmp_path)
    model = build_repo_model("demo", scan.files)

    assert [language.language for language in model.languages] == ["Python", "TypeScript React", "JSON"]
    assert [module.path for module in model.modules] == [".", "apps/api", "apps/web"]
    assert model.entry_points[0].path == "apps/api/app/main.py"
    assert any(node.id == "module:apps:api" for node in model.graph_nodes)
    assert any(edge.kind == "contains" for edge in model.graph_edges)
    assert model.suggested_journeys[0].id == "architecture-tour"


def test_build_repo_model_resolves_relative_import_edges(tmp_path: Path) -> None:
    (tmp_path / "src" / "features").mkdir(parents=True)
    (tmp_path / "src" / "lib").mkdir(parents=True)
    (tmp_path / "src" / "features" / "page.tsx").write_text("import { api } from '../lib/api'\n")
    (tmp_path / "src" / "lib" / "api.ts").write_text("export const api = {}\n")

    scan = scan_repository(tmp_path)
    model = build_repo_model("demo", scan.files)

    assert model.imports[0].source_path == "src/features/page.tsx"
    assert model.imports[0].specifier == "../lib/api"
    assert model.imports[0].target_path == "src/lib/api.ts"
    assert any(
        edge.kind == "imports"
        and edge.source == "file:src:features:page_tsx"
        and edge.target == "file:src:lib:api_ts"
        for edge in model.graph_edges
    )


def test_build_repo_model_generates_repo_aware_questions(tmp_path: Path) -> None:
    (tmp_path / "apps" / "web" / "app" / "api" / "users").mkdir(parents=True)
    (tmp_path / "apps" / "web" / "src" / "lib").mkdir(parents=True)
    (tmp_path / "apps" / "web" / "tests").mkdir(parents=True)
    (tmp_path / "apps" / "web" / "app" / "page.tsx").write_text(
        "import { api } from '../src/lib/api'\nexport default function Page() {}\n"
    )
    (tmp_path / "apps" / "web" / "app" / "api" / "users" / "route.ts").write_text(
        "export async function GET() {}\n"
    )
    (tmp_path / "apps" / "web" / "src" / "lib" / "api.ts").write_text("export const api = {}\n")
    (tmp_path / "apps" / "web" / "tests" / "api.test.ts").write_text("test('api', () => {})\n")
    (tmp_path / "package.json").write_text("{}\n")

    scan = scan_repository(tmp_path)
    model = build_repo_model("demo", scan.files)

    architecture_questions = model.suggested_journeys[0].suggested_questions
    implementation_questions = model.suggested_journeys[1].suggested_questions

    assert any("apps/web/app/page.tsx" in question for question in architecture_questions)
    assert any("apps/web/app/api/users/route.ts" in question for question in architecture_questions)
    assert any("apps/web/src/lib/api.ts" in question for question in implementation_questions)
    assert any("apps/web/tests/api.test.ts" in question for question in implementation_questions)


def test_detect_file_role_uses_simple_repo_heuristics() -> None:
    assert detect_file_role("apps/api/app/main.py") == "entry"
    assert detect_file_role("apps/web/app/api/users/route.ts") == "route"
    assert detect_file_role("src/auth/middleware.ts") == "route"
    assert detect_file_role("pyproject.toml") == "config"
    assert detect_file_role("tests/test_scanner.py") == "test"
    assert detect_file_role("src/lib/client.ts") == "source"


def test_detect_file_role_recognises_route_filenames() -> None:
    # 792c6fd: ROUTE_FILENAMES — Django urls.py, FastAPI/Flask router.py + routers.py
    assert detect_file_role("app/urls.py") == "route"
    assert detect_file_role("api/router.py") == "route"
    assert detect_file_role("api/routers.py") == "route"


def test_detect_file_role_recognises_route_marker_dirs() -> None:
    # 792c6fd: ROUTE_MARKERS additions — endpoints/ and handlers/ dirs
    assert detect_file_role("endpoints/users.py") == "route"
    assert detect_file_role("handlers/events.py") == "route"


def test_repo_model_to_overview_populates_node_metrics() -> None:
    # 792c6fd: GraphNode.metrics was always null; now inbound/outbound/lines populated.
    node_a = GraphNodeSummary(id="file:src:a_py", label="a.py", kind="file", importance=0.5, path="src/a.py")
    node_b = GraphNodeSummary(id="file:src:b_py", label="b.py", kind="file", importance=0.3, path="src/b.py")
    node_c = GraphNodeSummary(id="file:src:c_py", label="c.py", kind="file", importance=0.2, path=None)
    edge_ab = GraphEdgeSummary(source="file:src:a_py", target="file:src:b_py", kind="imports", weight=1.0)
    edge_cb = GraphEdgeSummary(source="file:src:c_py", target="file:src:b_py", kind="imports", weight=1.0)
    file_a = FileSummary(path="src/a.py", language="Python", role="source", line_count=42)
    file_b = FileSummary(path="src/b.py", language="Python", role="source", line_count=10)

    model = RepoModel(
        name="demo",
        languages=[],
        files=[file_a, file_b],
        entry_points=[],
        modules=[],
        graph_nodes=[node_a, node_b, node_c],
        graph_edges=[edge_ab, edge_cb],
        imports=[],
        suggested_journeys=[],
        indexing_notes=[],
    )

    overview = repo_model_to_overview("demo-repo", model)
    nodes_by_id = {n["id"]: n for n in overview["graph"]["nodes"]}

    a = nodes_by_id["file:src:a_py"]
    b = nodes_by_id["file:src:b_py"]
    c = nodes_by_id["file:src:c_py"]

    # a: 1 outbound edge, 0 inbound, 42 lines
    assert a["metrics"]["outboundEdges"] == 1
    assert a["metrics"]["inboundEdges"] == 0
    assert a["metrics"]["lines"] == 42

    # b: 0 outbound, 2 inbound (from a + c), 10 lines
    assert b["metrics"]["inboundEdges"] == 2
    assert b["metrics"]["outboundEdges"] == 0
    assert b["metrics"]["lines"] == 10

    # c: path=None → lines is None
    assert c["metrics"]["lines"] is None


def test_module_path_for_groups_common_project_shapes() -> None:
    assert module_path_for("apps/web/app/page.tsx") == "apps/web"
    assert module_path_for("src/features/auth/login.ts") == "src/features"
    assert module_path_for("README.md") == "."


def test_extract_js_import_specifiers_handles_common_forms() -> None:
    content = """
import React from 'react'
import './globals.css'
export { thing } from '../lib/thing'
const api = require("@acme/api")
"""
    assert extract_js_import_specifiers(content) == ["react", "./globals.css", "../lib/thing", "@acme/api"]


def test_extract_python_import_specifiers_handles_absolute_and_relative_imports() -> None:
    content = """
import os
from .utils import helper
from ..core.service import run
from package.client import Client
"""
    assert extract_python_import_specifiers("src/app/main.py", content) == [
        "os",
        "./utils",
        "../core/service",
        "package.client",
    ]
