"""Magic-link email sender using stdlib smtplib (GIT-ADR-021 Phase 1c).

SMTP is optional infrastructure — the server starts without it.
The /auth/magic-link endpoint returns 503 (with a logged warning) when
GITTO_SMTP_HOST is unset, rather than silently swallowing the request.
"""
from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger("gitto.email")


def is_smtp_configured() -> bool:
    return bool(os.environ.get("GITTO_SMTP_HOST", "").strip())


def send_magic_link_email(to_addr: str, magic_link: str) -> None:
    """Send a magic-link sign-in email.

    Raises RuntimeError if GITTO_SMTP_HOST is not set (caller should catch
    this only if it wants to degrade gracefully; the endpoint returns 503
    before reaching here when SMTP is unconfigured).
    """
    host = os.environ.get("GITTO_SMTP_HOST", "").strip()
    if not host:
        raise RuntimeError("SMTP not configured — set GITTO_SMTP_HOST")

    port = int(os.environ.get("GITTO_SMTP_PORT", "587"))
    user = os.environ.get("GITTO_SMTP_USER", "")
    password = os.environ.get("GITTO_SMTP_PASSWORD", "")
    from_addr = os.environ.get("GITTO_SMTP_FROM", user) or user
    use_tls = os.environ.get("GITTO_SMTP_USE_TLS", "true").lower() not in ("0", "false", "no")

    msg = EmailMessage()
    msg["Subject"] = "Your GITTO sign-in link"
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg.set_content(
        f"Click the link below to sign in to GITTO.\n"
        f"This link expires in 30 minutes and can only be used once.\n\n"
        f"{magic_link}\n\n"
        "If you did not request this link, you can safely ignore this email."
    )

    with smtplib.SMTP(host, port, timeout=10) as smtp:
        smtp.ehlo()
        if use_tls:
            smtp.starttls()
        if user and password:
            smtp.login(user, password)
        smtp.send_message(msg)

    logger.info("Magic-link email sent to %s", to_addr)
