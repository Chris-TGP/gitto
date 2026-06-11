from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.db
def test_local_repo_overview_returns_overview(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "page.tsx").write_text("export default function Page() {}\n")

    response = client.get(
        "/repos/local/overview",
        params={"path": str(tmp_path), "repo_id": "demo", "repo_name": "Demo"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["repoId"] == "demo"
    assert body["name"] == "Demo"
    assert body["entryPoints"][0]["path"] == "app/page.tsx"
    assert body["graph"]["nodes"]


def test_local_repo_overview_rejects_missing_path(tmp_path: Path) -> None:
    response = client.get("/repos/local/overview", params={"path": str(tmp_path / "missing")})

    assert response.status_code == 404


def test_local_repo_overview_rejects_file_path(tmp_path: Path) -> None:
    file_path = tmp_path / "README.md"
    file_path.write_text("# Demo\n")

    response = client.get("/repos/local/overview", params={"path": str(file_path)})

    assert response.status_code == 400


@pytest.mark.db
def test_ask_local_repo_returns_answer(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "auth.ts").write_text("export function authenticate() { return true }\n")

    def fake_answer_question(repo_path: Path, repo_id: str, question: str, **kwargs) -> dict:
        return {
            "id": "answer-1",
            "repoId": repo_id,
            "question": question,
            "answer": "Authentication evidence is in src/auth.ts.",
            "citations": [
                {
                    "filePath": "src/auth.ts",
                    "startLine": 1,
                    "endLine": 1,
                    "snippet": "export function authenticate() { return true }",
                    "chunkId": "chunk-1",
                }
            ],
            "evidence": [],
            "confidence": "high",
            "followUps": [],
            "createdAt": "2026-06-04T00:00:00+00:00",
        }

    monkeypatch.setattr("app.routers.local.answer_question", fake_answer_question)

    response = client.post(
        "/repos/local/questions",
        json={"path": str(tmp_path), "repo_id": "demo", "question": "Where is auth handled?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["repoId"] == "demo"
    assert body["answer"] == "Authentication evidence is in src/auth.ts."
    assert body["citations"][0]["filePath"] == "src/auth.ts"


def test_ask_local_repo_rejects_missing_path(tmp_path: Path) -> None:
    response = client.post(
        "/repos/local/questions",
        json={"path": str(tmp_path / "missing"), "question": "Where is auth handled?"},
    )

    assert response.status_code == 404


def test_get_local_repo_file_returns_text_file(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    file_path = tmp_path / "src" / "app.py"
    file_path.write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")

    response = client.get(
        "/repos/local/files",
        params={"path": str(tmp_path), "file_path": "src/app.py"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["path"] == "src/app.py"
    assert body["language"] == "Python"
    assert body["lineCount"] == 2
    assert body["content"] == "from fastapi import FastAPI\napp = FastAPI()\n"


def test_get_local_repo_file_rejects_path_traversal(tmp_path: Path) -> None:
    outside_file = tmp_path.parent / "outside.txt"
    outside_file.write_text("nope", encoding="utf-8")

    response = client.get(
        "/repos/local/files",
        params={"path": str(tmp_path), "file_path": "../outside.txt"},
    )

    assert response.status_code == 400


def test_get_local_repo_file_rejects_excluded_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("SECRET=value\n", encoding="utf-8")

    response = client.get(
        "/repos/local/files",
        params={"path": str(tmp_path), "file_path": ".env"},
    )

    assert response.status_code == 400


def test_get_local_repo_file_rejects_large_file(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("app.core.file_reader.MAX_FILE_BYTES", 4)
    (tmp_path / "README.md").write_text("too large", encoding="utf-8")

    response = client.get(
        "/repos/local/files",
        params={"path": str(tmp_path), "file_path": "README.md"},
    )

    assert response.status_code == 413


# SEC-005 prerequisite: /repos/local/* disabled when AUTH_ENABLED (GIT-ADR-022 Track-B gate)


def test_local_endpoints_return_400_when_auth_enabled(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GITTO_AUTH_ENABLED", "true")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-at-least-32-chars-long!")

    for method, url, kwargs in [
        ("get", "/repos/local/overview", {"params": {"path": str(tmp_path)}}),
        ("post", "/repos/local/questions", {"json": {"path": str(tmp_path), "question": "hi"}}),
        ("get", "/repos/local/files", {"params": {"path": str(tmp_path), "file_path": "x.py"}}),
    ]:
        response = getattr(client, method)(url, **kwargs)
        assert response.status_code == 400, f"{method.upper()} {url} should return 400 when auth enabled"
        assert "authentication is enabled" in response.json()["detail"]


# Auth-on integration — gitto/auth-on-integration-test
# Root-cause prevention for the 2026-06-09 ingest-401 bug: the suite runs auth-off
# so "server-side call without cookie" was invisible. These three tests catch that class.


def test_post_repos_returns_401_without_cookie_when_auth_enabled(monkeypatch) -> None:
    from app.core.auth import get_current_user_id
    from app.main import app

    monkeypatch.setenv("GITTO_AUTH_ENABLED", "true")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-at-least-32-chars-long!")
    monkeypatch.delitem(app.dependency_overrides, get_current_user_id)

    response = client.post("/repos", json={"source_url": "https://github.com/owner/repo"})
    assert response.status_code == 401


def test_get_repos_returns_401_without_cookie_when_auth_enabled(monkeypatch) -> None:
    from app.core.auth import get_current_user_id
    from app.main import app

    monkeypatch.setenv("GITTO_AUTH_ENABLED", "true")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-at-least-32-chars-long!")
    monkeypatch.delitem(app.dependency_overrides, get_current_user_id)

    response = client.get("/repos")
    assert response.status_code == 401


def test_post_repos_proceeds_past_auth_with_valid_session(monkeypatch) -> None:
    import uuid

    from app.core.auth import SESSION_COOKIE_NAME, get_current_user_id, sign_session
    from app.main import app

    monkeypatch.setenv("GITTO_AUTH_ENABLED", "true")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-at-least-32-chars-long!")
    monkeypatch.delitem(app.dependency_overrides, get_current_user_id)

    token = sign_session(uuid.uuid4())
    authed = TestClient(app)
    authed.cookies.set(SESSION_COOKIE_NAME, token)
    fake_row = MagicMock()
    fake_row.status = "ready"
    with _mock_ingest_ctx(index_result=fake_row):
        response = authed.post("/repos", json={"source_url": "https://github.com/owner/repo"})
    assert response.status_code != 401


# Regression: duplicate file path in one scan must not crash ingest with 500 (b59473b)
# A scanner emitting the same path twice violated uq_files_repo_path → opaque 500.

def test_replace_repo_files_skips_duplicate_paths() -> None:
    from app.core.models import FileRow
    from app.core.store import replace_repo_files_and_chunks

    mock_db = MagicMock()
    mock_repo = MagicMock()

    files_data = [
        {"path": "README.md", "chunks": [], "language": None, "size_bytes": 100,
         "line_count": 3, "role": "docs", "content_hash": "h1"},
        {"path": "README.md", "chunks": [], "language": None, "size_bytes": 100,  # duplicate
         "line_count": 3, "role": "docs", "content_hash": "h1"},
        {"path": "src/main.py", "chunks": [], "language": "python", "size_bytes": 200,
         "line_count": 10, "role": "source", "content_hash": "h2"},
    ]

    replace_repo_files_and_chunks(mock_db, mock_repo, files_data)

    file_row_adds = [c for c in mock_db.add.call_args_list if isinstance(c.args[0], FileRow)]
    assert len(file_row_adds) == 2  # only 2 unique paths, not 3


# SEC-001: repo path must be inside the configured base directory (ADR-008 §7.7)

def test_local_repo_overview_rejects_path_outside_base_dir(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GITTO_BASE_REPO_DIR", str(tmp_path))
    outside = tmp_path.parent

    response = client.get("/repos/local/overview", params={"path": str(outside)})

    assert response.status_code == 400
    assert "outside the permitted base directory" in response.json()["detail"]


def test_ask_local_repo_rejects_path_outside_base_dir(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GITTO_BASE_REPO_DIR", str(tmp_path))
    outside = tmp_path.parent

    response = client.post(
        "/repos/local/questions",
        json={"path": str(outside), "question": "anything"},
    )

    assert response.status_code == 400
    assert "outside the permitted base directory" in response.json()["detail"]


def test_get_local_repo_file_rejects_repo_path_outside_base_dir(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GITTO_BASE_REPO_DIR", str(tmp_path))
    outside = tmp_path.parent

    response = client.get(
        "/repos/local/files",
        params={"path": str(outside), "file_path": "README.md"},
    )

    assert response.status_code == 400
    assert "outside the permitted base directory" in response.json()["detail"]


def test_local_repo_overview_resolves_relative_path(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GITTO_BASE_REPO_DIR", str(tmp_path))
    subdir = tmp_path / "myrepo"
    subdir.mkdir()

    # Passing a bare relative name — should resolve to BASE_REPO_DIR/myrepo
    response = client.get("/repos/local/overview", params={"path": "myrepo"})

    # Path exists and is a dir, so we get past validation (404 = repo content missing, not path error)
    assert response.status_code != 400


def test_local_repo_overview_rejects_relative_traversal(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GITTO_BASE_REPO_DIR", str(tmp_path))

    # Relative traversal ../outside should resolve outside BASE_REPO_DIR
    response = client.get("/repos/local/overview", params={"path": "../outside"})

    assert response.status_code == 400
    assert "outside the permitted base directory" in response.json()["detail"]


# SEC-004: file-count cap (ADR-008 §7.10)

@pytest.mark.db
def test_local_repo_overview_returns_400_when_scan_limit_exceeded(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GITTO_SCAN_FILE_LIMIT", "2")
    for i in range(3):
        (tmp_path / f"file{i}.py").write_text(f"x = {i}\n")

    response = client.get("/repos/local/overview", params={"path": str(tmp_path)})

    assert response.status_code == 400
    assert "over 2 files" in response.json()["detail"]


@pytest.mark.db
def test_ask_local_repo_returns_400_when_scan_limit_exceeded(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GITTO_SCAN_FILE_LIMIT", "2")
    for i in range(3):
        (tmp_path / f"file{i}.py").write_text(f"x = {i}\n")

    response = client.post(
        "/repos/local/questions",
        json={"path": str(tmp_path), "question": "What does this do?"},
    )

    assert response.status_code == 400
    assert "over 2 files" in response.json()["detail"]


# ---------------------------------------------------------------------------
# GET /repos — repo listing endpoint (ed92112)
# ---------------------------------------------------------------------------

def _fake_repo_row(
    repo_id: str = "github-owner-myrepo",
    name: str = "myrepo",
    source_url: str = "https://github.com/owner/myrepo",
    status: str = "ready",
    indexed_at=None,
    overview=None,
) -> MagicMock:
    row = MagicMock()
    row.repo_id = repo_id
    row.name = name
    row.source_url = source_url
    row.status = status
    row.indexed_at = indexed_at
    row.ingest_kind = None
    row.upstream_status = None
    row.overview = overview
    return row


def _mock_db_ctx(rows):
    """Return a context-manager patch stack for list_all_repos returns rows."""
    from contextlib import ExitStack
    stack = ExitStack()
    stack.enter_context(patch("app.routers.repos.list_all_repos", return_value=rows))
    return stack


def test_list_repos_returns_empty_list_when_no_repos() -> None:
    # ed92112: GET /repos returns [] when no ready repos exist.
    with _mock_db_ctx([]):
        response = client.get("/repos")
    assert response.status_code == 200
    assert response.json() == []


def test_list_repos_returns_correct_schema() -> None:
    # ed92112: GET /repos response must include repoId/name/sourceUrl/status/indexedAt.
    ts = datetime(2026, 6, 6, 14, 0, 0, tzinfo=UTC)
    row = _fake_repo_row(indexed_at=ts)
    with _mock_db_ctx([row]):
        response = client.get("/repos")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["repoId"] == "github-owner-myrepo"
    assert data[0]["name"] == "myrepo"
    assert data[0]["sourceUrl"] == "https://github.com/owner/myrepo"
    assert data[0]["status"] == "ready"
    assert data[0]["indexedAt"] is not None


def test_list_repos_indexed_at_none_serialises_as_null() -> None:
    # ed92112: repos without an indexedAt timestamp must serialise as null, not crash.
    row = _fake_repo_row(indexed_at=None)
    with _mock_db_ctx([row]):
        response = client.get("/repos")
    assert response.status_code == 200
    assert response.json()[0]["indexedAt"] is None


# ---------------------------------------------------------------------------
# GET /repos/{repo_id}/overview — remote repo status codes (09a50e1)
# ---------------------------------------------------------------------------

def _mock_get_repo_ctx(repo_row):
    """Patch get_repo for the remote-repo endpoints."""
    from contextlib import ExitStack
    stack = ExitStack()
    stack.enter_context(patch("app.routers._common.get_repo", return_value=repo_row))
    return stack


def test_remote_repo_overview_returns_404_when_not_found() -> None:
    # 09a50e1: unknown repo_id must return 404 before the frontend can poll.
    with _mock_get_repo_ctx(None):
        response = client.get("/repos/github-nobody-nowhere/overview")
    assert response.status_code == 404


def test_remote_repo_overview_returns_422_when_failed() -> None:
    # 09a50e1: a repo that failed indexing returns 422 so the UI can surface the error.
    row = MagicMock()
    row.status = "failed"
    row.last_error = "git clone timed out"
    with _mock_get_repo_ctx(row):
        response = client.get("/repos/github-owner-repo/overview")
    assert response.status_code == 422
    assert "failed" in response.json()["detail"].lower()


def test_remote_repo_overview_returns_202_while_indexing() -> None:
    # 09a50e1: the frontend 202 guard expects this status + detail while the repo is still
    # being indexed (cloning/scanning/parsing/…). Confirmed in the live API architecture fyi.
    row = MagicMock()
    row.status = "cloning"
    row.overview = None
    with _mock_get_repo_ctx(row):
        response = client.get("/repos/github-owner-repo/overview")
    assert response.status_code == 202
    assert "Still indexing" in response.json()["detail"]
    assert "cloning" in response.json()["detail"]


def test_remote_repo_overview_returns_200_when_ready() -> None:
    # 09a50e1: a ready repo returns the stored overview dict.
    fake_overview = {"repoId": "github-owner-repo", "name": "repo", "entryPoints": [], "graph": {"nodes": [], "edges": []}}
    row = MagicMock()
    row.status = "ready"
    row.overview = fake_overview
    with _mock_get_repo_ctx(row):
        response = client.get("/repos/github-owner-repo/overview")
    assert response.status_code == 200
    assert response.json()["repoId"] == "github-owner-repo"


# ---------------------------------------------------------------------------
# POST /repos — ingest endpoint (09a50e1 / ADR-009)
# ---------------------------------------------------------------------------

def _mock_ingest_ctx(index_result=None, index_exc=None):
    from contextlib import ExitStack
    stack = ExitStack()
    if index_exc is not None:
        stack.enter_context(patch("app.routers.ingest.index_remote_repo", side_effect=index_exc))
    else:
        stack.enter_context(patch("app.routers.ingest.index_remote_repo", return_value=index_result))
    return stack


def test_post_repos_rejects_non_allowlisted_url() -> None:
    # 91aec86: allowlist is {github.com, gitlab.com}; other hosts return 400.
    response = client.post("/repos", json={"source_url": "https://bitbucket.org/owner/repo"})
    assert response.status_code == 400


def test_post_repos_returns_422_on_clone_error() -> None:
    # 09a50e1: CloneError during indexing (bad repo, network failure) → 422 so
    # the UI can show "indexing failed" rather than a 5xx.
    from app.core.cloner import CloneError
    with _mock_ingest_ctx(index_exc=CloneError("git clone failed")):
        response = client.post("/repos", json={"source_url": "https://github.com/owner/repo"})
    assert response.status_code == 422
    assert "git clone failed" in response.json()["detail"]


def test_post_repos_returns_201_on_success() -> None:
    # 09a50e1: successful ingest returns 201 + {repoId, status}.
    fake_row = MagicMock()
    fake_row.status = "ready"
    with _mock_ingest_ctx(index_result=fake_row):
        response = client.post("/repos", json={"source_url": "https://github.com/owner/repo"})
    assert response.status_code == 201
    data = response.json()
    assert data["repoId"] == "github-owner-repo"
    assert data["status"] == "ready"


# ---------------------------------------------------------------------------
# POST /repos/{repo_id}/reindex — re-embedding endpoint (71860d8 / ADR-012)
# ---------------------------------------------------------------------------

def _mock_reindex_ctx(repo_row=None, get_repo_return=None):
    """Patch get_repo + indexer internals for the reindex endpoint."""
    from contextlib import ExitStack
    stack = ExitStack()
    stack.enter_context(patch("app.routers._common.get_repo", return_value=get_repo_return))
    stack.enter_context(patch("app.core.indexer._snapshot_embeddings", return_value={}))
    stack.enter_context(patch("app.core.indexer._run_embedding_phase"))
    return stack


def test_reindex_endpoint_returns_202_and_ok_status() -> None:
    # 71860d8: POST /repos/{id}/reindex on a ready repo must return 202 + {repoId, status:"ok"}.
    row = MagicMock()
    row.status = "ready"
    row.overview = {"repoId": "github-owner-repo"}
    with _mock_reindex_ctx(get_repo_return=row):
        response = client.post("/repos/github-owner-repo/reindex")
    assert response.status_code == 202
    assert response.json()["repoId"] == "github-owner-repo"
    assert response.json()["status"] == "ok"


def test_reindex_endpoint_returns_404_for_missing_repo() -> None:
    # 71860d8: unknown repo_id must return 404 (via _get_ready_repo guard).
    with _mock_reindex_ctx(get_repo_return=None):
        response = client.post("/repos/github-nobody-nowhere/reindex")
    assert response.status_code == 404


def test_reindex_endpoint_returns_202_while_indexing() -> None:
    # 71860d8: a repo still being indexed raises _get_ready_repo's 202 guard.
    row = MagicMock()
    row.status = "cloning"
    row.overview = None
    with _mock_reindex_ctx(get_repo_return=row):
        response = client.post("/repos/github-owner-repo/reindex")
    assert response.status_code == 202
    assert "Still indexing" in response.json()["detail"]


# ---------------------------------------------------------------------------
# POST /repos/{repo_id}/history — GIT-ADR-014 (64ff026)
# ---------------------------------------------------------------------------

def _make_history_result():
    from app.core.history import ActivityBucketData, ContributorData, FileHistoryData, HistoryResult
    return HistoryResult(
        total_commits=3,
        files=[FileHistoryData(path="main.py", churn=3, last_commit_date="2026-06-06", hotspot_rank=1.0)],
        top_contributors=[ContributorData(name="Alice", commit_count=3)],
        activity_buckets=[ActivityBucketData(period="2026-W23", count=3)],
    )


def test_history_endpoint_returns_404_for_missing_repo() -> None:
    # GIT-ADR-014: unknown repo_id → 404 via _get_ready_repo guard.
    with patch("app.routers._common.get_repo", return_value=None):
        response = client.post("/repos/github-nobody-nowhere/history")
    assert response.status_code == 404


def test_history_endpoint_returns_202_while_indexing() -> None:
    # GIT-ADR-014: a repo still being indexed → 202 via _get_ready_repo guard.
    row = MagicMock()
    row.status = "cloning"
    row.overview = None
    with patch("app.routers._common.get_repo", return_value=row):
        response = client.post("/repos/github-owner-repo/history")
    assert response.status_code == 202
    assert "Still indexing" in response.json()["detail"]


def test_history_endpoint_returns_422_when_history_fetch_exceeds_byte_cap() -> None:
    # GIT-ADR-014 security binding (audit.md): if deepen_clone raises HistoryError
    # (post-fetch byte cap exceeded + shallow state restored), endpoint returns 422.
    from app.core.history import HistoryError
    row = MagicMock()
    row.status = "ready"
    row.overview = {}
    row.source_url = "https://github.com/owner/repo"
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.core.history.deepen_clone",
               side_effect=HistoryError("Repository exceeded size limit after history fetch")):
        response = client.post("/repos/github-owner-repo/history")
    assert response.status_code == 422
    assert "size" in response.json()["detail"].lower()


def test_history_endpoint_returns_200_with_correct_shape() -> None:
    # GIT-ADR-014: successful history pull returns status=done + all three surfaces.
    row = MagicMock()
    row.status = "ready"
    row.overview = {}
    row.source_url = "https://github.com/owner/repo"
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.core.history.deepen_clone"), \
         patch("app.core.history.extract_git_history", return_value=_make_history_result()):
        response = client.post("/repos/github-owner-repo/history")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "done"
    assert data["totalCommits"] == 3
    assert data["files"][0]["path"] == "main.py"
    assert data["files"][0]["churn"] == 3
    assert data["topContributors"][0]["name"] == "Alice"
    assert data["activityBuckets"][0]["period"] == "2026-W23"


def test_history_endpoint_local_repo_skips_deepen_clone() -> None:
    # GIT-ADR-014 security binding: LOCAL repos skip deepen_clone entirely —
    # full history is already on disk and no network fetch / byte-cap guard applies.
    row = MagicMock()
    row.status = "ready"
    row.overview = {}
    row.source_url = "/tmp/repos/GITTO"  # local — NOT github.com
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/repos/GITTO")), \
         patch("app.core.history.extract_git_history", return_value=_make_history_result()) as mock_extract, \
         patch("app.core.history.deepen_clone") as mock_deepen:
        response = client.post("/repos/local-gitto/history")
    assert response.status_code == 200
    mock_deepen.assert_not_called()
    mock_extract.assert_called_once()


def test_history_endpoint_returns_profile_url_for_github_noreply_contributor() -> None:
    # 719e168 (ADR-014): profileUrl present in topContributors response for GitHub noreply email;
    # email itself must NOT appear anywhere in the response (PII binding).
    from app.core.history import ActivityBucketData, ContributorData, FileHistoryData, HistoryResult
    row = MagicMock()
    row.status = "ready"
    row.overview = {}
    row.source_url = "https://github.com/owner/repo"
    history = HistoryResult(
        total_commits=1,
        files=[FileHistoryData(path="main.py", churn=1, last_commit_date="2026-06-07", hotspot_rank=1.0)],
        top_contributors=[ContributorData(name="Octocat", commit_count=1,
                                          profile_url="https://github.com/octocat")],
        activity_buckets=[ActivityBucketData(period="2026-W23", count=1)],
    )
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.core.history.deepen_clone"), \
         patch("app.core.history.extract_git_history", return_value=history):
        response = client.post("/repos/github-owner-repo/history")
    assert response.status_code == 200
    contributor = response.json()["topContributors"][0]
    assert contributor["profileUrl"] == "https://github.com/octocat"
    assert "email" not in str(response.json())  # PII binding: no email in response


def test_history_endpoint_patches_risk_when_commits_gte_3() -> None:
    # f4e378b: risk formula is pure churn_norm; patching only runs when
    # total_commits >= 3 (shallow histories collapse churn_norm to 1.0 for
    # all files, making the signal meaningless) AND nodes exist in the overview.
    from app.core.history import ActivityBucketData, ContributorData, FileHistoryData, HistoryResult
    row = MagicMock()
    row.status = "ready"
    row.source_url = "https://github.com/owner/repo"
    row.overview = {
        "graph": {
            "nodes": [{"path": "main.py", "importance": 0.8}]
        }
    }
    history = HistoryResult(
        total_commits=5,
        files=[FileHistoryData(path="main.py", churn=5, last_commit_date="2026-06-06", hotspot_rank=1.0)],
        top_contributors=[ContributorData(name="Dev", commit_count=5)],
        activity_buckets=[ActivityBucketData(period="2026-W23", count=5)],
    )
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.core.history.deepen_clone"), \
         patch("app.core.history.extract_git_history", return_value=history):
        response = client.post("/repos/github-owner-repo/history")
    assert response.status_code == 200
    # Risk should have been written into the overview node
    updated_nodes = row.overview["graph"]["nodes"]
    assert updated_nodes[0].get("risk") is not None, "risk must be patched for >= 3 commits"
    assert 0.0 <= updated_nodes[0]["risk"] <= 1.0


def test_list_repos_returns_ingest_kind_and_upstream_status() -> None:
    # d6a594c (GIT-ADR-015): list response must include ingestKind + upstreamStatus for badge display.
    row = _fake_repo_row(indexed_at=datetime(2026, 6, 7, 12, 0, 0, tzinfo=UTC))
    row.ingest_kind = "remote"
    row.upstream_status = "current"
    with _mock_db_ctx([row]):
        response = client.get("/repos")
    assert response.status_code == 200
    data = response.json()
    assert data[0]["ingestKind"] == "remote"
    assert data[0]["upstreamStatus"] == "current"


def test_list_repos_overview_fields_null_when_no_overview() -> None:
    # repo-card-fields: repos without a stored overview return null/empty for the three gallery fields.
    row = _fake_repo_row(overview=None)
    with _mock_db_ctx([row]):
        data = client.get("/repos").json()
    assert data[0]["summary"] is None
    assert data[0]["languages"] == []
    assert data[0]["fileCount"] is None


def test_list_repos_overview_fields_projected_from_overview() -> None:
    # repo-card-fields: summary, top-2 language names, and total fileCount are projected from overview JSONB.
    ov = {
        "summary": "A concise project summary.",
        "languages": [
            {"language": "Python", "fileCount": 42, "lineCount": 3000, "percentage": 70.0},
            {"language": "TypeScript", "fileCount": 18, "lineCount": 1200, "percentage": 30.0},
            {"language": "Shell", "fileCount": 3, "lineCount": 80, "percentage": 5.0},
        ],
    }
    row = _fake_repo_row(overview=ov)
    with _mock_db_ctx([row]):
        data = client.get("/repos").json()
    assert data[0]["summary"] == "A concise project summary."
    assert data[0]["languages"] == ["Python", "TypeScript"]  # top 2 only
    assert data[0]["fileCount"] == 63  # 42 + 18 + 3


def test_remote_repo_overview_returns_provenance_fields() -> None:
    # d6a594c (GIT-ADR-015): 200 overview must include ingestKind/isShallow/cloneDepth/upstreamStatus.
    fake_ov = {"repoId": "github-owner-repo", "name": "repo", "entryPoints": [], "graph": {"nodes": [], "edges": []}}
    row = MagicMock()
    row.status = "ready"
    row.overview = fake_ov
    row.source_url = "https://github.com/owner/repo"
    row.ingest_kind = "remote"
    row.is_shallow = True
    row.clone_depth = 1
    row.upstream_status = "current"
    row.last_upstream_check_at = None
    row.last_known_upstream_head = "abc123"
    row.commit_sha = "def456"
    row.indexed_at = None
    with _mock_get_repo_ctx(row), \
         patch("app.routers.repos.is_hosted_url", return_value=True), \
         patch("app.routers.repos.ttl_expired", return_value=False):
        response = client.get("/repos/github-owner-repo/overview")
    assert response.status_code == 200
    data = response.json()
    assert data["ingestKind"] == "remote"
    assert data["isShallow"] is True
    assert data["cloneDepth"] == 1
    assert data["upstreamStatus"] == "current"
    assert data["lastKnownUpstreamHead"] == "abc123"


def test_remote_repo_overview_refresh_true_forces_upstream_check() -> None:
    # d6a594c (GIT-ADR-015): ?refresh=true bypasses TTL and forces check_upstream_status call.
    fake_ov = {"repoId": "github-owner-repo", "name": "repo", "entryPoints": [], "graph": {"nodes": [], "edges": []}}
    row = MagicMock()
    row.status = "ready"
    row.overview = fake_ov
    row.source_url = "https://github.com/owner/repo"
    row.ingest_kind = "remote"
    row.is_shallow = True
    row.clone_depth = 1
    row.upstream_status = "unknown"
    row.last_upstream_check_at = None
    row.last_known_upstream_head = None
    row.commit_sha = "abc"
    row.indexed_at = None
    with _mock_get_repo_ctx(row), \
         patch("app.routers.repos.is_hosted_url", return_value=True), \
         patch("app.routers.repos.ttl_expired", return_value=False), \
         patch("app.routers.repos.check_upstream_status", return_value=("current", "newhash")) as mock_check:
        response = client.get("/repos/github-owner-repo/overview?refresh=true")
    assert response.status_code == 200
    mock_check.assert_called_once()
    assert response.json()["upstreamStatus"] == "current"


def test_history_endpoint_skips_risk_when_total_commits_lt_3() -> None:
    # f4e378b: with fewer than 3 commits, churn_norm collapses to 1.0 for all
    # files — the signal is meaningless, so risk patching is skipped entirely.
    from app.core.history import ActivityBucketData, ContributorData, FileHistoryData, HistoryResult
    row = MagicMock()
    row.status = "ready"
    row.source_url = "https://github.com/owner/repo"
    row.overview = {
        "graph": {
            "nodes": [{"path": "main.py", "importance": 0.8}]
        }
    }
    history = HistoryResult(
        total_commits=2,  # below the >= 3 threshold
        files=[FileHistoryData(path="main.py", churn=2, last_commit_date="2026-06-06", hotspot_rank=1.0)],
        top_contributors=[ContributorData(name="Dev", commit_count=2)],
        activity_buckets=[ActivityBucketData(period="2026-W23", count=2)],
    )
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.core.history.deepen_clone"), \
         patch("app.core.history.extract_git_history", return_value=history):
        response = client.post("/repos/github-owner-repo/history")
    assert response.status_code == 200
    # Risk must NOT be patched — the overview node should have no "risk" key
    nodes = row.overview["graph"]["nodes"]
    assert nodes[0].get("risk") is None, "risk must not be patched for < 3 commits"


# ---------------------------------------------------------------------------
# GET /repos/{repo_id}/explain-file — ELI5 endpoint wiring (5fb29ce / F-file-eli5)
# ---------------------------------------------------------------------------

def _ready_repo_row(source_url: str = "https://github.com/owner/repo"):
    row = MagicMock()
    row.status = "ready"
    row.overview = {}
    row.source_url = source_url
    return row


def _mock_file(content: str = "def foo(): pass"):
    f = MagicMock()
    f.content = content
    return f


def test_explain_file_returns_404_when_repo_not_found() -> None:
    # 5fb29ce: unknown repo → 404 via _get_ready_repo guard (same as other endpoints).
    with patch("app.routers._common.get_repo", return_value=None):
        response = client.get("/repos/github-nobody-nowhere/explain-file?path=app/utils.py")
    assert response.status_code == 404


def test_explain_file_returns_202_while_indexing() -> None:
    # 5fb29ce: repo still indexing → 202 via _get_ready_repo guard.
    row = MagicMock()
    row.status = "cloning"
    row.overview = None
    with patch("app.routers._common.get_repo", return_value=row):
        response = client.get("/repos/github-owner-repo/explain-file?path=app/utils.py")
    assert response.status_code == 202


def test_explain_file_returns_404_when_file_not_found() -> None:
    # 5fb29ce: FileReadError(404) from read_repo_file propagates as HTTP 404.
    from app.core.file_reader import FileReadError
    row = _ready_repo_row()
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.routers.repos.read_repo_file", side_effect=FileReadError(404, "File path does not exist: missing.py")):
        response = client.get("/repos/github-owner-repo/explain-file?path=missing.py")
    assert response.status_code == 404
    assert "does not exist" in response.json()["detail"]


def test_explain_file_returns_200_from_cache() -> None:
    # 5fb29ce: cache hit → returns cached fields without calling compute_file_explanation.
    row = _ready_repo_row()
    cached = MagicMock()
    cached.explanation = "Handles DB queries."
    cached.explanation_source = "llm"
    cached.explanation_model = "haiku-4-5"
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.routers.repos.read_repo_file", return_value=_mock_file()), \
         patch("app.routers.repos.get_file_explanation", return_value=cached), \
         patch("app.core.overview.compute_file_explanation") as mock_compute:
        response = client.get("/repos/github-owner-repo/explain-file?path=app/db.py")
    assert response.status_code == 200
    data = response.json()
    assert data["path"] == "app/db.py"
    assert data["explanation"] == "Handles DB queries."
    assert data["explanationSource"] == "llm"
    assert data["explanationModel"] == "haiku-4-5"
    mock_compute.assert_not_called()


def test_explain_file_returns_200_on_cache_miss_and_persists() -> None:
    # 5fb29ce: cache miss → compute called, result persisted, fields returned.
    row = _ready_repo_row()
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.routers.repos.read_repo_file", return_value=_mock_file()), \
         patch("app.routers.repos.get_file_explanation", return_value=None), \
         patch("app.core.overview.compute_file_explanation", return_value=("Utility helpers.", "llm", "haiku-4-5")), \
         patch("app.routers.repos.set_file_explanation") as mock_persist:
        response = client.get("/repos/github-owner-repo/explain-file?path=app/utils.py")
    assert response.status_code == 200
    data = response.json()
    assert data["explanation"] == "Utility helpers."
    assert data["explanationSource"] == "llm"
    assert data["explanationModel"] == "haiku-4-5"
    mock_persist.assert_called_once()


# ---------------------------------------------------------------------------
# POST /repos/{repo_id}/sync — repo-sync endpoint wiring (51bd2a0 / F-repo-sync)
# ---------------------------------------------------------------------------

def _sync_ready_row(commit_sha: str = "old" * 10):
    row = MagicMock()
    row.status = "ready"
    row.overview = {}
    row.source_url = "https://github.com/owner/repo"
    row.commit_sha = commit_sha
    row.name = "repo"
    return row


def test_sync_endpoint_returns_404_when_repo_not_found() -> None:
    # 51bd2a0: unknown repo → 404 via _get_ready_repo guard.
    with patch("app.routers._common.get_repo", return_value=None):
        response = client.post("/repos/github-nobody-nowhere/sync")
    assert response.status_code == 404


def test_sync_endpoint_returns_202_while_indexing() -> None:
    # 51bd2a0: repo still indexing → 202 via _get_ready_repo guard.
    row = MagicMock()
    row.status = "cloning"
    row.overview = None
    with patch("app.routers._common.get_repo", return_value=row):
        response = client.post("/repos/github-owner-repo/sync")
    assert response.status_code == 202


def test_sync_endpoint_returns_400_for_local_repo() -> None:
    # 51bd2a0: local repos have no upstream → 400.
    row = _sync_ready_row()
    row.source_url = "/tmp/repos/my-local-repo"
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.ingest.is_hosted_url", return_value=False):
        response = client.post("/repos/my-local-repo/sync")
    assert response.status_code == 400
    assert "no upstream" in response.json()["detail"].lower()


def test_sync_endpoint_returns_502_when_fetch_fails() -> None:
    from app.core.cloner import FetchError
    row = _sync_ready_row()
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.ingest.is_hosted_url", return_value=True), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.routers.ingest.fetch_repo", side_effect=FetchError("git fetch failed: remote hung up")):
        response = client.post("/repos/github-owner-repo/sync")
    assert response.status_code == 502
    assert "fetch failed" in response.json()["detail"].lower()


def test_sync_endpoint_returns_200_no_change_when_sha_identical() -> None:
    # 51bd2a0: remote SHA == stored SHA → no_change, _run_index NOT called.
    sha = "a" * 40
    row = _sync_ready_row(commit_sha=sha)
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.ingest.is_hosted_url", return_value=True), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.routers.ingest.fetch_repo", return_value=(sha, "2026-06-07T12:00:00+00:00")), \
         patch("app.core.indexer._run_index") as mock_run_index:
        response = client.post("/repos/github-owner-repo/sync")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "no_change"
    assert data["changed"] is False
    assert data["commitShaBefore"] == sha
    assert data["commitShaAfter"] == sha
    mock_run_index.assert_not_called()


def test_sync_endpoint_returns_200_synced_when_sha_advances() -> None:
    # 51bd2a0: remote SHA differs → synced, _run_index called, changed=True.
    old_sha = "a" * 40
    new_sha = "b" * 40
    row = _sync_ready_row(commit_sha=old_sha)
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.ingest.is_hosted_url", return_value=True), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.routers.ingest.fetch_repo", return_value=(new_sha, "2026-06-07T13:00:00+00:00")), \
         patch("app.core.indexer._run_index") as mock_run_index, \
         patch("app.core.indexer._snapshot_embeddings"):
        response = client.post("/repos/github-owner-repo/sync")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "synced"
    assert data["changed"] is True
    assert data["commitShaBefore"] == old_sha
    assert data["commitShaAfter"] == new_sha
    mock_run_index.assert_called_once()


# ---------------------------------------------------------------------------
# GET /repos/{repo_id}/history — history-persist HTTP wiring (39439f1)
# ---------------------------------------------------------------------------

def test_get_history_returns_404_when_repo_not_found() -> None:
    # 39439f1: unknown repo → 404 via _get_ready_repo guard.
    with patch("app.routers._common.get_repo", return_value=None):
        response = client.get("/repos/github-nobody-nowhere/history")
    assert response.status_code == 404


def test_get_history_returns_202_while_indexing() -> None:
    # 39439f1: repo still indexing → 202 via _get_ready_repo guard.
    row = MagicMock()
    row.status = "cloning"
    row.overview = None
    with patch("app.routers._common.get_repo", return_value=row):
        response = client.get("/repos/github-owner-repo/history")
    assert response.status_code == 202


def test_get_history_returns_200_with_stored_payload() -> None:
    # 39439f1: GET /repos/{id}/history returns stored git_history JSONB when present.
    stored = {
        "status": "done",
        "totalCommits": 7,
        "files": [{"path": "main.py", "churn": 3, "lastCommitDate": "2026-06-07", "hotspotRank": 1.0}],
        "topContributors": [{"name": "Alice", "commitCount": 5}],
        "activityBuckets": [{"period": "2026-W23", "count": 3}],
    }
    row = MagicMock()
    row.status = "ready"
    row.overview = {}
    row.git_history = stored
    with patch("app.routers._common.get_repo", return_value=row):
        response = client.get("/repos/github-owner-repo/history")
    assert response.status_code == 200
    data = response.json()
    assert data["totalCommits"] == 7
    assert data["topContributors"][0]["name"] == "Alice"
    assert data["files"][0]["path"] == "main.py"


# ---------------------------------------------------------------------------
# POST /repos/{id}/upstream-diff (GIT-ADR-019 — sem semantic diff)
# ---------------------------------------------------------------------------


def test_upstream_diff_returns_404_for_missing_repo() -> None:
    # _get_ready_repo guard: repo not in DB → 404.
    with patch("app.routers._common.get_repo", return_value=None):
        response = client.post("/repos/github-missing-repo/upstream-diff")
    assert response.status_code == 404


def test_upstream_diff_returns_202_while_indexing() -> None:
    # _get_ready_repo guard: repo still indexing → 202.
    row = MagicMock()
    row.status = "indexing"
    with patch("app.routers._common.get_repo", return_value=row):
        response = client.post("/repos/github-owner-repo/upstream-diff")
    assert response.status_code == 202


def test_upstream_diff_returns_400_for_local_repo() -> None:
    # GIT-ADR-019 constraint: local repos have no upstream → 400.
    row = MagicMock()
    row.status = "ready"
    row.source_url = "/tmp/repos/myrepo"
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.history.is_hosted_url", return_value=False):
        response = client.post("/repos/local-myrepo/upstream-diff")
    assert response.status_code == 400
    assert "local" in response.json()["detail"].lower()


def test_upstream_diff_returns_422_when_no_commit_sha() -> None:
    # Repo indexed but commit_sha not populated → 422.
    row = MagicMock()
    row.status = "ready"
    row.source_url = "https://github.com/owner/repo"
    row.commit_sha = None
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.history.is_hosted_url", return_value=True):
        response = client.post("/repos/github-owner-repo/upstream-diff")
    assert response.status_code == 422


def test_upstream_diff_returns_200_with_entity_changes() -> None:
    # GIT-ADR-019: happy path — sem available, changes returned with correct shape.
    from app.core.sem_diff import EntityChange
    row = MagicMock()
    row.status = "ready"
    row.source_url = "https://github.com/owner/repo"
    row.commit_sha = "fromsha111"
    row.upstream_diff_cache = {}
    entity = EntityChange(
        entity_name="parse_config",
        entity_type="function",
        file_path="src/config.py",
        change_type="modified",
    )
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.history.is_hosted_url", return_value=True), \
         patch("app.routers.history.fetch_upstream_head", return_value="tosha222"), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.core.sem_diff.run_sem_diff", return_value=[entity]):
        response = client.post("/repos/github-owner-repo/upstream-diff")
    assert response.status_code == 200
    data = response.json()
    assert data["available"] is True
    assert data["fromSha"] == "fromsha111"
    assert data["toSha"] == "tosha222"
    assert data["entities"][0]["entityName"] == "parse_config"
    assert data["entities"][0]["changeType"] == "modified"


def test_upstream_diff_degrades_gracefully_when_sem_unavailable() -> None:
    # GIT-ADR-019: SemUnavailableError → available=false, no exception raised.
    from app.core.sem_diff import SemUnavailableError
    row = MagicMock()
    row.status = "ready"
    row.source_url = "https://github.com/owner/repo"
    row.commit_sha = "fromsha111"
    row.upstream_diff_cache = {}
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.history.is_hosted_url", return_value=True), \
         patch("app.routers.history.fetch_upstream_head", return_value="tosha222"), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp/fake")), \
         patch("app.core.sem_diff.run_sem_diff", side_effect=SemUnavailableError("sem not found")):
        response = client.post("/repos/github-owner-repo/upstream-diff")
    assert response.status_code == 200
    data = response.json()
    assert data["available"] is False
    assert data["entities"] == []


def test_upstream_diff_degrades_gracefully_when_fetch_fails() -> None:
    # GIT-ADR-019: CloneError during fetch → available=false (no sem run).
    from app.core.cloner import CloneError
    row = MagicMock()
    row.status = "ready"
    row.source_url = "https://github.com/owner/repo"
    row.commit_sha = "fromsha111"
    row.upstream_diff_cache = {}
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.history.is_hosted_url", return_value=True), \
         patch("app.routers.history.fetch_upstream_head", side_effect=CloneError("git fetch failed")):
        response = client.post("/repos/github-owner-repo/upstream-diff")
    assert response.status_code == 200
    data = response.json()
    assert data["available"] is False
    assert data["toSha"] is None
    assert data["entities"] == []


def test_upstream_diff_returns_cached_result_on_sha_match() -> None:
    # GIT-ADR-019: if from_sha already in cache, return cached result without fetching.
    cached = {
        "repoId": "github-owner-repo",
        "fromSha": "fromsha111",
        "toSha": "tosha222",
        "available": True,
        "entities": [{"entityName": "old_fn", "entityType": "function",
                       "filePath": "src/old.py", "changeType": "deleted"}],
    }
    row = MagicMock()
    row.status = "ready"
    row.source_url = "https://github.com/owner/repo"
    row.commit_sha = "fromsha111"
    row.upstream_diff_cache = {"fromsha111:tosha222": cached}
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.history.is_hosted_url", return_value=True), \
         patch("app.routers.history.fetch_upstream_head") as mock_fetch:
        response = client.post("/repos/github-owner-repo/upstream-diff")
    assert response.status_code == 200
    mock_fetch.assert_not_called()
    assert response.json()["entities"][0]["entityName"] == "old_fn"


def test_upstream_diff_cache_merges_not_overwrites() -> None:
    """Writing a new diff entry must merge into upstream_diff_cache, not replace it (bug 4)."""
    from pathlib import Path
    from app.core.sem_diff import SemUnavailableError

    existing_key = "sha_old:sha_prev"
    existing_result = {
        "repoId": "github-owner-repo", "fromSha": "sha_old", "toSha": "sha_prev",
        "available": True, "entities": [],
    }
    row = MagicMock()
    row.status = "ready"
    row.overview = {"languages": []}
    row.source_url = "https://github.com/owner/repo"
    row.repo_id = "github-owner-repo"
    row.commit_sha = "sha_new"
    row.upstream_diff_cache = {existing_key: existing_result}

    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.routers.history.is_hosted_url", return_value=True), \
         patch("app.routers.history.fetch_upstream_head", return_value="sha_upstream"), \
         patch("app.routers._common._repo_fs_root", return_value=Path("/tmp")), \
         patch("app.core.sem_diff.run_sem_diff", side_effect=SemUnavailableError("unavailable")):
        response = client.post("/repos/github-owner-repo/upstream-diff")

    assert response.status_code == 200
    # The pre-existing cache entry must still be present after the write (merge, not replace)
    assert existing_key in row.upstream_diff_cache
    assert "sha_new:sha_upstream" in row.upstream_diff_cache


# ---------------------------------------------------------------------------
# core/errors.py — HTTP-boundary 503 paths (f616621)
# ---------------------------------------------------------------------------

def test_llm_config_error_yields_503_at_http_boundary() -> None:
    """LlmConfigError raised in answer_question must reach the HTTP boundary as 503.

    Guards against a broken register_exception_handlers() wiring — the
    test_errors.py mapping table check alone wouldn't catch that.
    """
    from app.core.llm import LlmConfigError

    with patch("app.routers.local.index_repo"), \
         patch("app.routers.local.retrieve_chunks_from_db", return_value=([], "keyword")), \
         patch("app.routers.local.answer_question", side_effect=LlmConfigError("no key")), \
         patch("app.routers.local._resolve_repo_path") as mock_path:
        mock_path.return_value = MagicMock(exists=lambda: True, is_dir=lambda: True, name="repo")
        response = client.post(
            "/repos/local/questions",
            json={"path": "/tmp/repo", "question": "what is this?", "repoId": "local-repo"},
        )
    assert response.status_code == 503


def test_embedding_config_error_yields_503_at_http_boundary() -> None:
    """EmbeddingConfigError raised in _run_embedding_phase must reach the HTTP boundary as 503.

    Guards against a broken register_exception_handlers() wiring.
    """
    from app.core.embedding import EmbeddingConfigError

    row = MagicMock()
    row.status = "ready"
    row.overview = {"repoId": "github-owner-repo"}
    with patch("app.routers._common.get_repo", return_value=row), \
         patch("app.core.indexer._snapshot_embeddings", return_value={}), \
         patch("app.core.indexer._run_embedding_phase", side_effect=EmbeddingConfigError("no provider")):
        response = client.post("/repos/github-owner-repo/reindex")
    assert response.status_code == 503
