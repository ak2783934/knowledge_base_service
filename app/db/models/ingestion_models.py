import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

# Valid status transitions: pending → parsing → parsed → extracting → completed
#                                           ↘ failed (from any stage)
FILE_STATUSES = {"pending", "parsing", "parsed", "extracting", "completed", "failed"}


class SourceFile(Base):
    """Tracks every uploaded file through its full ingestion lifecycle."""

    __tablename__ = "source_files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    domain_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("domains.id"), nullable=False)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    # SHA-256 of raw file bytes — the primary idempotency key
    file_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending")
    error_message: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    is_scanned: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)

    parsed_pages: Mapped[list["ParsedPage"]] = relationship(
        back_populates="source_file", cascade="all, delete-orphan"
    )


class ParsedPage(Base):
    """
    Stores per-page text output from Phase 1 (parse).
    Acts as the parse cache: Phase 2 (extract) reads from here,
    so expensive OCR never needs to re-run when the schema changes.
    """

    __tablename__ = "parsed_pages"
    __table_args__ = (UniqueConstraint("source_file_id", "page_number", name="uq_parsed_page"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("source_files.id"), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    is_ocr: Mapped[bool] = mapped_column(Boolean, default=False)
    char_count: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    source_file: Mapped["SourceFile"] = relationship(back_populates="parsed_pages")
