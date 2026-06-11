from __future__ import annotations

import os
from collections.abc import Generator

from sqlalchemy import create_engine, Engine
from sqlalchemy.orm import Session, sessionmaker

_engine: Engine | None = None
_session_factory: sessionmaker | None = None


def _get_or_create_engine() -> tuple[Engine, sessionmaker]:
    global _engine, _session_factory
    if _engine is None:
        url = os.environ.get("GITTO_DATABASE_URL", "")
        if not url:
            raise RuntimeError("GITTO_DATABASE_URL is not configured")
        _engine = create_engine(url, pool_pre_ping=True)
        _session_factory = sessionmaker(bind=_engine, autocommit=False, autoflush=False)
    return _engine, _session_factory  # type: ignore[return-value]


def get_engine() -> Engine:
    engine, _ = _get_or_create_engine()
    return engine


def get_db() -> Generator[Session, None, None]:
    _, factory = _get_or_create_engine()
    db = factory()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
