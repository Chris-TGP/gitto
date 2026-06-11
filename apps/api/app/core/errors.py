"""Centralised error taxonomy: maps every named domain error to its HTTP status.

Each domain module (cloner, file_reader, etc.) owns its exception *class*.
This module owns the *mapping* from class → (status_code, handler) and wires
them into the FastAPI app in one call: register_exception_handlers(app).

Adding a new error type = one new entry in _HANDLERS, one place.
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.cloner import CloneError, FetchError, InvalidRepoUrlError
from app.core.embedding import EmbeddingConfigError
from app.core.file_reader import FileReadError
from app.core.history import HistoryError
from app.core.llm import LlmConfigError
from app.core.scanner import ScanLimitExceeded

# (exception_class, http_status_code)
# None status means use exc.status_code (FileReadError carries it per-instance).
# Subclasses are listed before their base so Starlette MRO resolution picks the
# more-specific handler first.
_HANDLERS: list[tuple[type[Exception], int | None]] = [
    (ScanLimitExceeded, 400),
    (InvalidRepoUrlError, 400),
    (FetchError, 502),
    (CloneError, 422),
    (HistoryError, 422),
    (LlmConfigError, 503),
    (EmbeddingConfigError, 503),
    (FileReadError, None),
]


def _make_handler(status: int | None):
    async def handler(request: Request, exc: Exception) -> JSONResponse:
        code = status if status is not None else getattr(exc, "status_code", 500)
        return JSONResponse(status_code=code, content={"detail": str(exc)})
    return handler


def register_exception_handlers(app: FastAPI) -> None:
    for exc_class, status in _HANDLERS:
        app.add_exception_handler(exc_class, _make_handler(status))
