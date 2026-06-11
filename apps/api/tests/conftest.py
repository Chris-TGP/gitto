import os
from collections.abc import Generator
from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def allow_all_repo_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    # Tests use tmp_path (under /tmp) which is outside the production base dir.
    # Set GITTO_BASE_REPO_DIR=/ to allow any path during the test suite.
    monkeypatch.setenv("GITTO_BASE_REPO_DIR", "/")


def pytest_runtest_setup(item: pytest.Item) -> None:
    if item.get_closest_marker("db") and not os.environ.get("GITTO_DATABASE_URL"):
        pytest.skip("requires GITTO_DATABASE_URL")


@pytest.fixture(autouse=True)
def _override_fastapi_dependencies():
    """Override get_db and get_current_user_id for every test.

    FastAPI Depends resolution is bypassed when handlers are called directly —
    callers must pass db and owner_id explicitly (or patch the underlying stores).
    For TestClient tests, this fixture makes all routes work without a live DB.
    Tests that need specific db/auth behaviour can update dependency_overrides
    themselves; pop(key, None) teardown here is safe (no-op if already removed).
    """
    from app.core.auth import LOCAL_USER_ID, get_current_user_id
    from app.core.database import get_db
    from app.main import app

    mock_session = MagicMock()

    def mock_get_db():
        yield mock_session

    app.dependency_overrides[get_db] = mock_get_db
    app.dependency_overrides[get_current_user_id] = lambda: LOCAL_USER_ID
    yield mock_session
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user_id, None)


@pytest.fixture
def db_session() -> Generator:
    """Live DB session for @pytest.mark.db integration tests.

    Each test creates unique rows (uuid4 IDs) so tests don't interfere.
    """
    from app.core.database import get_db
    db = next(get_db())
    try:
        yield db
    finally:
        db.close()
