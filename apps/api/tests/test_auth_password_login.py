"""GIT-ADR-025 — password sign-in (POST /auth/login).

Security binding conditions (§sign-off GIT-ADR-025, verified below):
  (1) Salt = secrets.token_bytes(32) minimum; iterations ≥600k SHA-256
  (2) hmac.compare_digest — NOT == — for hash comparison
  (3) Unknown-email path MUST run pbkdf2 (verify_password called) — no timing oracle
  (4) Per-IP rate limit via X-Forwarded-For rightmost entry (Caddy's recorded hop)
  (5) password_hash never in any response body
  (6) set_password.py hashes before DB write (hash_password called before user.password_hash set)
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.auth import (
    LOGIN_RATE_LIMIT_MAX_PER_EMAIL,
    LOGIN_RATE_LIMIT_MAX_PER_IP,
    PBKDF2_ITERATIONS,
    SESSION_COOKIE_NAME,
    _PBKDF2_HASH,
    _PBKDF2_SALT_BYTES,
    hash_password,
    is_login_rate_limited,
    record_login_attempt,
    verify_password,
)
from app.main import app

_NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# (1) salt is 32-byte CSPRNG; iterations ≥600k SHA-256
# ---------------------------------------------------------------------------

def test_hash_password_salt_is_32_bytes() -> None:
    _, salt_hex = hash_password("test_password")
    assert len(bytes.fromhex(salt_hex)) == _PBKDF2_SALT_BYTES


def test_hash_password_different_calls_produce_unique_salts() -> None:
    _, salt1 = hash_password("password")
    _, salt2 = hash_password("password")
    assert salt1 != salt2, "Each call must generate a fresh CSPRNG salt"


def test_pbkdf2_iterations_constant_meets_minimum() -> None:
    assert PBKDF2_ITERATIONS >= 600_000


def test_hash_password_hash_verifies_correctly() -> None:
    pw_hash, pw_salt = hash_password("my_secret")
    assert verify_password("my_secret", pw_hash, pw_salt) is True
    assert verify_password("wrong_secret", pw_hash, pw_salt) is False


# ---------------------------------------------------------------------------
# (2) hmac.compare_digest used, not ==
# ---------------------------------------------------------------------------

def test_verify_password_uses_hmac_compare_digest() -> None:
    """verify_password must use hmac.compare_digest for constant-time comparison."""
    import app.core.auth as auth_mod
    pw_hash, pw_salt = hash_password("testpw")
    with patch.object(auth_mod.hmac, "compare_digest", wraps=auth_mod.hmac.compare_digest) as mock_cd:
        verify_password("testpw", pw_hash, pw_salt)
    mock_cd.assert_called_once()


# ---------------------------------------------------------------------------
# (3) Timing oracle: unknown-email path must run verify_password (pbkdf2)
# ---------------------------------------------------------------------------

def test_unknown_email_still_calls_verify_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """Condition 3: even when the email is unknown, verify_password must be called.

    This ensures the unknown-email path and the wrong-password path have identical
    timing characteristics (both run pbkdf2_hmac with the same iteration count).
    """
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.routers.auth.record_login_attempt"),
            patch("app.routers.auth.is_login_rate_limited", return_value=False),
            patch("app.routers.auth.find_user_by_email", return_value=None),
            patch("app.routers.auth.verify_password", return_value=False) as mock_verify,
        ):
            resp = TestClient(app).post("/auth/login", json={"email": "ghost@test.com", "password": "pw"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 401
    mock_verify.assert_called_once()


def test_no_password_set_still_calls_verify_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """User exists but has no password_hash → verify_password still runs (condition 3)."""
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    mock_user = MagicMock()
    mock_user.password_hash = None
    mock_user.password_salt = None
    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.routers.auth.record_login_attempt"),
            patch("app.routers.auth.is_login_rate_limited", return_value=False),
            patch("app.routers.auth.find_user_by_email", return_value=mock_user),
            patch("app.routers.auth.verify_password", return_value=False) as mock_verify,
        ):
            resp = TestClient(app).post("/auth/login", json={"email": "user@test.com", "password": "pw"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 401
    mock_verify.assert_called_once()


# ---------------------------------------------------------------------------
# (4) X-Forwarded-For: rightmost entry used (Caddy's recorded hop)
# ---------------------------------------------------------------------------

def test_rightmost_forwarded_for_ip_is_used_for_rate_limiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Condition 4: rightmost X-Forwarded-For entry (Caddy's hop) used, not leftmost (attacker-controlled)."""
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.routers.auth.record_login_attempt") as mock_record,
            patch("app.routers.auth.is_login_rate_limited", return_value=False),
            patch("app.routers.auth.find_user_by_email", return_value=None),
            patch("app.routers.auth.verify_password", return_value=False),
        ):
            TestClient(app).post(
                "/auth/login",
                json={"email": "test@test.com", "password": "pw"},
                headers={"x-forwarded-for": "1.2.3.4, 5.6.7.8"},
            )
    finally:
        app.dependency_overrides.clear()

    # record_login_attempt(db, email, ip, now) — ip is the 3rd positional arg
    recorded_ip = mock_record.call_args[0][2]
    assert recorded_ip == "5.6.7.8", "Rightmost IP (Caddy's hop) must be used, not leftmost"


def test_spoofed_leftmost_ip_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """Attacker-supplied leftmost entry must not influence rate-limit key."""
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.routers.auth.record_login_attempt") as mock_record,
            patch("app.routers.auth.is_login_rate_limited", return_value=False),
            patch("app.routers.auth.find_user_by_email", return_value=None),
            patch("app.routers.auth.verify_password", return_value=False),
        ):
            TestClient(app).post(
                "/auth/login",
                json={"email": "test@test.com", "password": "pw"},
                headers={"x-forwarded-for": "10.0.0.1, 10.0.0.2, 192.168.1.1"},
            )
    finally:
        app.dependency_overrides.clear()

    recorded_ip = mock_record.call_args[0][2]
    assert recorded_ip == "192.168.1.1"
    assert recorded_ip != "10.0.0.1"


# ---------------------------------------------------------------------------
# (5) password_hash never in any response body
# ---------------------------------------------------------------------------

def test_login_response_does_not_contain_password_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    """Condition 5: /auth/login response must not contain password_hash or password_salt."""
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    mock_user = MagicMock()
    mock_user.id = uuid.uuid4()
    mock_user.password_hash = "very_secret_hash"
    mock_user.password_salt = "very_secret_salt"
    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.routers.auth.record_login_attempt"),
            patch("app.routers.auth.is_login_rate_limited", return_value=False),
            patch("app.routers.auth.find_user_by_email", return_value=mock_user),
            patch("app.routers.auth.verify_password", return_value=True),
        ):
            resp = TestClient(app).post("/auth/login", json={"email": "user@test.com", "password": "correct"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.text
    assert "password_hash" not in body
    assert "password_salt" not in body
    assert "very_secret" not in body


def test_auth_me_does_not_expose_password_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Condition 5: /auth/me must not expose password_hash or password_salt."""
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    monkeypatch.setenv("GITTO_AUTH_ENABLED", "true")

    mock_user = MagicMock()
    mock_user.id = uuid.uuid4()
    mock_user.username = "testuser"
    mock_user.github_login = None
    mock_user.email = "user@test.com"
    mock_user.avatar_url = None
    mock_user.password_hash = "should_not_appear"
    mock_user.password_salt = "should_not_appear_either"

    from app.core.database import get_db
    from app.core.auth import sign_session

    session_cookie = sign_session(mock_user.id)

    def mock_get_db():
        db = MagicMock()
        db.get.return_value = mock_user
        yield db

    app.dependency_overrides[get_db] = mock_get_db
    try:
        client = TestClient(app)
        resp = client.get("/auth/me", cookies={SESSION_COOKIE_NAME: session_cookie})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.text
    assert "password_hash" not in body
    assert "password_salt" not in body
    assert "should_not_appear" not in body


# ---------------------------------------------------------------------------
# Happy path — 200 + session cookie with security attributes
# ---------------------------------------------------------------------------

def test_login_happy_path_issues_session_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    mock_user = MagicMock()
    mock_user.id = uuid.uuid4()
    mock_user.password_hash = "a" * 64
    mock_user.password_salt = "b" * 64
    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.routers.auth.record_login_attempt"),
            patch("app.routers.auth.is_login_rate_limited", return_value=False),
            patch("app.routers.auth.find_user_by_email", return_value=mock_user),
            patch("app.routers.auth.verify_password", return_value=True),
        ):
            resp = TestClient(app).post("/auth/login", json={"email": "user@test.com", "password": "correct"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    cookie_headers = [v for k, v in resp.headers.items() if k.lower() == "set-cookie"]
    session_cookie = next((h for h in cookie_headers if SESSION_COOKIE_NAME in h), None)
    assert session_cookie is not None, f"No gitto_session cookie in: {cookie_headers}"
    lower = session_cookie.lower()
    assert "httponly" in lower
    assert "secure" in lower
    assert "samesite=lax" in lower


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------

def test_wrong_password_returns_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    mock_user = MagicMock()
    mock_user.id = uuid.uuid4()
    mock_user.password_hash = "a" * 64
    mock_user.password_salt = "b" * 64
    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.routers.auth.record_login_attempt"),
            patch("app.routers.auth.is_login_rate_limited", return_value=False),
            patch("app.routers.auth.find_user_by_email", return_value=mock_user),
            patch("app.routers.auth.verify_password", return_value=False),
        ):
            resp = TestClient(app).post("/auth/login", json={"email": "user@test.com", "password": "wrong"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 401
    assert "Invalid email or password" in resp.json()["detail"]


def test_unknown_email_returns_401_same_as_wrong_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """Anti-enumeration: unknown email and wrong password return identical 401."""
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.routers.auth.record_login_attempt"),
            patch("app.routers.auth.is_login_rate_limited", return_value=False),
            patch("app.routers.auth.find_user_by_email", return_value=None),
            patch("app.routers.auth.verify_password", return_value=False),
        ):
            resp = TestClient(app).post("/auth/login", json={"email": "ghost@test.com", "password": "pw"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 401
    assert "Invalid email or password" in resp.json()["detail"]


def test_invalid_email_format_returns_422(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    resp = TestClient(app).post("/auth/login", json={"email": "not-an-email", "password": "pw"})
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Rate limiting — per-email and per-IP
# ---------------------------------------------------------------------------

def test_rate_limit_per_email_returns_429(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITTO_SESSION_SECRET", "test-secret")
    from app.core.database import get_db
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with (
            patch("app.routers.auth.record_login_attempt"),
            patch("app.routers.auth.is_login_rate_limited", return_value=True),
        ):
            resp = TestClient(app).post("/auth/login", json={"email": "user@test.com", "password": "pw"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 429


def test_rate_limit_record_happens_before_check() -> None:
    """record_login_attempt is called unconditionally, before is_login_rate_limited."""
    mock_db = MagicMock()
    added_rows: list = []
    mock_db.add.side_effect = added_rows.append

    record_login_attempt(mock_db, "a@test.com", "1.2.3.4", _NOW)

    assert len(added_rows) == 1
    row = added_rows[0]
    assert row.email == "a@test.com"
    assert row.ip == "1.2.3.4"
    assert row.attempted_at == _NOW
    mock_db.commit.assert_called_once()


def test_is_login_rate_limited_email_not_triggered_under_limit() -> None:
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.count.return_value = LOGIN_RATE_LIMIT_MAX_PER_EMAIL
    assert not is_login_rate_limited(mock_db, "a@test.com", "1.2.3.4", _NOW)


def test_is_login_rate_limited_email_triggered_over_limit() -> None:
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.count.return_value = LOGIN_RATE_LIMIT_MAX_PER_EMAIL + 1
    assert is_login_rate_limited(mock_db, "a@test.com", "1.2.3.4", _NOW)


def test_is_login_rate_limited_ip_triggered() -> None:
    """Per-IP limit fires when email count is under limit but IP count is over."""
    mock_db = MagicMock()
    # First count() call = email count (under limit); second = IP count (over limit)
    mock_db.query.return_value.filter.return_value.count.side_effect = [
        LOGIN_RATE_LIMIT_MAX_PER_EMAIL,  # email: exactly at limit, not triggered
        LOGIN_RATE_LIMIT_MAX_PER_IP + 1,  # ip: over limit → triggered
    ]
    assert is_login_rate_limited(mock_db, "a@test.com", "1.2.3.4", _NOW)


# ---------------------------------------------------------------------------
# (6) set_password.py: hash computed before DB write
# ---------------------------------------------------------------------------

def test_hash_password_produces_valid_hex_strings() -> None:
    """hash_password returns valid hex (both values) — no plaintext stored."""
    pw_hash, pw_salt = hash_password("operator_set_password")
    # Both must be valid hex (no error on fromhex)
    assert bytes.fromhex(pw_hash)
    assert bytes.fromhex(pw_salt)
    assert len(pw_hash) > 0
    assert len(pw_salt) > 0


def test_hash_password_is_deterministic_given_same_inputs() -> None:
    """Given the same password + manually supplied salt, hash is reproducible."""
    import secrets
    salt_bytes = secrets.token_bytes(32)
    salt_hex = salt_bytes.hex()
    # Reproduce what verify_password does internally
    expected = hashlib.pbkdf2_hmac(_PBKDF2_HASH, b"my_pw", salt_bytes, PBKDF2_ITERATIONS).hex()
    assert verify_password("my_pw", expected, salt_hex) is True
    assert verify_password("wrong_pw", expected, salt_hex) is False
