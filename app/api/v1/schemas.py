"""
Request and response Pydantic models for the v1 API.
Kept separate from domain models so API shape can evolve independently.
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.generation.models import GenerationResult  # re-exported as the query response


# ── Ingestion ──────────────────────────────────────────────────────────────────

class FileStatusResponse(BaseModel):
    id: uuid.UUID
    filename: str
    status: str
    file_hash: str
    file_size_bytes: int | None
    page_count: int | None
    is_scanned: bool | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None

    class Config:
        from_attributes = True


class IngestResponse(BaseModel):
    message: str
    file: FileStatusResponse


class IndexResponse(BaseModel):
    domain: str
    entities_indexed: int


# ── Schema management ──────────────────────────────────────────────────────────

class SchemaLoadRequest(BaseModel):
    schema_json: dict = Field(..., description="Full domain schema JSON object")


class FieldInfo(BaseModel):
    name: str
    type: str
    description: str
    required: bool
    is_identifier: bool


class EntityTypeInfo(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    fields: list[FieldInfo]
    children: list["EntityTypeInfo"]


EntityTypeInfo.model_rebuild()


class SchemaVersionResponse(BaseModel):
    id: uuid.UUID
    version: str
    is_active: bool
    changelog: str | None
    created_at: datetime
    entity_hierarchy: list[EntityTypeInfo]


class DomainResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    active_version: str | None
    created_at: datetime


# ── Query & Search ─────────────────────────────────────────────────────────────

class QueryRequest(BaseModel):
    query: str = Field(..., min_length=3, description="Natural language question")
    session_id: str | None = Field(None, description="Session ID for follow-up questions")
    entity_type: str | None = Field(None, description="Scope to a specific entity type")
    parent_entity_id: uuid.UUID | None = Field(None, description="Scope to children of this entity")
    top_k: int = Field(10, ge=1, le=50)


class SearchResultItem(BaseModel):
    entity_id: uuid.UUID
    entity_type: str
    text: str
    source_filename: str | None
    page_start: int | None
    page_end: int | None
    rrf_score: float
    confidence: str
    confidence_reason: str


class SearchResponse(BaseModel):
    results: list[SearchResultItem]
    total: int
    domain: str
    query: str


# QueryResponse is GenerationResult directly — no adapter needed
QueryResponse = GenerationResult
