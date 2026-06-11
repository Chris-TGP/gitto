#!/usr/bin/env python3
"""Set a password for an existing GITTO user (GIT-ADR-025).

Hashes the password with pbkdf2_hmac before any DB write — plaintext is never
stored or transmitted (condition 6). The user must already exist (pre-seeded via
seed_invite.py or created via magic-link / OAuth).

Usage (from inside the api container):
    python3 scripts/set_password.py user@example.com

Or directly with GITTO_DATABASE_URL set in the environment:
    GITTO_DATABASE_URL=postgresql+psycopg://... python3 scripts/set_password.py email@example.com

To run via docker compose:
    docker compose exec gitto-api python3 scripts/set_password.py user@example.com
"""
from __future__ import annotations

import getpass
import os
import sys


def set_password(email: str) -> None:
    db_url = os.environ.get("GITTO_DATABASE_URL")
    if not db_url:
        print("Error: GITTO_DATABASE_URL is not set", file=sys.stderr)
        sys.exit(1)

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as SASession

    from app.core.auth import hash_password
    from app.core.models import UserRow

    engine = create_engine(db_url)
    with SASession(engine) as db:
        user = db.query(UserRow).filter(UserRow.email == email).first()
        if user is None:
            print(f"Error: no user found with email {email!r}", file=sys.stderr)
            sys.exit(1)

        password = getpass.getpass(f"New password for {email}: ")
        if not password:
            print("Error: password must not be empty", file=sys.stderr)
            sys.exit(1)

        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("Error: passwords do not match", file=sys.stderr)
            sys.exit(1)

        # Hash before any DB write (condition 6)
        pw_hash, pw_salt = hash_password(password)

        user.password_hash = pw_hash
        user.password_salt = pw_salt
        db.commit()
        print(f"Password set for {email} (id={user.id})")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)
    set_password(sys.argv[1])
