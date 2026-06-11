"""GIT-ADR-021 Phase 1c — magic-link email sign-in.

Security binding conditions (§sign-off, verify at mark-live):
  (a) Token 32B CSPRNG; SHA-256 hash stored in DB — raw token never persisted
  (b) Single-use atomicity: second use of a token → 400 (DB test)
  (c) TTL hard-reject: expired token → 400 (DB test)
  (d) Rate-limit: ≥3 requests/hr/email → 200 but no email sent (no confirm/deny)
  (e) Anti-enumeration: unknown email in invite mode → same 200 as known email
  (f) Invite default: unknown email creates no user (GITTO_SIGNUP_MODE=invite)
  (g) SMTP not configured → 503 (operator error, not silent failure)
  (h) Session cookie: httpOnly + secure + SameSite=Lax on callback
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.auth import (
    MAGIC_LINK_RATE_LIMIT_MAX,
    MAGIC_LINK_TTL,
    SESSION_COOKIE_NAME,
    create_magic_link_token,
    find_or_create_magic_link_user,
    is_email_domain_allowed,
    is_magic_link_rate_limited,
    verify_and_consume_magic_link_token,
)
from app.main import app

_NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# (a) Token 32B CSPRNG; SHA-256 hash stored — raw token never in DB
# ---------------------------------------------------------------------------

def test_create_token_stores_sha256_hash_not_raw_token() -> None:
    """DB must contain the SHA-256 hash of the raw bytes, never the raw hex string."""
    mock_db = MagicMock()
    added_rows: list = []
    mock_db.add.side_effect = added_rows.append

    raw_hex = create_magic_link_token(mock_db, "user@test.com", _NOW)

    assert len(added_rows) == 1
    row = added_rows[0]
    raw_bytes = bytes.fromhex(raw_hex)
    assert len(raw_bytes) == 32, "token must be 32 bytes (256-bit CSPRNG)"
    expected_hash = hashlib.sha256(raw_bytes).hexdigest()
    assert row.token_hash == expected_hash, "DB must store SHA-256 hash"
    assert row.token_hash != raw_hex, "raw token must NOT be stored in DB"


def test_create_token_sets_correct_expiry() -> None:
    mock_db = MagicMock()
    added_rows: list = []
    mock_db.add.side_effect = added_rows.append

    create_magic_link_token(mock_db, "user@test.com", _NOW)

    row = added_rows[0]
    expected_expiry = _NOW + timedelta(seconds=MAGIC_LINK_TTL)
    assert row.expires_at == expected_expiry


def test_verify_and_consume_returns_none_on_invalid_hex() -> None:
    mock_db = MagicMock()
    result = verify_and_consume_magic_link_token(mock_db, "not-valid-hex!!!", _NOW)
    assert result is None


def test_verify_and_consume_returns_none_when_query_returns_nothing() -> None:
    """No matching token (expired/used/not-found) → None without raising."""
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.with_for_update.return_value.first.return_value = None
    import secrets
    raw_hex = secrets.token_bytes(32).hex()
    result = verify_and_consume_magic_link_token(mock_db, raw_hex, _NOW)
    assert result is None


def test_verify_and_consume_marks_used_and_returns_row() -> None:
    """Valid token → used_at set, flush called, row returned."""
    mock_db = MagicMock()
    import secrets
    raw = secrets.token_bytes(32)
    raw_hex = raw.hex()
    token_hash = hashlib.sha256(raw).hexdigest()

    mock_row = MagicMock()
    mock_row.token_hash = token_hash
    mock_row.used_at = None
    mock_db.query.return_value.filter.return_value.with_for_update.return_value.first.return_value = mock_row

    result = verify_and_consume_magic_link_token(mock_db, raw_hex, _NOW)

    assert result is mock_row
    assert mock_row.used_at == _NOW
    mock_db.flush.assert_called_once()


# ---------------------------------------------------------------------------
# (d) Rate limiting — no confirm/deny, just suppress sending
# ---------------------------------------------------------------------------

def test_rate_limit_not_triggered_under_limit() -> None:
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.count.return_value = MAGIC_LINK_RATE_LIMIT_MAX - 1
    assert not is_magic_link_rate_limited(mock_db, "user@test.com", _NOW)


def test_rate_limit_triggered_at_limit() -> None:
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.count.return_value = MAGIC_LINK_RATE_LIMIT_MAX
    assert is_magic_link_rate_limited(mock_db, "user@test.com", _NOW)


def test_rate_limit_triggered_over_limit() -> None:
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.count.return_value = MAGIC_LINK_RATE_LIMIT_MAX + 5
    assert is_magic_link_rate_limited(mock_db, "user@test.com", _NOW)


# ---------------------------------------------------------------------------
# (e)/(f) Anti-enumeration + invite default
# ---------------------------------------------------------------------------

def test_invite_mode_unknown_email_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """Invite mode: unknown email → None; db.add must NOT be called."""
    monkeypatch.setenv("GITTO_SIGNUP_MODE", "invite")
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = None

    result = find_or_create_magic_link_user(mock_db, "unknown@test.com")

    assert result is None
    mock_db.add.assert_not_called()


def test_open_mode_unknown_email_creates_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """Open mode: unknown email → new UserRow added with correct username."""
    monkeypatch.setenv("GITTO_SIGNUP_MODE", "open")
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = None
    added_rows: list = []
    mock_db.add.side_effect = added_rows.append

    result = find_or_create_magic_link_user(mock_db, "new@test.com")

    assert result is not None
    assert len(added_rows) == 1
    assert added_rows[0].email == "new@test.com"
    assert added_rows[0].username == "email:new@test.com"


def test_known_email_returned_in_invite_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITTO_SIGNUP_MODE", "invite")
    mock_db = MagicMock()
    mock_user = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = mock_user

    result = find_or_create_magic_link_user(mock_db, "known@test.com")

    assert result is mock_user
    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------
# Domain allowlist (GITTO_INVITE_DOMAINS) — auto-admit whole domains
# ---------------------------------------------------------------------------

def test_invite_mode_allowlisted_domain_creates_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """Invite mode + allowlisted domain: unknown email → auto-admitted (new user)."""
    monkeypatch.setenv("GITTO_SIGNUP_MODE", "invite")
    monkeypatch.setenv("GITTO_INVITE_DOMAINS", "good-people.co.uk,newpage.io")
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = None
    added: list = []
    mock_db.add.side_effect = added.append

    result = find_or_create_magic_link_user(mock_db, "alice@good-people.co.uk")

    assert result is not None
    assert len(added) == 1
    assert added[0].email == "alice@good-people.co.uk"


def test_invite_mode_non_allowlisted_domain_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """Invite mode + allowlist set: a non-listed domain is still rejected."""
    monkeypatch.setenv("GITTO_SIGNUP_MODE", "invite")
    monkeypatch.setenv("GITTO_INVITE_DOMAINS", "good-people.co.uk")
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = None

    result = find_or_create_magic_link_user(mock_db, "stranger@other.com")

    assert result is None
    mock_db.add.assert_not_called()


def test_domain_allowlist_exact_match_no_bypass(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exact domain match only — case-insensitive, no prefix/suffix bypass."""
    monkeypatch.setenv("GITTO_INVITE_DOMAINS", "good-people.co.uk")
    assert is_email_domain_allowed("a@good-people.co.uk") is True
    assert is_email_domain_allowed("A@Good-People.CO.UK") is True
    assert is_email_domain_allowed("a@evilgood-people.co.uk") is False
    assert is_email_domain_allowed("a@good-people.co.uk.attacker.com") is False
    assert is_email_domain_allowed("noatsign") is False


# ---------------------------------------------------------------------------
# (g) SMTP not configured → 503
# ---------------------------------------------------------------------------

def test_request_503_when_smtp_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """POST /auth/magic-link → 503 when GITTO_SMTP_HOST is not set."""
    monkeypatch.delenv("GITTO_SMTP_HOST", raising=False)
    client = TestClient(app)
    resp = client.post("/auth/magic-link", json={"email": "user@test.com"})
    assert resp.status_code == 503


# ---------------------------------------------------------------------------
# (e) Anti-enumeration — endpoint returns same 200 for known and unknown emails
# ---------------------------------------------------------------------------

def test_request_200_for_known_email(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITTO_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")

    mock_user = MagicMock()
    mock_user.id = uuid.uuid4()

    with (
        patch("app.routers.auth.is_magic_link_rate_limited", return_value=False),
        patch("app.routers.auth.find_or_create_magic_link_user", return_value=mock_user),
        patch("app.routers.auth.create_magic_link_token", return_value="ab" * 32),
        patch("app.routers.auth.send_magic_link_email") as mock_send,
    ):
        resp = TestClient(app).post("/auth/magic-link", json={"email": "known@test.com"})

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    mock_send.assert_called_once()


def test_request_503_when_email_send_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """SMTP send raises → 503 (not silent 200)."""
    monkeypatch.setenv("GITTO_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")

    mock_user = MagicMock()
    mock_user.id = uuid.uuid4()

    with (
        patch("app.routers.auth.is_magic_link_rate_limited", return_value=False),
        patch("app.routers.auth.find_or_create_magic_link_user", return_value=mock_user),
        patch("app.routers.auth.create_magic_link_token", return_value="ab" * 32),
        patch("app.routers.auth.send_magic_link_email", side_effect=OSError("SMTP refused")),
    ):
        resp = TestClient(app).post("/auth/magic-link", json={"email": "user@test.com"})

    assert resp.status_code == 503


def test_request_422_on_invalid_email_format(monkeypatch: pytest.MonkeyPatch) -> None:
    """Malformed email address → 422 validation error before any DB work."""
    monkeypatch.setenv("GITTO_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")

    resp = TestClient(app).post("/auth/magic-link", json={"email": "not-an-email"})

    assert resp.status_code == 422


def test_request_200_for_unknown_email_invite_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unknown email in invite mode → 200, no email sent (anti-enumeration)."""
    monkeypatch.setenv("GITTO_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")

    with (
        patch("app.routers.auth.is_magic_link_rate_limited", return_value=False),
        patch("app.routers.auth.find_or_create_magic_link_user", return_value=None),
        patch("app.routers.auth.send_magic_link_email") as mock_send,
    ):
        resp = TestClient(app).post("/auth/magic-link", json={"email": "unknown@test.com"})

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    mock_send.assert_not_called()


def test_request_200_when_rate_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rate-limited request → 200 (no confirm/deny), no email sent."""
    monkeypatch.setenv("GITTO_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")

    with (
        patch("app.routers.auth.is_magic_link_rate_limited", return_value=True),
        patch("app.routers.auth.send_magic_link_email") as mock_send,
    ):
        resp = TestClient(app).post("/auth/magic-link", json={"email": "user@test.com"})

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    mock_send.assert_not_called()


# ---------------------------------------------------------------------------
# Callback — invalid token → 400
# ---------------------------------------------------------------------------

def test_callback_400_on_invalid_token() -> None:
    with patch("app.routers.auth.verify_and_consume_magic_link_token", return_value=None):
        resp = TestClient(app).get("/auth/magic-link/callback", params={"token": "deadbeef"})
    assert resp.status_code == 400


def test_callback_403_when_user_not_found() -> None:
    """Token valid but email maps to no user (defensive guard) → 403."""
    from app.core.database import get_db

    mock_token_row = MagicMock()
    mock_token_row.email = "orphan@test.com"

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.routers.auth.verify_and_consume_magic_link_token", return_value=mock_token_row),
            patch("app.routers.auth.find_user_by_email", return_value=None),
        ):
            resp = TestClient(app).get("/auth/magic-link/callback", params={"token": "abc" * 20})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# (h) Session cookie security attributes on callback happy path
# ---------------------------------------------------------------------------

def test_callback_happy_path_issues_session_cookie_with_security_attrs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(h) Successful callback → 302 + gitto_session cookie with HttpOnly/Secure/SameSite=Lax."""
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret-for-callback-test")

    test_user_id = uuid.uuid4()
    mock_user = MagicMock()
    mock_user.id = test_user_id
    mock_token_row = MagicMock()
    mock_token_row.email = "user@test.com"

    from app.core.database import get_db

    def mock_get_db():
        yield MagicMock()

    app.dependency_overrides[get_db] = mock_get_db
    try:
        with (
            patch("app.routers.auth.verify_and_consume_magic_link_token", return_value=mock_token_row),
            patch("app.routers.auth.find_user_by_email", return_value=mock_user),
        ):
            client = TestClient(app, raise_server_exceptions=True)
            resp = client.get(
                "/auth/magic-link/callback",
                params={"token": "ab" * 32},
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


# ---------------------------------------------------------------------------
# DB integration tests (single-use atomicity + TTL hard-reject)
# ---------------------------------------------------------------------------

@pytest.mark.db
def test_callback_400_on_expired_token_db(db_session) -> None:
    """(c) DB: expired magic-link token must be rejected."""
    from app.core.auth import create_magic_link_token, verify_and_consume_magic_link_token

    now = datetime.now(UTC)
    # Create token as if it was issued MAGIC_LINK_TTL + 60s ago → already expired
    past = now - timedelta(seconds=MAGIC_LINK_TTL + 60)
    raw_hex = create_magic_link_token(db_session, "expiry@test.com", past)

    result = verify_and_consume_magic_link_token(db_session, raw_hex, now)
    assert result is None, "Expired token must not be accepted"


@pytest.mark.db
def test_callback_400_on_already_used_token_db(db_session) -> None:
    """(b) DB: single-use — second call for same token returns None."""
    from app.core.auth import create_magic_link_token, verify_and_consume_magic_link_token

    now = datetime.now(UTC)
    raw_hex = create_magic_link_token(db_session, "singleuse@test.com", now)

    row1 = verify_and_consume_magic_link_token(db_session, raw_hex, now)
    assert row1 is not None, "First use must succeed"
    db_session.commit()  # commit used_at

    row2 = verify_and_consume_magic_link_token(db_session, raw_hex, now)
    assert row2 is None, "Second use must be rejected (single-use atomicity)"
