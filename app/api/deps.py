"""
FastAPI dependency injectors.
All heavy clients (LLM, Qdrant, embed model) are initialised once in lifespan
and stored on app.state. Endpoints pull them via these typed dependencies.
"""

from typing import Generator

from fastapi import Request
from llama_index.core.embeddings import BaseEmbedding
from llama_index.core.llms import LLM
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import get_settings

_settings = get_settings()
_sync_engine = create_engine(_settings.postgres_dsn_sync, pool_pre_ping=True)


def get_db() -> Generator[Session, None, None]:
    """Sync DB session — our services are written synchronously."""
    with Session(_sync_engine) as session:
        yield session


def get_llm(request: Request) -> LLM:
    return request.app.state.llm


def get_embed_model(request: Request) -> BaseEmbedding:
    return request.app.state.embed_model


def get_qdrant(request: Request) -> QdrantClient:
    return request.app.state.qdrant
