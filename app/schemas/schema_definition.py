from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


class FieldType(str, Enum):
    STRING = "string"
    TEXT = "text"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"
    URL = "url"
    EMAIL = "email"


class FieldDefinitionSchema(BaseModel):
    name: str = Field(..., pattern=r"^[a-z][a-z0-9_]*$", description="snake_case field name")
    field_type: FieldType
    # NL description is mandatory — it's what the LLM uses to understand extraction intent
    description: str = Field(..., min_length=10)
    required: bool = False
    is_identifier: bool = False  # used to fingerprint entities for deduplication
    default_value: Any = None
    validation_rules: dict[str, Any] | None = None


class EntityTypeSchema(BaseModel):
    name: str = Field(..., pattern=r"^[A-Z][a-zA-Z0-9]*$", description="PascalCase entity name")
    description: str = Field(..., min_length=10)
    fields: list[FieldDefinitionSchema]
    parent: str | None = None  # name of parent EntityType (defines containment hierarchy)

    @field_validator("fields")
    @classmethod
    def require_at_least_one_field(cls, v: list) -> list:
        if not v:
            raise ValueError("Each entity type must define at least one field")
        return v


class RelationshipSchema(BaseModel):
    from_entity: str
    to_entity: str
    relationship_type: str = Field(..., pattern=r"^(contains|references|relates_to)$")
    name: str | None = None
    description: str | None = None
    required: bool = False


class DomainSchemaDefinition(BaseModel):
    domain: str = Field(..., pattern=r"^[a-z][a-z0-9_]*$")
    version: str = Field(..., pattern=r"^\d+\.\d+\.\d+$")  # semver enforced
    description: str
    changelog: str | None = None
    entity_types: list[EntityTypeSchema]
    relationships: list[RelationshipSchema] = []

    @field_validator("entity_types")
    @classmethod
    def validate_parent_references(cls, entity_types: list[EntityTypeSchema]) -> list[EntityTypeSchema]:
        names = {et.name for et in entity_types}
        for et in entity_types:
            if et.parent and et.parent not in names:
                raise ValueError(
                    f"EntityType '{et.name}' declares parent '{et.parent}' which is not defined in this schema"
                )
        return entity_types

    @model_validator(mode="after")
    def validate_relationship_entities(self) -> "DomainSchemaDefinition":
        names = {et.name for et in self.entity_types}
        for rel in self.relationships:
            for side, name in [("from_entity", rel.from_entity), ("to_entity", rel.to_entity)]:
                if name not in names:
                    raise ValueError(
                        f"Relationship '{rel.name}' references unknown entity '{name}' in {side}"
                    )
        return self
