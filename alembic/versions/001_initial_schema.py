"""Initial meta-schema and entity storage tables

Revision ID: 001
Revises:
Create Date: 2026-05-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')

    op.create_table(
        "domains",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("description", sa.Text),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )

    op.create_table(
        "schema_versions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("domain_id", UUID(as_uuid=True), sa.ForeignKey("domains.id"), nullable=False),
        sa.Column("version", sa.String(50), nullable=False),
        sa.Column("is_active", sa.Boolean, server_default="false"),
        sa.Column("changelog", sa.Text),
        sa.Column("raw_schema", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("domain_id", "version", name="uq_schema_version"),
    )
    op.create_index("ix_schema_versions_active", "schema_versions", ["domain_id", "is_active"])

    op.create_table(
        "entity_types",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("schema_version_id", UUID(as_uuid=True), sa.ForeignKey("schema_versions.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("parent_id", UUID(as_uuid=True), sa.ForeignKey("entity_types.id"), nullable=True),
        sa.Column("display_order", sa.Integer, server_default="0"),
        sa.UniqueConstraint("schema_version_id", "name", name="uq_entity_type_name"),
    )

    op.create_table(
        "field_definitions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("entity_type_id", UUID(as_uuid=True), sa.ForeignKey("entity_types.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("field_type", sa.String(50), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("is_required", sa.Boolean, server_default="false"),
        sa.Column("is_identifier", sa.Boolean, server_default="false"),
        sa.Column("default_value", sa.Text),
        sa.Column("validation_rules", JSONB),
        sa.Column("display_order", sa.Integer, server_default="0"),
        sa.UniqueConstraint("entity_type_id", "name", name="uq_field_name"),
    )

    op.create_table(
        "relationship_definitions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("schema_version_id", UUID(as_uuid=True), sa.ForeignKey("schema_versions.id"), nullable=False),
        sa.Column("from_entity_type_id", UUID(as_uuid=True), sa.ForeignKey("entity_types.id"), nullable=False),
        sa.Column("to_entity_type_id", UUID(as_uuid=True), sa.ForeignKey("entity_types.id"), nullable=False),
        sa.Column("relationship_type", sa.String(50), nullable=False),
        sa.Column("name", sa.String(100)),
        sa.Column("description", sa.Text),
        sa.Column("is_required", sa.Boolean, server_default="false"),
    )

    op.create_table(
        "entities",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("domain_id", UUID(as_uuid=True), sa.ForeignKey("domains.id"), nullable=False),
        sa.Column("entity_type_id", UUID(as_uuid=True), sa.ForeignKey("entity_types.id"), nullable=False),
        sa.Column("schema_version_id", UUID(as_uuid=True), sa.ForeignKey("schema_versions.id"), nullable=False),
        sa.Column("parent_entity_id", UUID(as_uuid=True), sa.ForeignKey("entities.id"), nullable=True),
        sa.Column("data", JSONB, nullable=False),
        sa.Column("identity_hash", sa.String(64)),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("ix_entities_domain_type", "entities", ["domain_id", "entity_type_id"])
    op.create_index("ix_entities_identity_hash", "entities", ["identity_hash"])
    op.create_index("ix_entities_parent", "entities", ["parent_entity_id"])

    op.create_table(
        "entity_relationships",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("from_entity_id", UUID(as_uuid=True), sa.ForeignKey("entities.id"), nullable=False),
        sa.Column("to_entity_id", UUID(as_uuid=True), sa.ForeignKey("entities.id"), nullable=False),
        sa.Column(
            "relationship_definition_id",
            UUID(as_uuid=True),
            sa.ForeignKey("relationship_definitions.id"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("ix_entity_rel_from", "entity_relationships", ["from_entity_id"])
    op.create_index("ix_entity_rel_to", "entity_relationships", ["to_entity_id"])


def downgrade() -> None:
    op.drop_table("entity_relationships")
    op.drop_table("entities")
    op.drop_table("relationship_definitions")
    op.drop_table("field_definitions")
    op.drop_table("entity_types")
    op.drop_table("schema_versions")
    op.drop_table("domains")
