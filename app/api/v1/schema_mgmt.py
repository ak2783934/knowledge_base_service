import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.v1.schemas import (
    DomainResponse,
    EntityTypeInfo,
    FieldInfo,
    SchemaLoadRequest,
    SchemaVersionResponse,
)
from app.db.models.schema_models import Domain, EntityType, SchemaVersion
from app.schemas.schema_definition import DomainSchemaDefinition
from app.services.schema_service import SchemaService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["schema"])


@router.get(
    "/domains",
    response_model=list[DomainResponse],
    summary="List all registered domains",
)
def list_domains(db: Session = Depends(get_db)):
    domains = db.scalars(select(Domain).order_by(Domain.name)).all()
    results = []
    for d in domains:
        active = next((sv for sv in d.schema_versions if sv.is_active), None)
        results.append(
            DomainResponse(
                id=d.id,
                name=d.name,
                description=d.description,
                active_version=active.version if active else None,
                created_at=d.created_at,
            )
        )
    return results


@router.post(
    "/schemas/load",
    response_model=SchemaVersionResponse,
    status_code=201,
    summary="Load or update a domain schema",
    description=(
        "Accepts a full schema JSON object. If the domain + version already exists, "
        "returns the existing record (idempotent). A new version deactivates all prior ones."
    ),
)
def load_schema(body: SchemaLoadRequest, db: Session = Depends(get_db)):
    try:
        definition = DomainSchemaDefinition.model_validate(body.schema_json)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid schema: {exc}")

    svc = SchemaService(db)
    schema_version = svc.upsert_schema(definition=definition, raw=body.schema_json)
    hierarchy = svc.get_entity_hierarchy(definition.domain)

    return SchemaVersionResponse(
        id=schema_version.id,
        version=schema_version.version,
        is_active=schema_version.is_active,
        changelog=schema_version.changelog,
        created_at=schema_version.created_at,
        entity_hierarchy=_build_hierarchy_response(hierarchy),
    )


@router.get(
    "/domains/{domain}/schema",
    response_model=SchemaVersionResponse,
    summary="Get the active schema for a domain",
)
def get_active_schema(domain: str, db: Session = Depends(get_db)):
    svc = SchemaService(db)
    schema = svc.get_active_schema(domain)
    if not schema:
        raise HTTPException(
            status_code=404,
            detail=f"No active schema found for domain '{domain}'.",
        )
    hierarchy = svc.get_entity_hierarchy(domain)
    return SchemaVersionResponse(
        id=schema.id,
        version=schema.version,
        is_active=schema.is_active,
        changelog=schema.changelog,
        created_at=schema.created_at,
        entity_hierarchy=_build_hierarchy_response(hierarchy),
    )


@router.get(
    "/domains/{domain}/schema/versions",
    response_model=list[SchemaVersionResponse],
    summary="List all schema versions for a domain",
)
def list_schema_versions(domain: str, db: Session = Depends(get_db)):
    svc = SchemaService(db)
    versions = svc.list_versions(domain)
    if not versions:
        raise HTTPException(status_code=404, detail=f"Domain '{domain}' not found.")
    return [
        SchemaVersionResponse(
            id=sv.id,
            version=sv.version,
            is_active=sv.is_active,
            changelog=sv.changelog,
            created_at=sv.created_at,
            entity_hierarchy=[],   # omit hierarchy for list view (performance)
        )
        for sv in versions
    ]


# ── Helpers ────────────────────────────────────────────────────────────────────

def _build_hierarchy_response(nodes: list[dict]) -> list[EntityTypeInfo]:
    result = []
    for node in nodes:
        result.append(
            EntityTypeInfo(
                id=node["id"],
                name=node["name"],
                description=node.get("description"),
                fields=[
                    FieldInfo(
                        name=f["name"],
                        type=f["type"],
                        description=f["description"],
                        required=f["required"],
                        is_identifier=f["is_identifier"],
                    )
                    for f in node.get("fields", [])
                ],
                children=_build_hierarchy_response(node.get("children", [])),
            )
        )
    return result
