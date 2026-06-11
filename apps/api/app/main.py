"""GITTO API — FastAPI application factory.

Wires the five routers (auth, history, ingest, local, repos) into a single app,
runs Alembic migrations on startup, and logs the active LLM/embedding providers
so operators can confirm their configuration at a glance.

Start here if you want to understand the overall route table; each router module
has its own docstring explaining what it owns.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI

from app.core.embedding import describe_embedding_boundary
from app.core.errors import register_exception_handlers
from app.core.llm import describe_llm_boundary
import app.routers.auth as _auth
import app.routers.history as _history
import app.routers.ingest as _ingest
import app.routers.local as _local
import app.routers.repos as _repos

logger = logging.getLogger("gitto")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    _log_data_boundary()
    yield


def _log_data_boundary() -> None:
    for level, message in (describe_llm_boundary(), describe_embedding_boundary()):
        if level == "warning":
            logger.warning(message)
        else:
            logger.info(message)


app = FastAPI(
    title="Gitto API",
    description="Codebase onboarding and repository intelligence API.",
    version="0.1.0",
    lifespan=lifespan,
)

register_exception_handlers(app)


app.include_router(_auth.router)
app.include_router(_local.router)
app.include_router(_ingest.router)
app.include_router(_repos.router)
app.include_router(_history.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
