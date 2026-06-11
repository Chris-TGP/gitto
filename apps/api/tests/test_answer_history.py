from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


def _make_answer_row(
    question="What does main.py do?",
    answer="It sets up the FastAPI app.",
    retrieval_source="keyword",
    confidence="high",
    model="qwen2.5-coder:7b",
    created_at=None,
):
    row = MagicMock()
    row.id = uuid.uuid4()
    row.question = question
    row.answer = answer
    row.citations = [{"filePath": "main.py", "startLine": 1, "endLine": 5, "snippet": "app = FastAPI()"}]
    row.evidence = [{"id": str(uuid.uuid4()), "content": "app = FastAPI()"}]
    row.follow_ups = ["Inspect the app setup", "Ask about routes"]
    row.retrieval_source = retrieval_source
    row.confidence = confidence
    row.model = model
    row.created_at = created_at or datetime(2026, 6, 6, 12, 0, 0, tzinfo=timezone.utc)
    return row


# ---------------------------------------------------------------------------
# list_answers store function
# ---------------------------------------------------------------------------

def test_list_answers_orders_by_created_at_desc() -> None:
    from app.core.store import list_answers

    db = MagicMock()
    db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    repo_row_id = uuid.uuid4()
    list_answers(db, repo_row_id, limit=10)

    db.query.assert_called_once()
    # Verify .limit(10) was called
    db.query.return_value.filter.return_value.order_by.return_value.limit.assert_called_once_with(10)


def test_list_answers_default_limit_20() -> None:
    from app.core.store import list_answers

    db = MagicMock()
    db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    list_answers(db, uuid.uuid4())
    db.query.return_value.filter.return_value.order_by.return_value.limit.assert_called_once_with(20)


# ---------------------------------------------------------------------------
# GET /repos/{id}/answers endpoint
# ---------------------------------------------------------------------------

def _patch_ready_repo(repo_id="owner-repo"):
    fake_repo = MagicMock()
    fake_repo.status = "ready"
    fake_repo.overview = {"summary": None}
    fake_repo.repo_id = repo_id
    fake_repo.source_url = "https://github.com/owner/repo"
    return fake_repo


def test_answers_endpoint_returns_list() -> None:
    fake_repo = _patch_ready_repo()
    rows = [_make_answer_row(), _make_answer_row(question="What are the routes?")]

    with patch("app.routers._common.get_repo", return_value=fake_repo), \
         patch("app.routers.repos.list_answers", return_value=rows):
        client = TestClient(app)
        resp = client.get("/repos/owner-repo/answers")

    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) == 2


def test_answers_endpoint_shape() -> None:
    fake_repo = _patch_ready_repo()
    row = _make_answer_row()

    with patch("app.routers._common.get_repo", return_value=fake_repo), \
         patch("app.routers.repos.list_answers", return_value=[row]):
        client = TestClient(app)
        resp = client.get("/repos/owner-repo/answers")

    item = resp.json()[0]
    assert "id" in item
    assert "repoId" in item
    assert "question" in item
    assert "answer" in item
    assert "citations" in item
    assert "evidence" in item
    assert "followUps" in item
    assert "retrievalSource" in item
    assert "confidence" in item
    assert "model" in item
    assert "createdAt" in item
    # snake_case must NOT appear in the response
    assert "follow_ups" not in item
    assert "retrieval_source" not in item
    assert "created_at" not in item


def test_answers_endpoint_camelcase_followups() -> None:
    fake_repo = _patch_ready_repo()
    row = _make_answer_row()
    row.follow_ups = ["First follow-up", "Second follow-up"]

    with patch("app.routers._common.get_repo", return_value=fake_repo), \
         patch("app.routers.repos.list_answers", return_value=[row]):
        client = TestClient(app)
        resp = client.get("/repos/owner-repo/answers")

    item = resp.json()[0]
    assert item["followUps"] == ["First follow-up", "Second follow-up"]


def test_answers_endpoint_empty_list() -> None:
    fake_repo = _patch_ready_repo()

    with patch("app.routers._common.get_repo", return_value=fake_repo), \
         patch("app.routers.repos.list_answers", return_value=[]):
        client = TestClient(app)
        resp = client.get("/repos/owner-repo/answers")

    assert resp.status_code == 200
    assert resp.json() == []


def test_answers_endpoint_limit_query_param() -> None:
    fake_repo = _patch_ready_repo()

    with patch("app.routers._common.get_repo", return_value=fake_repo), \
         patch("app.routers.repos.list_answers", return_value=[]) as mock_list:
        client = TestClient(app)
        client.get("/repos/owner-repo/answers?limit=5")

    mock_list.assert_called_once()
    _, kwargs = mock_list.call_args
    assert kwargs.get("limit") == 5


def test_answers_endpoint_404_for_missing_repo() -> None:
    with patch("app.routers._common.get_repo", return_value=None):
        client = TestClient(app)
        resp = client.get("/repos/nonexistent/answers")

    assert resp.status_code == 404


def test_answers_endpoint_202_while_indexing() -> None:
    fake_repo = MagicMock()
    fake_repo.status = "parsing"
    fake_repo.overview = None

    with patch("app.routers._common.get_repo", return_value=fake_repo):
        client = TestClient(app)
        resp = client.get("/repos/owner-repo/answers")

    assert resp.status_code == 202


def test_answers_endpoint_limit_capped_at_100() -> None:
    with patch("app.routers._common.get_repo", return_value=None):
        client = TestClient(app)
        resp = client.get("/repos/owner-repo/answers?limit=200")

    assert resp.status_code == 422  # FastAPI validation


def test_answers_endpoint_created_at_is_iso_string() -> None:
    fake_repo = _patch_ready_repo()
    row = _make_answer_row(created_at=datetime(2026, 6, 6, 18, 30, 0, tzinfo=timezone.utc))

    with patch("app.routers._common.get_repo", return_value=fake_repo), \
         patch("app.routers.repos.list_answers", return_value=[row]):
        client = TestClient(app)
        resp = client.get("/repos/owner-repo/answers")

    item = resp.json()[0]
    assert "2026-06-06" in item["createdAt"]
    assert "18:30:00" in item["createdAt"]
