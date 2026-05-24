"""Add source_files, parsed_pages, and entity lineage columns

Revision ID: 002
Revises: 001
Create Date: 2026-05-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "source_files",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("domain_id", UUID(as_uuid=True), sa.ForeignKey("domains.id"), nullable=False),
        sa.Column("filename", sa.String(500), nullable=False),
        sa.Column("file_hash", sa.String(64), unique=True, nullable=False),
        sa.Column("file_size_bytes", sa.Integer),
        sa.Column("status", sa.String(50), nullable=False, server_default="pending"),
        sa.Column("error_message", sa.Text),
        sa.Column("page_count", sa.Integer),
        sa.Column("is_scanned", sa.Boolean),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime),
    )
    op.create_index("ix_source_files_hash", "source_files", ["file_hash"])
    op.create_index("ix_source_files_domain", "source_files", ["domain_id"])
    op.create_index("ix_source_files_status", "source_files", ["status"])

    op.create_table(
        "parsed_pages",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_file_id", UUID(as_uuid=True), sa.ForeignKey("source_files.id"), nullable=False),
        sa.Column("page_number", sa.Integer, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("is_ocr", sa.Boolean, server_default="false"),
        sa.Column("char_count", sa.Integer),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("source_file_id", "page_number", name="uq_parsed_page"),
    )

    # Lineage columns on entities — added after source_files exists (FK dependency)
    op.add_column("entities", sa.Column("source_file_id", UUID(as_uuid=True), sa.ForeignKey("source_files.id"), nullable=True))
    op.add_column("entities", sa.Column("source_page_start", sa.Integer, nullable=True))
    op.add_column("entities", sa.Column("source_page_end", sa.Integer, nullable=True))
    op.create_index("ix_entities_source_file", "entities", ["source_file_id"])


def downgrade() -> None:
    op.drop_index("ix_entities_source_file", table_name="entities")
    op.drop_column("entities", "source_page_end")
    op.drop_column("entities", "source_page_start")
    op.drop_column("entities", "source_file_id")
    op.drop_table("parsed_pages")
    op.drop_table("source_files")
