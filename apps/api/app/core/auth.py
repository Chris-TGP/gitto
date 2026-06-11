"""Authentication and session management (GIT-ADR-021).

Auth-off (default, GITTO_AUTH_ENABLED unset/false):
  get_current_user_id → LOCAL_USER_ID (pinned constant; auth-off toggles AUTHENTICATION
  not AUTHORIZATION — the always-on ORM-layer .filter() still runs).

Auth-on (GITTO_AUTH_ENABLED=true):
  get_current_user_id → reads signed session cookie → UUID; 401 if missing/invalid.
  Session cookie: httpOnly + secure + SameSite=Lax (Lax required for OAuth callback).
  OAuth state: 32-byte CSPRNG raw token in redirect URL; signed version in state cookie;
  callback verifies signature + compares — mismatch → 400, never logged.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.orm import Session

from app.core.database import get_db

LOCAL_USER_ID: uuid.UUID = uuid.UUID("00000000-0000-0000-0000-000000000001")

SESSION_COOKIE_NAME = "gitto_session"
OAUTH_STATE_COOKIE_NAME = "gitto_oauth_state"
SESSION_MAX_AGE = 30 * 24 * 3600  # 30 days
OAUTH_STATE_TTL = 600  # 10 minutes

MAGIC_LINK_TTL = 30 * 60  # 30 minutes
MAGIC_LINK_RATE_LIMIT_WINDOW = 3600  # 1 hour
MAGIC_LINK_RATE_LIMIT_MAX = 3  # max requests per window per email

# Password hashing (GIT-ADR-025, security condition 1: ≥600k SHA-256 iterations, 32B CSPRNG salt)
PBKDF2_ITERATIONS = 600_000
_PBKDF2_HASH = "sha256"
_PBKDF2_SALT_BYTES = 32

# Timing-oracle defence (condition 3): pre-compute dummy at startup so the unknown-email
# path runs the same pbkdf2 cost as the wrong-password path.
_DUMMY_SALT: bytes = secrets.token_bytes(_PBKDF2_SALT_BYTES)
_DUMMY_SALT_HEX: str = _DUMMY_SALT.hex()
_DUMMY_HASH: str = hashlib.pbkdf2_hmac(
    _PBKDF2_HASH, b"__dummy__", _DUMMY_SALT, PBKDF2_ITERATIONS
).hex()

# Login rate-limit (brute-force guard)
LOGIN_RATE_LIMIT_WINDOW = 600  # 10 minutes
LOGIN_RATE_LIMIT_MAX_PER_EMAIL = 10
LOGIN_RATE_LIMIT_MAX_PER_IP = 20


def is_auth_enabled() -> bool:
    return os.environ.get("GITTO_AUTH_ENABLED", "false").lower() in ("1", "true", "yes")


def _get_session_secret() -> str:
    secret = os.environ.get("GITTO_SESSION_SECRET", "")
    if not secret:
        raise RuntimeError("GITTO_SESSION_SECRET must be set when GITTO_AUTH_ENABLED=true")
    return secret


# ---------------------------------------------------------------------------
# FastAPI dependency — the single identity chokepoint (GIT-ADR-021)
# ---------------------------------------------------------------------------

def get_current_user_id(request: Request, db: Session = Depends(get_db)) -> uuid.UUID:
    """FastAPI Depends: return effective user ID for the current request.

    Auth-off: returns LOCAL_USER_ID (consistent across restarts, owner filter still runs).
    Auth-on: validates session cookie → UUID; raises 401 if missing or invalid.
    """
    if not is_auth_enabled():
        _ensure_local_user(db)
        return LOCAL_USER_ID

    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user_id = _load_session_token(token)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Session invalid or expired")
    return user_id


# ---------------------------------------------------------------------------
# Session signing (itsdangerous URLSafeTimedSerializer)
# ---------------------------------------------------------------------------

def sign_session(user_id: uuid.UUID) -> str:
    """Issue a fresh signed session token for user_id."""
    s = URLSafeTimedSerializer(_get_session_secret(), salt="session")
    return s.dumps(str(user_id))


def _load_session_token(token: str) -> uuid.UUID | None:
    try:
        s = URLSafeTimedSerializer(_get_session_secret(), salt="session")
        raw = s.loads(token, max_age=SESSION_MAX_AGE)
        return uuid.UUID(raw)
    except (BadSignature, SignatureExpired, ValueError):
        return None


# ---------------------------------------------------------------------------
# OAuth CSRF state (signed double-submit cookie)
# ---------------------------------------------------------------------------

def generate_oauth_state() -> tuple[str, str]:
    """Return (raw_state, signed_state).

    raw_state: goes in the GitHub redirect URL as the `state` query param.
    signed_state: goes in the OAUTH_STATE_COOKIE_NAME cookie (short-lived, httpOnly).
    On callback: unsign the cookie → extract raw_state → compare with URL param.
    """
    raw_state = secrets.token_hex(32)
    s = URLSafeTimedSerializer(_get_session_secret(), salt="oauth-state")
    return raw_state, s.dumps(raw_state)


def verify_oauth_state(signed_state_cookie: str, state_param: str) -> bool:
    """Validate signed state cookie and compare with the callback's state param.

    Returns False on any signature failure or mismatch — caller must 400.
    The raw state value is NEVER logged.
    """
    try:
        s = URLSafeTimedSerializer(_get_session_secret(), salt="oauth-state")
        expected = s.loads(signed_state_cookie, max_age=OAUTH_STATE_TTL)
        return secrets.compare_digest(expected, state_param)
    except (BadSignature, SignatureExpired):
        return False


# ---------------------------------------------------------------------------
# GitHub user resolve/create with invite-gate (GIT-ADR-024)
# ---------------------------------------------------------------------------

def gate_and_resolve_github_user(
    db: Session,
    github_id: int,
    login: str,
    email: str | None,
    avatar_url: str | None,
) -> Any:
    """Admit and find/create/link a GitHub user, enforcing invite-gate parity.

    email must be the primary+verified address from /user/emails (already
    lowercased by caller), or None. Returns None — caller must redirect to
    a non-disclosing path — when:
      - email is None (no primary+verified address, or /user/emails failed)
      - invite mode AND email not on GITTO_INVITE_DOMAINS AND no pre-seeded row

    Dedup precedence (GIT-ADR-024 §3 / security sign-off condition 4):
      1. Existing github_id match → returning user (no re-gate; update mutable fields).
      2. Email match on an invited row (github_id IS NULL) → link via SELECT FOR UPDATE
         to prevent concurrent-callback race.
      3. is_signup_open() OR is_email_domain_allowed(email) → create new row.
      4. Otherwise → reject (return None).
    """
    from app.core.models import UserRow

    # Step 1: Returning user — no re-gate needed
    row = db.query(UserRow).filter(UserRow.github_id == github_id).first()
    if row is not None:
        row.github_login = login
        if avatar_url is not None:
            row.avatar_url = avatar_url
        db.commit()
        return row

    # All new-user paths require a verified email (fail-closed per sign-off §2)
    if email is None:
        return None

    # Step 2: Email-invited row exists — link github_id (SELECT FOR UPDATE prevents
    # two concurrent OAuth callbacks both attaching to the same invited row)
    existing = (
        db.query(UserRow)
        .filter(UserRow.email == email, UserRow.github_id.is_(None))
        .with_for_update()
        .first()
    )
    if existing is not None:
        existing.github_id = github_id
        existing.github_login = login
        if avatar_url is not None:
            existing.avatar_url = avatar_url
        db.commit()
        return existing

    # Step 3: No invited row — check admission for a fresh create
    if not (is_signup_open() or is_email_domain_allowed(email)):
        return None

    row = UserRow(
        id=uuid.uuid4(),
        username=f"github:{login}",
        github_id=github_id,
        github_login=login,
        email=email,
        avatar_url=avatar_url,
    )
    db.add(row)
    db.flush()
    db.commit()
    return row


def _ensure_local_user(db: Session) -> None:
    from app.core.models import UserRow
    if db.get(UserRow, LOCAL_USER_ID) is None:
        db.add(UserRow(id=LOCAL_USER_ID, username="local"))
        db.commit()


# ---------------------------------------------------------------------------
# Magic-link email sign-in (GIT-ADR-021 Phase 1c)
# ---------------------------------------------------------------------------

def is_signup_open() -> bool:
    return os.environ.get("GITTO_SIGNUP_MODE", "invite").lower() == "open"


def _invite_domains() -> set[str]:
    """Domains whose emails are auto-admitted in invite mode (GITTO_INVITE_DOMAINS,
    comma-separated). e.g. GITTO_INVITE_DOMAINS=good-people.co.uk,newpage.io"""
    raw = os.environ.get("GITTO_INVITE_DOMAINS", "")
    return {d.strip().lower() for d in raw.split(",") if d.strip()}


def is_email_domain_allowed(email: str) -> bool:
    """True if the email's domain is in the GITTO_INVITE_DOMAINS allowlist.

    EXACT domain match (not suffix) so 'good-people.co.uk' admits
    'a@good-people.co.uk' but NOT 'a@evilgood-people.co.uk' or
    'a@good-people.co.uk.attacker.com'. Magic-link still requires mailbox control.
    """
    domain = email.rsplit("@", 1)[-1].lower() if "@" in email else ""
    return bool(domain) and domain in _invite_domains()


def is_magic_link_rate_limited(db: Session, email: str, now: datetime) -> bool:
    """Return True if email has reached the magic-link rate limit (3 requests/hour)."""
    from app.core.models import MagicLinkTokenRow
    window_start = now - timedelta(seconds=MAGIC_LINK_RATE_LIMIT_WINDOW)
    count = (
        db.query(MagicLinkTokenRow)
        .filter(
            MagicLinkTokenRow.email == email,
            MagicLinkTokenRow.created_at > window_start,
        )
        .count()
    )
    return count >= MAGIC_LINK_RATE_LIMIT_MAX


def create_magic_link_token(db: Session, email: str, now: datetime) -> str:
    """Generate a 32-byte CSPRNG token, store its SHA-256 hash, return the raw hex token."""
    from app.core.models import MagicLinkTokenRow
    raw = secrets.token_bytes(32)
    raw_hex = raw.hex()
    token_hash = hashlib.sha256(raw).hexdigest()
    row = MagicLinkTokenRow(
        id=uuid.uuid4(),
        email=email,
        token_hash=token_hash,
        expires_at=now + timedelta(seconds=MAGIC_LINK_TTL),
    )
    db.add(row)
    db.commit()
    return raw_hex


def verify_and_consume_magic_link_token(
    db: Session, raw_hex: str, now: datetime
) -> Any:
    """Atomically validate and consume a magic-link token.

    Acquires a SELECT FOR UPDATE lock so two concurrent requests for the same
    token cannot both succeed. Returns the MagicLinkTokenRow on success, None
    on any failure (invalid hex, not found, expired, already used).
    Caller must call db.commit() to finalise the used_at write.
    """
    from app.core.models import MagicLinkTokenRow
    try:
        raw = bytes.fromhex(raw_hex)
    except ValueError:
        return None
    token_hash = hashlib.sha256(raw).hexdigest()
    row = (
        db.query(MagicLinkTokenRow)
        .filter(
            MagicLinkTokenRow.token_hash == token_hash,
            MagicLinkTokenRow.used_at.is_(None),
            MagicLinkTokenRow.expires_at > now,
        )
        .with_for_update()
        .first()
    )
    if row is None:
        return None
    row.used_at = now
    db.flush()
    return row


def find_user_by_email(db: Session, email: str) -> Any:
    """Look up a UserRow by email address. Returns None if not found."""
    from app.core.models import UserRow
    return db.query(UserRow).filter(UserRow.email == email).first()


def hash_password(password: str) -> tuple[str, str]:
    """Hash a plaintext password; return (hash_hex, salt_hex).

    salt is generated fresh each call via secrets.token_bytes (condition 1).
    """
    salt = secrets.token_bytes(_PBKDF2_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(_PBKDF2_HASH, password.encode(), salt, PBKDF2_ITERATIONS)
    return digest.hex(), salt.hex()


def verify_password(password: str, stored_hash: str, stored_salt: str) -> bool:
    """Return True iff password matches stored_hash/salt (condition 2: constant-time compare)."""
    salt = bytes.fromhex(stored_salt)
    computed = hashlib.pbkdf2_hmac(_PBKDF2_HASH, password.encode(), salt, PBKDF2_ITERATIONS)
    return hmac.compare_digest(bytes.fromhex(stored_hash), computed)


def is_login_rate_limited(db: Session, email: str, ip: str, now: datetime) -> bool:
    """Return True if email or IP has exceeded the login-attempt threshold.

    Call AFTER record_login_attempt so the current attempt is counted (condition 4).
    """
    from app.core.models import LoginAttemptRow
    window_start = now - timedelta(seconds=LOGIN_RATE_LIMIT_WINDOW)
    email_count = (
        db.query(LoginAttemptRow)
        .filter(
            LoginAttemptRow.email == email,
            LoginAttemptRow.attempted_at > window_start,
        )
        .count()
    )
    if email_count > LOGIN_RATE_LIMIT_MAX_PER_EMAIL:
        return True
    ip_count = (
        db.query(LoginAttemptRow)
        .filter(
            LoginAttemptRow.ip == ip,
            LoginAttemptRow.attempted_at > window_start,
        )
        .count()
    )
    return ip_count > LOGIN_RATE_LIMIT_MAX_PER_IP


def record_login_attempt(db: Session, email: str, ip: str, now: datetime) -> None:
    """Persist a login attempt for rate-limiting. Always call BEFORE is_login_rate_limited."""
    from app.core.models import LoginAttemptRow
    db.add(LoginAttemptRow(id=uuid.uuid4(), email=email, ip=ip, attempted_at=now))
    db.commit()


def find_or_create_magic_link_user(db: Session, email: str) -> Any:
    """Find a user by email; create one if signup is open and none exists.

    Returns None when GITTO_SIGNUP_MODE=invite (the default) and the email
    is not associated with an existing account (no confirm/deny to caller).
    """
    from app.core.models import UserRow
    row = db.query(UserRow).filter(UserRow.email == email).first()
    if row is not None:
        return row
    # Auto-admit if signup is open OR the email's domain is allowlisted
    # (GITTO_INVITE_DOMAINS). Otherwise invite-only: pre-seeded users only.
    if not (is_signup_open() or is_email_domain_allowed(email)):
        return None
    row = UserRow(id=uuid.uuid4(), username=f"email:{email}", email=email)
    db.add(row)
    db.flush()
    db.commit()
    return row
