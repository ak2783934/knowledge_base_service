import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Entity(Base):
    """
    Stores extracted structured entities from ingested documents.
    Field values live in the JSONB `data` column, keyed by field names
    from the associated EntityType's FieldDefinitions.
    Lineage columns (source_file_id, page range) enable citations.
    """

    __tablename__ = "entities"
    __table_args__ = (
        Index("ix_entities_domain_type", "domain_id", "entity_type_id"),
        Index("ix_entities_identity_hash", "identity_hash"),
        Index("ix_entities_parent", "parent_entity_id"),
        Index("ix_entities_source_file", "source_file_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    domain_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("domains.id"), nullable=False)
    entity_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entity_types.id"), nullable=False
    )
    schema_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("schema_versions.id"), nullable=False
    )
    parent_entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("entities.id"))
    data: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # SHA-256 of sorted identifier field values — used for idempotent upsert
    identity_hash: Mapped[str | None] = mapped_column(String(64))
    # Lineage: which file and which pages this entity was extracted from
    source_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("source_files.id"))
    source_page_start: Mapped[int | None] = mapped_column(Integer)
    source_page_end: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    parent: Mapped["Entity | None"] = relationship("Entity", remote_side="Entity.id", back_populates="children")
    children: Mapped[list["Entity"]] = relationship("Entity", back_populates="parent")


class EntityRelationship(Base):
    """Cross-entity relationships (non-hierarchical) discovered during ingestion."""

    __tablename__ = "entity_relationships"
    __table_args__ = (
        Index("ix_entity_rel_from", "from_entity_id"),
        Index("ix_entity_rel_to", "to_entity_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    from_entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entities.id"), nullable=False
    )
    to_entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("entities.id"), nullable=False
    )
    relationship_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("relationship_definitions.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
