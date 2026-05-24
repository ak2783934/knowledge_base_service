import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Domain(Base):
    __tablename__ = "domains"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    schema_versions: Mapped[list["SchemaVersion"]] = relationship(back_populates="domain")


class SchemaVersion(Base):
    __tablename__ = "schema_versions"
    __table_args__ = (UniqueConstraint("domain_id", "version", name="uq_schema_version"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    domain_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("domains.id"), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    changelog: Mapped[str | None] = mapped_column(Text)
    raw_schema: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    domain: Mapped["Domain"] = relationship(back_populates="schema_versions")
    entity_types: Mapped[list["EntityType"]] = relationship(
        back_populates="schema_version", cascade="all, delete-orphan"
    )
    relationship_definitions: Mapped[list["RelationshipDefinition"]] = relationship(
        back_populates="schema_version", cascade="all, delete-orphan"
    )


class EntityType(Base):
    __tablename__ = "entity_types"
    __table_args__ = (UniqueConstraint("schema_version_id", "name", name="uq_entity_type_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    schema_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("schema_versions.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # Self-referential FK for hierarchy (File -> Case -> Note)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("entity_types.id"))
    display_order: Mapped[int] = mapped_column(Integer, default=0)

    schema_version: Mapped["SchemaVersion"] = relationship(back_populates="entity_types")
    parent: Mapped["EntityType | None"] = relationship(
        "EntityType", remote_side="EntityType.id", back_populates="children"
    )
    children: Mapped[list["EntityType"]] = relationship("EntityType", back_populates="parent")
    field_definitions: Mapped[list["FieldDefinition"]] = relationship(
        back_populates="entity_type", cascade="all, delete-orphan", order_by="FieldDefinition.display_order"
    )


class FieldDefinition(Base):
    __tablename__ = "field_definitions"
    __table_args__ = (UniqueConstraint("entity_type_id", "name", name="uq_field_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    entity_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entity_types.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    field_type: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_required: Mapped[bool] = mapped_column(Boolean, default=False)
    # Marks fields used to fingerprint entities for deduplication during ingestion
    is_identifier: Mapped[bool] = mapped_column(Boolean, default=False)
    default_value: Mapped[str | None] = mapped_column(Text)
    validation_rules: Mapped[dict | None] = mapped_column(JSONB)
    display_order: Mapped[int] = mapped_column(Integer, default=0)

    entity_type: Mapped["EntityType"] = relationship(back_populates="field_definitions")


class RelationshipDefinition(Base):
    __tablename__ = "relationship_definitions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    schema_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("schema_versions.id"), nullable=False
    )
    from_entity_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entity_types.id"), nullable=False
    )
    to_entity_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entity_types.id"), nullable=False
    )
    relationship_type: Mapped[str] = mapped_column(String(50), nullable=False)  # contains | references | relates_to
    name: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    is_required: Mapped[bool] = mapped_column(Boolean, default=False)

    schema_version: Mapped["SchemaVersion"] = relationship(back_populates="relationship_definitions")
    from_entity_type: Mapped["EntityType"] = relationship(foreign_keys=[from_entity_type_id])
    to_entity_type: Mapped["EntityType"] = relationship(foreign_keys=[to_entity_type_id])
