import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.schema_definition import (
    DomainSchemaDefinition,
    EntityTypeSchema,
    FieldDefinitionSchema,
    FieldType,
)

LEGAL_SCHEMA_PATH = Path("domain_schemas/legal_demo.json")


# ── Pydantic validation ────────────────────────────────────────────────────────

def test_legal_demo_schema_is_valid():
    raw = json.loads(LEGAL_SCHEMA_PATH.read_text())
    definition = DomainSchemaDefinition.model_validate(raw)
    assert definition.domain == "legal"
    assert definition.version == "1.0.0"
    assert len(definition.entity_types) == 4


def test_hierarchy_is_preserved():
    raw = json.loads(LEGAL_SCHEMA_PATH.read_text())
    definition = DomainSchemaDefinition.model_validate(raw)
    by_name = {et.name: et for et in definition.entity_types}
    assert by_name["Case"].parent == "File"
    assert by_name["Note"].parent == "Case"
    assert by_name["Party"].parent == "Case"
    assert by_name["File"].parent is None


def test_identifier_fields_exist():
    raw = json.loads(LEGAL_SCHEMA_PATH.read_text())
    definition = DomainSchemaDefinition.model_validate(raw)
    by_name = {et.name: et for et in definition.entity_types}
    file_ids = [f.name for f in by_name["File"].fields if f.is_identifier]
    assert "file_number" in file_ids


def test_unknown_parent_raises():
    with pytest.raises(ValidationError, match="parent"):
        DomainSchemaDefinition.model_validate(
            {
                "domain": "test",
                "version": "1.0.0",
                "description": "bad schema",
                "entity_types": [
                    {
                        "name": "Orphan",
                        "description": "Has a parent that does not exist in the schema",
                        "parent": "Ghost",
                        "fields": [
                            {
                                "name": "some_field",
                                "field_type": "string",
                                "description": "A field for testing purposes only",
                            }
                        ],
                    }
                ],
            }
        )


def test_relationship_with_unknown_entity_raises():
    with pytest.raises(ValidationError, match="unknown entity"):
        DomainSchemaDefinition.model_validate(
            {
                "domain": "test",
                "version": "1.0.0",
                "description": "bad relationships",
                "entity_types": [
                    {
                        "name": "Thing",
                        "description": "A valid entity type for testing",
                        "fields": [
                            {
                                "name": "name",
                                "field_type": "string",
                                "description": "The name of this thing",
                            }
                        ],
                    }
                ],
                "relationships": [
                    {
                        "from_entity": "Thing",
                        "to_entity": "Nonexistent",
                        "relationship_type": "references",
                    }
                ],
            }
        )


def test_field_name_must_be_snake_case():
    with pytest.raises(ValidationError):
        FieldDefinitionSchema(
            name="BadName",
            field_type=FieldType.STRING,
            description="A field with an invalid PascalCase name",
        )


def test_version_must_be_semver():
    with pytest.raises(ValidationError):
        DomainSchemaDefinition.model_validate(
            {"domain": "x", "version": "v1", "description": "bad", "entity_types": []}
        )


def test_entity_name_must_be_pascal_case():
    with pytest.raises(ValidationError):
        EntityTypeSchema(
            name="bad_name",
            description="Entity with a non-PascalCase name for testing validation",
            fields=[
                FieldDefinitionSchema(
                    name="some_field",
                    field_type=FieldType.STRING,
                    description="A test field to satisfy the minimum field requirement",
                )
            ],
        )


def test_field_description_minimum_length():
    with pytest.raises(ValidationError):
        FieldDefinitionSchema(name="f", field_type=FieldType.STRING, description="short")


# ── SchemaService (requires live PostgreSQL — mark as integration) ─────────────

@pytest.mark.integration
def test_schema_service_idempotent(pg_session):
    """Loading the same schema version twice must not create duplicate rows."""
    from app.services.schema_service import SchemaService

    raw = json.loads(LEGAL_SCHEMA_PATH.read_text())
    service = SchemaService(pg_session)

    sv1 = service.load_from_file(LEGAL_SCHEMA_PATH)
    sv2 = service.load_from_file(LEGAL_SCHEMA_PATH)
    assert sv1.id == sv2.id


@pytest.mark.integration
def test_new_version_deactivates_old(pg_session):
    from app.services.schema_service import SchemaService

    raw = json.loads(LEGAL_SCHEMA_PATH.read_text())
    service = SchemaService(pg_session)

    sv1 = service.load_from_file(LEGAL_SCHEMA_PATH)
    assert sv1.is_active

    raw["version"] = "1.1.0"
    raw["changelog"] = "Added a new field"
    sv2 = service.upsert_schema(
        __import__("app.schemas.schema_definition", fromlist=["DomainSchemaDefinition"]).DomainSchemaDefinition.model_validate(raw),
        raw,
    )

    pg_session.refresh(sv1)
    assert not sv1.is_active
    assert sv2.is_active


@pytest.mark.integration
def test_hierarchy_stored_correctly(pg_session):
    from app.services.schema_service import SchemaService

    service = SchemaService(pg_session)
    service.load_from_file(LEGAL_SCHEMA_PATH)

    hierarchy = service.get_entity_hierarchy("legal")
    root_names = [h["name"] for h in hierarchy]
    assert "File" in root_names

    file_node = next(h for h in hierarchy if h["name"] == "File")
    child_names = [c["name"] for c in file_node["children"]]
    assert "Case" in child_names
