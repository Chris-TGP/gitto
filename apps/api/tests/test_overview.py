from pathlib import Path

from app.core.overview import build_repo_overview, route_path_for_file


def test_build_repo_overview_matches_frontend_contract_shape(tmp_path: Path) -> None:
    (tmp_path / "apps" / "web" / "app" / "api" / "users").mkdir(parents=True)
    (tmp_path / "apps" / "web" / "src" / "lib").mkdir(parents=True)
    (tmp_path / "apps" / "web" / "app" / "page.tsx").write_text(
        "import { api } from '../src/lib/api'\nexport default function Page() {}\n"
    )
    (tmp_path / "apps" / "web" / "src" / "lib" / "api.ts").write_text("export const api = {}\n")
    (tmp_path / "apps" / "web" / "app" / "api" / "users" / "route.ts").write_text(
        "export async function GET() {}\n"
    )

    overview = build_repo_overview("demo", "Demo", tmp_path)

    assert overview["repoId"] == "demo"
    assert overview["name"] == "Demo"
    assert {language["language"] for language in overview["languages"]} == {"TypeScript", "TypeScript React"}
    assert overview["entryPoints"][0]["path"] == "apps/web/app/page.tsx"
    assert overview["modules"][0]["path"] == "apps/web"
    assert overview["routes"][0]["routePath"] == "/users"
    assert any(edge["kind"] == "imports" for edge in overview["graph"]["edges"])
    assert overview["suggestedJourneys"][0]["steps"][0]["suggestedQuestions"]
    assert overview["imports"][0]["targetPath"] == "apps/web/src/lib/api.ts"


def test_route_path_for_file_handles_common_api_paths() -> None:
    assert route_path_for_file("apps/web/app/api/users/route.ts") == "/users"
    assert route_path_for_file("pages/api/accounts/index.ts") == "/accounts"
    assert route_path_for_file("src/controllers/auth.py") == "/auth"
