import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.schema_models import (
    Domain,
    EntityType,
    FieldDefinition,
    RelationshipDefinition,
    SchemaVersion,
)
from app.schemas.schema_definition import DomainSchemaDefinition


class SchemaService:
    def __init__(self, db: Session):
        self.db = db

    def load_from_file(self, schema_path: Path) -> SchemaVersion:
        raw = json.loads(schema_path.read_text())
        definition = DomainSchemaDefinition.model_validate(raw)
        return self.upsert_schema(definition, raw)

    def upsert_schema(self, definition: DomainSchemaDefinition, raw: dict) -> SchemaVersion:
        domain = self.db.scalar(select(Domain).where(Domain.name == definition.domain))
        if not domain:
            domain = Domain(name=definition.domain, description=definition.description)
            self.db.add(domain)
            self.db.flush()

        # Idempotent: same domain + version is a no-op
        existing = self.db.scalar(
            select(SchemaVersion)
            .where(SchemaVersion.domain_id == domain.id)
            .where(SchemaVersion.version == definition.version)
        )
        if existing:
            return existing

        # Deactivate all prior active versions for this domain
        for sv in self.db.scalars(
            select(SchemaVersion)
            .where(SchemaVersion.domain_id == domain.id)
            .where(SchemaVersion.is_active.is_(True))
        ):
            sv.is_active = False

        schema_version = SchemaVersion(
            domain_id=domain.id,
            version=definition.version,
            is_active=True,
            changelog=definition.changelog,
            raw_schema=raw,
        )
        self.db.add(schema_version)
        self.db.flush()

        # Pass 1 — create all entity types (no parent links yet)
        entity_type_map: dict[str, EntityType] = {}
        for i, et_def in enumerate(definition.entity_types):
            et = EntityType(
                schema_version_id=schema_version.id,
                name=et_def.name,
                description=et_def.description,
                display_order=i,
            )
            self.db.add(et)
            self.db.flush()
            entity_type_map[et_def.name] = et

            for j, field_def in enumerate(et_def.fields):
                self.db.add(
                    FieldDefinition(
                        entity_type_id=et.id,
                        name=field_def.name,
                        field_type=field_def.field_type.value,
                        description=field_def.description,
                        is_required=field_def.required,
                        is_identifier=field_def.is_identifier,
                        default_value=str(field_def.default_value) if field_def.default_value is not None else None,
                        validation_rules=field_def.validation_rules,
                        display_order=j,
                    )
                )

        # Pass 2 — wire parent references now that all IDs exist
        for et_def in definition.entity_types:
            if et_def.parent:
                entity_type_map[et_def.name].parent_id = entity_type_map[et_def.parent].id

        # Create explicit relationship definitions
        for rel_def in definition.relationships:
            self.db.add(
                RelationshipDefinition(
                    schema_version_id=schema_version.id,
                    from_entity_type_id=entity_type_map[rel_def.from_entity].id,
                    to_entity_type_id=entity_type_map[rel_def.to_entity].id,
                    relationship_type=rel_def.relationship_type,
                    name=rel_def.name,
                    description=rel_def.description,
                    is_required=rel_def.required,
                )
            )

        self.db.commit()
        self.db.refresh(schema_version)
        return schema_version

    def get_active_schema(self, domain_name: str) -> SchemaVersion | None:
        return self.db.scalar(
            select(SchemaVersion)
            .join(Domain)
            .where(Domain.name == domain_name)
            .where(SchemaVersion.is_active.is_(True))
        )

    def list_versions(self, domain_name: str) -> list[SchemaVersion]:
        return list(
            self.db.scalars(
                select(SchemaVersion)
                .join(Domain)
                .where(Domain.name == domain_name)
                .order_by(SchemaVersion.created_at.desc())
            )
        )

    def get_entity_hierarchy(self, domain_name: str) -> list[dict]:
        schema = self.get_active_schema(domain_name)
        if not schema:
            return []
        roots = self.db.scalars(
            select(EntityType)
            .where(EntityType.schema_version_id == schema.id)
            .where(EntityType.parent_id.is_(None))
            .order_by(EntityType.display_order)
        ).all()
        return [self._to_dict(et) for et in roots]

    def _to_dict(self, et: EntityType) -> dict:
        return {
            "id": str(et.id),
            "name": et.name,
            "description": et.description,
            "fields": [
                {
                    "name": f.name,
                    "type": f.field_type,
                    "description": f.description,
                    "required": f.is_required,
                    "is_identifier": f.is_identifier,
                }
                for f in et.field_definitions
            ],
            "children": [self._to_dict(child) for child in et.children],
        }
