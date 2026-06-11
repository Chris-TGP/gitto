"""Auth endpoints — GitHub OAuth, magic-link, and password sign-in.

GET  /auth/github           — start GitHub OAuth flow (redirect to GitHub)
GET  /auth/github/callback  — OAuth callback; sets a signed session cookie
POST /auth/magic-link       — send a one-time sign-in link by email
GET  /auth/magic-link/callback — consume the token; sets a signed session cookie
POST /auth/login            — password sign-in (email + password → session cookie)
GET  /auth/me               — return the current signed-in user
POST /auth/logout           — clear the session cookie

Auth is off by default (GITTO_AUTH_ENABLED=false). When off, all endpoints run
as a single anonymous local user — no login required. Flip the env var to enable
multi-user mode (GitHub OAuth, SMTP magic-link, or password all need separate config).
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import UTC, datetime
from urllib.parse import quote

import re

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

from app.core.auth import (
    _DUMMY_HASH,
    _DUMMY_SALT_HEX,
    OAUTH_STATE_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE,
    create_magic_link_token,
    find_or_create_magic_link_user,
    find_user_by_email,
    gate_and_resolve_github_user,
    generate_oauth_state,
    get_current_user_id,
    is_auth_enabled,
    is_login_rate_limited,
    is_magic_link_rate_limited,
    record_login_attempt,
    sign_session,
    verify_and_consume_magic_link_token,
    verify_oauth_state,
    verify_password,
)
from app.core.database import get_db
from app.core.email import is_smtp_configured, send_magic_link_email

logger = logging.getLogger("gitto")

router = APIRouter()


@router.get("/auth/github")
def auth_github() -> RedirectResponse:
    """Redirect to GitHub OAuth. Sets a short-lived signed state cookie."""
    client_id = os.environ.get("GITTO_GITHUB_CLIENT_ID", "")
    if not client_id:
        raise HTTPException(status_code=503, detail="GitHub OAuth is not configured")

    raw_state, signed_state = generate_oauth_state()

    public_base = os.environ.get("GITTO_PUBLIC_BASE_URL", "").rstrip("/")
    params = f"client_id={client_id}&scope=read:user,user:email&state={raw_state}"
    if public_base:
        callback = f"{public_base}/auth/github/callback"
        params = f"{params}&redirect_uri={quote(callback, safe='')}"

    resp = RedirectResponse(url=f"https://github.com/login/oauth/authorize?{params}", status_code=302)
    resp.set_cookie(
        key=OAUTH_STATE_COOKIE_NAME,
        value=signed_state,
        max_age=600,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    return resp


@router.get("/auth/github/callback")
def auth_github_callback(
    request: Request,
    db: Session = Depends(get_db),
    code: str = Query(...),
    state: str = Query(...),
) -> RedirectResponse:
    """GitHub OAuth callback: exchange code → token → user; set session cookie."""
    signed_state_cookie = request.cookies.get(OAUTH_STATE_COOKIE_NAME)
    if not signed_state_cookie or not verify_oauth_state(signed_state_cookie, state):
        raise HTTPException(status_code=400, detail="Login session expired — please try again")

    client_id = os.environ.get("GITTO_GITHUB_CLIENT_ID", "")
    client_secret = os.environ.get("GITTO_GITHUB_CLIENT_SECRET", "")

    with httpx.Client(timeout=10.0) as client:
        token_resp = client.post(
            "https://github.com/login/oauth/access_token",
            data={"client_id": client_id, "client_secret": client_secret, "code": code},
            headers={"Accept": "application/json"},
        )
        token_data = token_resp.json()

    access_token = token_data.get("access_token")
    if not access_token:
        raise HTTPException(status_code=502, detail="GitHub token exchange failed")

    _gh_headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/vnd.github+json",
    }
    with httpx.Client(timeout=10.0) as client:
        user_resp = client.get("https://api.github.com/user", headers=_gh_headers)
        gh_user = user_resp.json()

        # Fetch primary+verified email for invite-gate; fail-closed on any error
        gh_email: str | None = None
        try:
            emails_resp = client.get("https://api.github.com/user/emails", headers=_gh_headers)
            emails_data = emails_resp.json()
            if isinstance(emails_data, list):
                for entry in emails_data:
                    if entry.get("primary") and entry.get("verified"):
                        gh_email = entry["email"].lower()
                        break
        except Exception:
            pass

    # Invite-gate + dedup/link/create (GIT-ADR-024); None → non-disclosing reject
    user_row = gate_and_resolve_github_user(
        db,
        github_id=gh_user["id"],
        login=gh_user["login"],
        email=gh_email,
        avatar_url=gh_user.get("avatar_url"),
    )

    if user_row is None:
        public_base = os.environ.get("GITTO_PUBLIC_BASE_URL", "").rstrip("/")
        return RedirectResponse(url=f"{public_base}/login?error=invite_required", status_code=302)

    session_token = sign_session(user_row.id)

    public_base = os.environ.get("GITTO_PUBLIC_BASE_URL", "").rstrip("/")
    redirect_url = f"{public_base}/" if public_base else "/"

    resp = RedirectResponse(url=redirect_url, status_code=302)
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    resp.delete_cookie(key=OAUTH_STATE_COOKIE_NAME, path="/")
    return resp


@router.post("/auth/logout")
def auth_logout() -> JSONResponse:
    """Clear the session cookie."""
    resp = JSONResponse(content={"status": "logged_out"})
    resp.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return resp


@router.get("/auth/me")
def auth_me(
    owner_id: uuid.UUID = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict:
    """Return the current user's identity. 401 if not authenticated in auth-on mode."""
    from app.core.models import UserRow
    row = db.get(UserRow, owner_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Session references an unrecognised account — try signing in again")
    return {
        "userId": str(row.id),
        "username": row.username,
        "githubLogin": row.github_login,
        "email": row.email,
        "avatarUrl": row.avatar_url,
        "authEnabled": is_auth_enabled(),
    }


class _MagicLinkRequestBody(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        v = v.strip().lower()
        if not _EMAIL_RE.match(v):
            raise ValueError("Invalid email address")
        return v


@router.post("/auth/magic-link")
def auth_magic_link_request(
    body: _MagicLinkRequestBody,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Request a magic-link sign-in email.

    Always returns 200 regardless of whether the email is known (no enumeration).
    Returns 503 if GITTO_SMTP_HOST is not configured.
    """
    if not is_smtp_configured():
        logger.warning("Magic-link requested but SMTP is not configured (GITTO_SMTP_HOST unset)")
        raise HTTPException(status_code=503, detail="Magic-link email is not configured")

    now = datetime.now(UTC)
    email = body.email.strip().lower()

    if is_magic_link_rate_limited(db, email, now):
        return JSONResponse({"status": "ok"})

    user = find_or_create_magic_link_user(db, email)

    if user is not None:
        raw_token = create_magic_link_token(db, email, now)
        public_base = os.environ.get("GITTO_PUBLIC_BASE_URL", "").rstrip("/")
        link = f"{public_base}/auth/magic-link/callback?token={raw_token}"
        try:
            send_magic_link_email(email, link)
        except Exception:
            logger.exception("Failed to send magic-link email to %s", email)
            raise HTTPException(status_code=503, detail="Could not send sign-in email — please try again shortly")

    return JSONResponse({"status": "ok"})


def _real_client_ip(request: Request) -> str:
    """Return the trustworthy client IP from the request.

    Caddy appends the real client IP as the rightmost X-Forwarded-For entry.
    The leftmost entry is attacker-controlled and must not be used for rate-limiting.
    """
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for:
        return forwarded_for.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


class _PasswordLoginBody(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        v = v.strip().lower()
        if not _EMAIL_RE.match(v):
            raise ValueError("Invalid email address")
        return v


@router.post("/auth/login")
def auth_password_login(
    request: Request,
    body: _PasswordLoginBody,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Sign in with email + password (GIT-ADR-025).

    Rate-limited per email and per IP (X-Forwarded-For rightmost entry).
    Always runs pbkdf2 hash verification — timing is uniform for unknown emails
    and wrong passwords (condition 3 / timing-oracle defence).
    password_hash is never included in any response (condition 5).
    """
    now = datetime.now(UTC)
    ip = _real_client_ip(request)

    # Record attempt before the rate-limit check so even blocked attempts count
    record_login_attempt(db, body.email, ip, now)
    if is_login_rate_limited(db, body.email, ip, now):
        raise HTTPException(status_code=429, detail="Too many login attempts — try again later")

    user = find_user_by_email(db, body.email)

    # Always run pbkdf2 to prevent timing oracle (condition 3): unknown-email and
    # wrong-password paths are indistinguishable by wall-clock time.
    if user is not None and user.password_hash is not None and user.password_salt is not None:
        pw_hash = user.password_hash
        pw_salt = user.password_salt
    else:
        pw_hash = _DUMMY_HASH
        pw_salt = _DUMMY_SALT_HEX

    ok = verify_password(body.password, pw_hash, pw_salt)

    if user is None or user.password_hash is None:
        ok = False

    if not ok:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    session_token = sign_session(user.id)
    resp = JSONResponse(content={"status": "ok"})
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    return resp


@router.get("/auth/magic-link/callback")
def auth_magic_link_callback(
    db: Session = Depends(get_db),
    token: str = Query(...),
) -> RedirectResponse:
    """Verify a magic-link token; issue a session cookie and redirect to home."""
    now = datetime.now(UTC)
    token_row = verify_and_consume_magic_link_token(db, token, now)
    if token_row is None:
        raise HTTPException(status_code=400, detail="Magic link is invalid, expired, or already used")

    user = find_user_by_email(db, token_row.email)
    if user is None:
        raise HTTPException(status_code=403, detail="Sign-in not permitted (this instance uses invite-only access)")

    db.commit()

    session_token = sign_session(user.id)
    public_base = os.environ.get("GITTO_PUBLIC_BASE_URL", "").rstrip("/")
    redirect_url = f"{public_base}/" if public_base else "/"

    resp = RedirectResponse(url=redirect_url, status_code=302)
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    return resp
