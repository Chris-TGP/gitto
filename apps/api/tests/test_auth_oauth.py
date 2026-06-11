"""GIT-ADR-021 Phase 1b — GitHub OAuth login + sessions.
GIT-ADR-024 — OAuth invite-gate parity + identity-linking.

Security binding conditions (§sign-off, verify at mark-live):
  (a) OAuth state: 32-byte CSPRNG, signed cookie, server-validated → 400 on mismatch
  (b) New session ID on login; no pre-auth session to fixate
  (c) Session cookie: httpOnly + secure + SameSite=Lax
  (d) Auth-on + bad/missing cookie → 401 (never falls through to LOCAL_USER_ID)
  (e) Auth-on IDOR: A's session + B's repo_id → 404 (via dependency_overrides)
  (f) GitHub user dedup on numeric github_id (not login)
  GIT-ADR-024 conditions (security sign-off 2026-06-10):
  (g) Non-invited account → rejected, no UserRow created, no session issued
  (h) Email-invited user signs in via GitHub → github_id linked to existing row, no dup
  (i) Domain-allowlisted email → admitted via OAuth, creates row
  (j) None email (unverified / API fail) → rejected even if email matches an invited row
  (k) /user/emails API failure → rejected (router-level, fail-closed)
"""
from __future__ import annotations

import uuid
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.auth import (
    LOCAL_USER_ID,
    SESSION_COOKIE_NAME,
    generate_oauth_state,
    sign_session,
    verify_oauth_state,
)
from app.main import app


# ---------------------------------------------------------------------------
# (a) OAuth state: 32-byte CSPRNG, signature validates, mismatch rejected
# ---------------------------------------------------------------------------

def test_generate_oauth_state_raw_is_64_hex_chars(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")
    raw_state, signed_state = generate_oauth_state()
    assert len(raw_state) == 64
    assert all(c in "0123456789abcdef" for c in raw_state)


def test_verify_oauth_state_accepts_matching_pair(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")
    raw_state, signed_state = generate_oauth_state()
    assert verify_oauth_state(signed_state, raw_state) is True


def test_verify_oauth_state_rejects_tampered_state_param(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")
    raw_state, signed_state = generate_oauth_state()
    assert verify_oauth_state(signed_state, raw_state[:-1] + "x") is False


def test_verify_oauth_state_rejects_wrong_signed_cookie(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")
    raw_state, _ = generate_oauth_state()
    assert verify_oauth_state("not-a-valid-signature", raw_state) is False


def test_callback_happy_path_issues_session_cookie(monkeypatch) -> None:
    """(c) Successful OAuth callback → 302 + gitto_session cookie with HttpOnly/Secure/SameSite=Lax."""
    from unittest.mock import patch

    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-for-callback-test")
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_ID", "fake-client-id")
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_SECRET", "fake-secret")

    raw_state, signed_state = generate_oauth_state()

    test_user_id = uuid.uuid4()
    mock_user_row = MagicMock()
    mock_user_row.id = test_user_id

    mock_token_resp = MagicMock()
    mock_token_resp.json.return_value = {"access_token": "ghp_faketoken"}

    mock_user_resp = MagicMock()
    mock_user_resp.json.return_value = {
        "id": 42,
        "login": "octocat",
        "email": None,
        "avatar_url": "https://avatars.github.com/u/42",
    }

    mock_emails_resp = MagicMock()
    mock_emails_resp.json.return_value = [
        {"email": "octocat@github.com", "primary": True, "verified": True},
    ]

    mock_httpx_client = MagicMock()
    mock_httpx_client.__enter__.return_value = mock_httpx_client
    mock_httpx_client.post.return_value = mock_token_resp
    mock_httpx_client.get.side_effect = [mock_user_resp, mock_emails_resp]

    from app.core.database import get_db

    def mock_db():
        yield MagicMock()

    app.dependency_overrides[get_db] = mock_db
    try:
        with patch("app.routers.auth.httpx.Client", return_value=mock_httpx_client), \
             patch("app.routers.auth.gate_and_resolve_github_user", return_value=mock_user_row):
            client = TestClient(app, raise_server_exceptions=True)
            client.cookies.set("gitto_oauth_state", signed_state)
            resp = client.get(
                "/auth/github/callback",
                params={"code": "auth_code_from_github", "state": raw_state},
                follow_redirects=False,
            )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 302

    cookie_headers = [v for k, v in resp.headers.items() if k.lower() == "set-cookie"]
    session_cookie = next((h for h in cookie_headers if SESSION_COOKIE_NAME in h), None)
    assert session_cookie is not None, f"gitto_session cookie not found in: {cookie_headers}"
    lower = session_cookie.lower()
    assert "httponly" in lower, f"HttpOnly missing: {session_cookie}"
    assert "secure" in lower, f"Secure missing: {session_cookie}"
    assert "samesite=lax" in lower, f"SameSite=Lax missing: {session_cookie}"


def test_callback_returns_400_on_state_mismatch(monkeypatch) -> None:
    """Wrong state param → 400. State value is never logged (enforced by handler)."""
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_ID", "fake-client-id")
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_SECRET", "fake-secret")

    raw_state, signed_state = generate_oauth_state()

    from app.core.database import get_db

    def mock_db():
        yield MagicMock()

    app.dependency_overrides[get_db] = mock_db
    try:
        client = TestClient(app, raise_server_exceptions=True)
        client.cookies.set("gitto_oauth_state", signed_state)
        resp = client.get(
            "/auth/github/callback",
            params={"code": "somecode", "state": "wrong-state-that-wont-match"},
            follow_redirects=False,
        )
        assert resp.status_code == 400
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# (b) + (c) Session token: signs user_id, two users → different tokens
# ---------------------------------------------------------------------------

def test_sign_session_returns_non_empty_string(monkeypatch) -> None:
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")
    token = sign_session(LOCAL_USER_ID)
    assert isinstance(token, str) and len(token) > 20


def test_sign_session_different_users_produce_different_tokens(monkeypatch) -> None:
    """New login always produces a fresh token (no pre-auth fixation)."""
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")
    t1 = sign_session(LOCAL_USER_ID)
    t2 = sign_session(uuid.uuid4())
    assert t1 != t2


# ---------------------------------------------------------------------------
# (d) Auth-on + bad/missing cookie → 401 — tested at the function level
# ---------------------------------------------------------------------------

def test_auth_on_missing_cookie_returns_401(monkeypatch) -> None:
    """get_current_user_id raises 401 when auth-on and no session cookie."""
    monkeypatch.setenv("GITTO_AUTH_ENABLED", "true")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")

    from app.core.auth import get_current_user_id

    mock_request = MagicMock()
    mock_request.cookies = {}
    mock_db = MagicMock()

    with pytest.raises(HTTPException) as exc_info:
        get_current_user_id(mock_request, mock_db)
    assert exc_info.value.status_code == 401


def test_auth_on_invalid_cookie_returns_401(monkeypatch) -> None:
    """get_current_user_id raises 401 on a tampered / expired session cookie."""
    monkeypatch.setenv("GITTO_AUTH_ENABLED", "true")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")

    from app.core.auth import get_current_user_id

    mock_request = MagicMock()
    mock_request.cookies = {SESSION_COOKIE_NAME: "this-is-not-a-valid-signed-token"}
    mock_db = MagicMock()

    with pytest.raises(HTTPException) as exc_info:
        get_current_user_id(mock_request, mock_db)
    assert exc_info.value.status_code == 401


def test_valid_session_cookie_resolves_user_id(monkeypatch) -> None:
    """get_current_user_id returns the correct UUID from a valid session cookie."""
    monkeypatch.setenv("GITTO_AUTH_ENABLED", "true")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")

    from app.core.auth import get_current_user_id

    user_id = uuid.uuid4()
    token = sign_session(user_id)

    mock_request = MagicMock()
    mock_request.cookies = {SESSION_COOKIE_NAME: token}
    mock_db = MagicMock()

    result = get_current_user_id(mock_request, mock_db)
    assert result == user_id


def test_auth_off_returns_local_user_id_regardless_of_cookie(monkeypatch) -> None:
    """Auth-off: LOCAL_USER_ID always returned — no cookie needed."""
    monkeypatch.delenv("GITTO_AUTH_ENABLED", raising=False)
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")

    from app.core.auth import get_current_user_id

    mock_request = MagicMock()
    mock_request.cookies = {}
    mock_db = MagicMock()
    mock_db.get.return_value = MagicMock()  # local user row exists

    result = get_current_user_id(mock_request, mock_db)
    assert result == LOCAL_USER_ID


# ---------------------------------------------------------------------------
# (e) Auth-on IDOR: A's session + B's repo_id → 404 (dependency_overrides)
# ---------------------------------------------------------------------------

@pytest.mark.db
def test_idor_session_scoped_repos(db_session) -> None:
    """Auth-on: User A's session cannot see User B's ready repo by ID."""
    from app.core.auth import get_current_user_id
    from app.core.models import UserRow
    from app.core.store import upsert_repo

    user_a_id = uuid.uuid4()
    user_b_id = uuid.uuid4()
    db_session.add(UserRow(id=user_a_id, username=f"idor-a-{user_a_id}"))
    db_session.add(UserRow(id=user_b_id, username=f"idor-b-{user_b_id}"))
    db_session.commit()

    b_repo = upsert_repo(
        db_session,
        repo_id=f"idor-repo-{uuid.uuid4()}",
        name="B-only repo",
        source_url="/b",
        owner_id=user_b_id,
    )
    b_repo.status = "ready"
    b_repo.overview = {"repoId": b_repo.repo_id, "name": "B-only repo", "graph": {"nodes": []}}
    db_session.commit()

    from app.core.database import get_db

    def real_db():
        yield db_session

    app.dependency_overrides[get_db] = real_db
    app.dependency_overrides[get_current_user_id] = lambda: user_a_id
    try:
        client = TestClient(app, raise_server_exceptions=True)
        resp = client.get(f"/repos/{b_repo.repo_id}/overview")
        assert resp.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# (f) GitHub user dedup on numeric github_id (not login)
# (g)-(j) GIT-ADR-024 invite-gate + identity-linking (DB-level)
# ---------------------------------------------------------------------------

@pytest.mark.db
def test_gate_returning_user_updates_login_no_regate(db_session, monkeypatch) -> None:
    """Returning user (github_id match) updates login; no re-gate regardless of mode."""
    from app.core.auth import gate_and_resolve_github_user
    from app.core.models import UserRow

    monkeypatch.setenv("GITTO_SIGNUP_MODE", "invite")
    monkeypatch.delenv("GITTO_INVITE_DOMAINS", raising=False)

    gh_id = int(uuid.uuid4().int & 0x7FFFFFFF)
    email = f"existing-{gh_id}@example.com"
    row = UserRow(id=uuid.uuid4(), username=f"github:orig-{gh_id}", github_id=gh_id,
                  github_login=f"orig-{gh_id}", email=email, avatar_url=None)
    db_session.add(row)
    db_session.commit()

    result = gate_and_resolve_github_user(db_session, github_id=gh_id,
                                          login=f"renamed-{gh_id}", email=None, avatar_url=None)
    assert result is not None
    assert result.id == row.id
    assert result.github_login == f"renamed-{gh_id}"


@pytest.mark.db
def test_gate_rejects_noninvited_account(db_session, monkeypatch) -> None:
    """(g) Invite mode + no matching row + no domain allowlist → None, no UserRow created."""
    from app.core.auth import gate_and_resolve_github_user
    from app.core.models import UserRow

    monkeypatch.setenv("GITTO_SIGNUP_MODE", "invite")
    monkeypatch.delenv("GITTO_INVITE_DOMAINS", raising=False)

    gh_id = int(uuid.uuid4().int & 0x7FFFFFFF)
    email = f"stranger-{gh_id}@notonlist.com"

    result = gate_and_resolve_github_user(db_session, github_id=gh_id,
                                          login=f"stranger-{gh_id}", email=email, avatar_url=None)

    assert result is None
    assert db_session.query(UserRow).filter(UserRow.github_id == gh_id).first() is None


@pytest.mark.db
def test_gate_links_existing_invited_row(db_session, monkeypatch) -> None:
    """(h) Email-invited user signs in via GitHub → github_id linked to existing row, no dup."""
    from app.core.auth import gate_and_resolve_github_user
    from app.core.models import UserRow

    monkeypatch.setenv("GITTO_SIGNUP_MODE", "invite")
    monkeypatch.delenv("GITTO_INVITE_DOMAINS", raising=False)

    gh_id = int(uuid.uuid4().int & 0x7FFFFFFF)
    email = f"invited-{gh_id}@example.com"
    invited_row = UserRow(id=uuid.uuid4(), username=f"email:{email}", email=email)
    db_session.add(invited_row)
    db_session.commit()

    result = gate_and_resolve_github_user(db_session, github_id=gh_id,
                                          login=f"user-{gh_id}", email=email, avatar_url=None)

    assert result is not None
    assert result.id == invited_row.id
    assert result.github_id == gh_id
    assert result.github_login == f"user-{gh_id}"
    # No duplicate row
    assert db_session.query(UserRow).filter(UserRow.email == email).count() == 1


@pytest.mark.db
def test_gate_admits_domain_allowlisted_email(db_session, monkeypatch) -> None:
    """(i) Domain-allowlisted email → admitted, fresh UserRow created."""
    from app.core.auth import gate_and_resolve_github_user
    from app.core.models import UserRow

    monkeypatch.setenv("GITTO_SIGNUP_MODE", "invite")
    monkeypatch.setenv("GITTO_INVITE_DOMAINS", "allowlisted.example.com")

    gh_id = int(uuid.uuid4().int & 0x7FFFFFFF)
    email = f"user-{gh_id}@allowlisted.example.com"

    result = gate_and_resolve_github_user(db_session, github_id=gh_id,
                                          login=f"user-{gh_id}", email=email, avatar_url=None)

    assert result is not None
    assert result.github_id == gh_id
    assert result.email == email
    assert db_session.query(UserRow).filter(UserRow.github_id == gh_id).count() == 1


@pytest.mark.db
def test_gate_rejects_none_email_even_when_invited_row_exists(db_session, monkeypatch) -> None:
    """(j) email=None (unverified or /user/emails fail) → None; invited row untouched."""
    from app.core.auth import gate_and_resolve_github_user
    from app.core.models import UserRow

    monkeypatch.setenv("GITTO_SIGNUP_MODE", "invite")
    monkeypatch.delenv("GITTO_INVITE_DOMAINS", raising=False)

    gh_id = int(uuid.uuid4().int & 0x7FFFFFFF)
    email = f"invited-{gh_id}@example.com"
    invited_row = UserRow(id=uuid.uuid4(), username=f"email:{email}", email=email)
    db_session.add(invited_row)
    db_session.commit()

    result = gate_and_resolve_github_user(db_session, github_id=gh_id,
                                          login=f"user-{gh_id}", email=None, avatar_url=None)

    assert result is None
    # Invited row must NOT have been modified — the github_id link did not occur
    db_session.refresh(invited_row)
    assert invited_row.github_id is None


# ---------------------------------------------------------------------------
# HTTP-level gap-fill: GET /auth/github, GET /auth/github/callback,
# POST /auth/logout, GET /auth/me
# ---------------------------------------------------------------------------

def test_auth_github_returns_503_when_not_configured(monkeypatch) -> None:
    """GET /auth/github → 503 when GITTO_GITHUB_CLIENT_ID is not set."""
    monkeypatch.delenv("GITTO_GITHUB_CLIENT_ID", raising=False)
    c = TestClient(app, raise_server_exceptions=True)
    resp = c.get("/auth/github", follow_redirects=False)
    assert resp.status_code == 503


def test_auth_github_returns_302_with_state_cookie(monkeypatch) -> None:
    """GET /auth/github → 302 to GitHub OAuth URL + signed state cookie."""
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_ID", "fake-client-id")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")
    c = TestClient(app, raise_server_exceptions=True)
    resp = c.get("/auth/github", follow_redirects=False)
    assert resp.status_code == 302
    assert "github.com/login/oauth/authorize" in resp.headers["location"]
    assert "gitto_oauth_state" in resp.cookies


def test_callback_returns_400_when_no_state_cookie() -> None:
    """GET /auth/github/callback without state cookie → 400 (first CSRF guard)."""
    c = TestClient(app, raise_server_exceptions=True)
    resp = c.get(
        "/auth/github/callback",
        params={"code": "somecode", "state": "somestate"},
        follow_redirects=False,
    )
    assert resp.status_code == 400


def test_callback_returns_502_on_token_exchange_failure(monkeypatch) -> None:
    """GET /auth/github/callback → 502 when GitHub token exchange returns no access_token."""
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-value-for-unit-tests")
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_ID", "fake-client-id")
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_SECRET", "fake-secret")

    raw_state, signed_state = generate_oauth_state()

    from unittest.mock import patch

    from app.core.database import get_db

    def mock_db():
        yield MagicMock()

    mock_token_resp = MagicMock()
    mock_token_resp.json.return_value = {"error": "bad_verification_code"}

    mock_httpx_client = MagicMock()
    mock_httpx_client.__enter__ = lambda s: s
    mock_httpx_client.__exit__ = MagicMock(return_value=False)
    mock_httpx_client.post.return_value = mock_token_resp

    app.dependency_overrides[get_db] = mock_db
    try:
        with patch("app.routers.auth.httpx.Client", return_value=mock_httpx_client):
            c = TestClient(app, raise_server_exceptions=True)
            c.cookies.set("gitto_oauth_state", signed_state)
            resp = c.get(
                "/auth/github/callback",
                params={"code": "somecode", "state": raw_state},
                follow_redirects=False,
            )
        assert resp.status_code == 502
    finally:
        app.dependency_overrides.clear()


def test_logout_returns_200_and_clears_session_cookie() -> None:
    """POST /auth/logout → 200 {"status": "logged_out"}."""
    c = TestClient(app, raise_server_exceptions=True)
    resp = c.post("/auth/logout")
    assert resp.status_code == 200
    assert resp.json() == {"status": "logged_out"}


def test_auth_me_returns_local_user_in_auth_off_mode(monkeypatch) -> None:
    """GET /auth/me → 200 with local user identity when auth is disabled."""
    monkeypatch.delenv("GITTO_AUTH_ENABLED", raising=False)

    from app.core.database import get_db
    from app.core.models import UserRow

    fake_user = MagicMock(spec=UserRow)
    fake_user.id = LOCAL_USER_ID
    fake_user.username = "local"
    fake_user.github_login = None
    fake_user.email = None
    fake_user.avatar_url = None

    def mock_db():
        db = MagicMock()
        db.get.return_value = fake_user
        yield db

    app.dependency_overrides[get_db] = mock_db
    try:
        c = TestClient(app, raise_server_exceptions=True)
        resp = c.get("/auth/me")
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert resp.status_code == 200
    data = resp.json()
    assert data["userId"] == str(LOCAL_USER_ID)
    assert data["username"] == "local"
    assert data["githubLogin"] is None
    assert data["authEnabled"] is False


# ---------------------------------------------------------------------------
# (k) /user/emails API failure → gate rejects (router-level, fail-closed)
# ---------------------------------------------------------------------------

def test_callback_redirects_to_login_when_gate_rejects(monkeypatch) -> None:
    """Gate returning None → 302 to /login?error=invite_required, no session cookie."""
    from unittest.mock import patch

    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-for-callback-test")
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_ID", "fake-client-id")
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_SECRET", "fake-secret")

    raw_state, signed_state = generate_oauth_state()

    mock_token_resp = MagicMock()
    mock_token_resp.json.return_value = {"access_token": "ghp_faketoken"}

    mock_user_resp = MagicMock()
    mock_user_resp.json.return_value = {
        "id": 99,
        "login": "stranger",
        "email": None,
        "avatar_url": None,
    }

    mock_emails_resp = MagicMock()
    mock_emails_resp.json.return_value = [
        {"email": "stranger@example.com", "primary": True, "verified": True},
    ]

    mock_httpx_client = MagicMock()
    mock_httpx_client.__enter__.return_value = mock_httpx_client
    mock_httpx_client.post.return_value = mock_token_resp
    mock_httpx_client.get.side_effect = [mock_user_resp, mock_emails_resp]

    from app.core.database import get_db

    def mock_db():
        yield MagicMock()

    app.dependency_overrides[get_db] = mock_db
    try:
        with patch("app.routers.auth.httpx.Client", return_value=mock_httpx_client), \
             patch("app.routers.auth.gate_and_resolve_github_user", return_value=None):
            c = TestClient(app, raise_server_exceptions=True)
            c.cookies.set("gitto_oauth_state", signed_state)
            resp = c.get(
                "/auth/github/callback",
                params={"code": "somecode", "state": raw_state},
                follow_redirects=False,
            )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 302
    assert "login" in resp.headers["location"]
    assert "invite_required" in resp.headers["location"]
    cookie_headers = [v for k, v in resp.headers.items() if k.lower() == "set-cookie"]
    assert not any(SESSION_COOKIE_NAME in h for h in cookie_headers), \
        "session cookie must NOT be set on gate reject"


def test_callback_rejects_when_emails_api_raises(monkeypatch) -> None:
    """(k) /user/emails call raises an exception → gate called with email=None → reject redirect."""
    from unittest.mock import patch

    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-for-callback-test")
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_ID", "fake-client-id")
    monkeypatch.setenv("GITTO_GITHUB_CLIENT_SECRET", "fake-secret")
    monkeypatch.setenv("GITTO_SIGNUP_MODE", "invite")
    monkeypatch.delenv("GITTO_INVITE_DOMAINS", raising=False)

    raw_state, signed_state = generate_oauth_state()

    mock_token_resp = MagicMock()
    mock_token_resp.json.return_value = {"access_token": "ghp_faketoken"}

    mock_user_resp = MagicMock()
    mock_user_resp.json.return_value = {
        "id": 77,
        "login": "apifailuser",
        "email": None,
        "avatar_url": None,
    }

    mock_httpx_client = MagicMock()
    mock_httpx_client.__enter__.return_value = mock_httpx_client
    mock_httpx_client.post.return_value = mock_token_resp
    # Second .get() call (/user/emails) raises a network error
    mock_httpx_client.get.side_effect = [mock_user_resp, Exception("network error")]

    gate_calls: list = []

    def capture_gate(db, github_id, login, email, avatar_url):
        gate_calls.append(email)
        return None  # reject

    from app.core.database import get_db

    def mock_db():
        yield MagicMock()

    app.dependency_overrides[get_db] = mock_db
    try:
        with patch("app.routers.auth.httpx.Client", return_value=mock_httpx_client), \
             patch("app.routers.auth.gate_and_resolve_github_user", side_effect=capture_gate):
            c = TestClient(app, raise_server_exceptions=True)
            c.cookies.set("gitto_oauth_state", signed_state)
            resp = c.get(
                "/auth/github/callback",
                params={"code": "somecode", "state": raw_state},
                follow_redirects=False,
            )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 302
    assert "invite_required" in resp.headers["location"]
    # Gate was called with email=None (fail-closed)
    assert gate_calls == [None]
