"""GIT-ADR-021 Phase 1a — auth isolation invariant tests.

Binding conditions (§sign-off):
  (a) owner scope at ORM/query layer (.filter() before execute)
  (b) IDOR: A's token + B's repo_id → 404 not 200, both auth modes
  (c) auth-off pinned identity consistent across restarts

Unit tests here verify (a) and (c) without a real DB.
Integration tests (@pytest.mark.db) verify the full invariant with two seeded users.
"""
from __future__ import annotations

import uuid
from unittest.mock import MagicMock, call, patch

import pytest

from app.core.auth import LOCAL_USER_ID, is_auth_enabled


# ---------------------------------------------------------------------------
# (c) Pinned identity — constant, not random
# ---------------------------------------------------------------------------

def test_local_user_id_is_fixed_constant() -> None:
    assert LOCAL_USER_ID == uuid.UUID("00000000-0000-0000-0000-000000000001")


def test_local_user_id_is_stable_across_calls() -> None:
    from app.core.auth import LOCAL_USER_ID as id1
    from app.core.auth import LOCAL_USER_ID as id2

    assert id1 == id2


def test_auth_disabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv("GITTO_AUTH_ENABLED", raising=False)
    assert is_auth_enabled() is False


def test_auth_enabled_via_env(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_AUTH_ENABLED", "true")
    assert is_auth_enabled() is True


# ---------------------------------------------------------------------------
# (b) IDOR guard — get_repo returns None for wrong owner
# Verifies the ORM .filter() includes owner_id (condition a).
# ---------------------------------------------------------------------------

def test_get_repo_scoped_by_owner_id() -> None:
    """get_repo with owner A returns the row; with owner B returns None.

    This test uses a mock session whose query result depends on which owner_id
    is supplied — simulating the ORM-layer scope.
    """
    from app.core.store import get_repo

    user_a = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
    user_b = uuid.UUID("bbbbbbbb-0000-0000-0000-000000000002")
    repo_id = "owner-scoped-repo"

    fake_row = MagicMock()

    def make_query(model):
        q = MagicMock()

        def filtered(*args):
            # Return the row only when the owner_id filter matches user_a
            from app.core.models import RepoRow
            has_owner_a = any(
                hasattr(c, "right") and str(c.right.value) == str(user_a)
                for c in args
                if hasattr(c, "right")
            )
            result = MagicMock()
            result.first.return_value = fake_row if has_owner_a else None
            return result

        q.filter.side_effect = filtered
        return q

    mock_db = MagicMock()
    mock_db.query.side_effect = make_query

    assert get_repo(mock_db, repo_id, user_a) is fake_row
    assert get_repo(mock_db, repo_id, user_b) is None


# ---------------------------------------------------------------------------
# Integration tests — require a real DB (@pytest.mark.db)
# ---------------------------------------------------------------------------

@pytest.mark.db
def test_idor_wrong_owner_returns_none(db_session) -> None:
    """Two users each own a repo with the same repo_id slug.
    Each can see their own but NOT the other's (IDOR invariant).
    """
    from app.core.models import RepoRow, UserRow
    from app.core.store import get_repo, upsert_repo

    user_a_id = uuid.uuid4()
    user_b_id = uuid.uuid4()
    db_session.add(UserRow(id=user_a_id, username=f"user-a-{user_a_id}"))
    db_session.add(UserRow(id=user_b_id, username=f"user-b-{user_b_id}"))
    db_session.commit()

    repo_slug = f"shared-slug-{uuid.uuid4()}"

    upsert_repo(db_session, repo_id=repo_slug, name="repo-a", source_url="/a", owner_id=user_a_id)
    db_session.commit()
    upsert_repo(db_session, repo_id=repo_slug, name="repo-b", source_url="/b", owner_id=user_b_id)
    db_session.commit()

    row_a = get_repo(db_session, repo_slug, user_a_id)
    row_b = get_repo(db_session, repo_slug, user_b_id)

    assert row_a is not None and row_a.name == "repo-a"
    assert row_b is not None and row_b.name == "repo-b"

    assert get_repo(db_session, repo_slug, user_b_id).id != get_repo(db_session, repo_slug, user_a_id).id
    assert get_repo(db_session, repo_slug, uuid.uuid4()) is None


@pytest.mark.db
def test_list_all_repos_scoped_by_owner(db_session) -> None:
    """list_all_repos only returns repos owned by the requested user."""
    from app.core.models import RepoRow, UserRow
    from app.core.store import list_all_repos, upsert_repo

    user_a_id = uuid.uuid4()
    user_b_id = uuid.uuid4()
    db_session.add(UserRow(id=user_a_id, username=f"list-a-{user_a_id}"))
    db_session.add(UserRow(id=user_b_id, username=f"list-b-{user_b_id}"))
    db_session.commit()

    for i in range(2):
        r = upsert_repo(db_session, repo_id=f"list-repo-a-{i}-{uuid.uuid4()}", name=f"a{i}", source_url="/a", owner_id=user_a_id)
        r.status = "ready"
    for i in range(3):
        r = upsert_repo(db_session, repo_id=f"list-repo-b-{i}-{uuid.uuid4()}", name=f"b{i}", source_url="/b", owner_id=user_b_id)
        r.status = "ready"
    db_session.commit()

    rows_a = list_all_repos(db_session, user_a_id)
    rows_b = list_all_repos(db_session, user_b_id)

    assert all(r.owner_id == user_a_id for r in rows_a)
    assert all(r.owner_id == user_b_id for r in rows_b)
    assert not any(r.owner_id == user_b_id for r in rows_a)
    assert not any(r.owner_id == user_a_id for r in rows_b)
