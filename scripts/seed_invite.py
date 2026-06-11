#!/usr/bin/env python3
"""Seed invited users into GITTO's invite allowlist.

When GITTO_SIGNUP_MODE=invite (the default), only pre-existing users can request
a magic-link. This script creates UserRow entries for each email address so those
addresses can log in once the magic-link email is sent to them.

Usage (from inside the api container):
    python3 scripts/seed_invite.py user@example.com [user2@example.com ...]

Or directly with GITTO_DATABASE_URL set in the environment:
    GITTO_DATABASE_URL=postgresql+psycopg://... python3 scripts/seed_invite.py email@example.com

To run via docker compose:
    docker compose exec gitto-api python3 scripts/seed_invite.py user@example.com
"""
from __future__ import annotations

import os
import sys
import uuid


def seed(emails: list[str]) -> None:
    db_url = os.environ.get("GITTO_DATABASE_URL")
    if not db_url:
        print("Error: GITTO_DATABASE_URL is not set", file=sys.stderr)
        sys.exit(1)

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as SASession

    from app.core.models import UserRow

    engine = create_engine(db_url)
    with SASession(engine) as db:
        for email in emails:
            existing = db.query(UserRow).filter(UserRow.email == email).first()
            if existing:
                print(f"already exists: {email} (id={existing.id})")
            else:
                row = UserRow(id=uuid.uuid4(), username=f"email:{email}", email=email)
                db.add(row)
                db.commit()
                print(f"seeded: {email} (id={row.id})")


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)
    seed(sys.argv[1:])
