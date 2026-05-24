import hashlib
import logging
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.entity_models import Entity
from app.db.models.ingestion_models import ParsedPage as ParsedPageModel, SourceFile
from app.db.models.schema_models import EntityType, SchemaVersion
from app.ingestion.extractor import EntityExtractor, ExtractionResult
from app.ingestion.parser import get_parser
from app.services.schema_service import SchemaService

logger = logging.getLogger(__name__)


class IngestionPipeline:
    """
    Orchestrates the two-phase ingestion pipeline:

    Phase 1 — Parse  : PyMuPDF + OCR fallback → rows in `parsed_pages`
    Phase 2 — Extract: LLM reads parsed_pages → rows in `entities`

    On schema change, Phase 1 is skipped (parsed_pages already exist).
    A file with the same SHA-256 hash is never processed twice (idempotent).
    A failure in one file does not affect other files.
    """

    def __init__(self, db: Session, llm, domain_name: str):
        self.db = db
        self.llm = llm
        self.domain_name = domain_name
        self._extractor = EntityExtractor(llm)
        self._schema_svc = SchemaService(db)

    # ── Public API ─────────────────────────────────────────────────────────────

    def ingest(self, file_bytes: bytes, filename: str) -> SourceFile:
        """
        Full pipeline entry point. Safe to call multiple times on the same file.
        Returns the SourceFile record (existing or newly created).
        """
        file_hash = hashlib.sha256(file_bytes).hexdigest()

        source_file = self._get_or_create_source_file(file_hash, filename, len(file_bytes))
        if source_file.status == "completed":
            logger.info("Skipping already-completed file: %s (hash=%s)", filename, file_hash[:8])
            return source_file

        schema = self._schema_svc.get_active_schema(self.domain_name)
        if not schema:
            raise ValueError(f"No active schema for domain '{self.domain_name}'")

        try:
            parsed_pages = self._phase1_parse(source_file, file_bytes)
            self._phase2_extract(source_file, schema, parsed_pages)

            source_file.status = "completed"
            source_file.completed_at = datetime.utcnow()
            self.db.commit()
            logger.info("Ingestion complete: %s", filename)

        except Exception as exc:
            logger.exception("Ingestion failed: %s", filename)
            source_file.status = "failed"
            source_file.error_message = str(exc)
            self.db.commit()
            raise

        return source_file

    def re_extract(self, source_file_id: uuid.UUID) -> SourceFile:
        """
        Re-runs Phase 2 only against the cached `parsed_pages`.
        Use this after a schema version bump — no re-parsing needed.
        """
        source_file = self.db.get(SourceFile, source_file_id)
        if not source_file:
            raise ValueError(f"SourceFile {source_file_id} not found")

        schema = self._schema_svc.get_active_schema(self.domain_name)
        if not schema:
            raise ValueError(f"No active schema for domain '{self.domain_name}'")

        parsed_pages = list(
            self.db.scalars(
                select(ParsedPageModel)
                .where(ParsedPageModel.source_file_id == source_file_id)
                .order_by(ParsedPageModel.page_number)
            )
        )
        self._phase2_extract(source_file, schema, parsed_pages)

        source_file.status = "completed"
        source_file.completed_at = datetime.utcnow()
        self.db.commit()
        return source_file

    # ── Phase 1: Parse ─────────────────────────────────────────────────────────

    def _phase1_parse(
        self, source_file: SourceFile, file_bytes: bytes
    ) -> list[ParsedPageModel]:
        source_file.status = "parsing"
        self.db.commit()

        parser = get_parser(source_file.filename)
        raw_pages = parser.parse(file_bytes)
        source_file.page_count = len(raw_pages)
        source_file.is_scanned = any(p.is_ocr for p in raw_pages)

        page_models: list[ParsedPageModel] = []
        for p in raw_pages:
            # Idempotent: if this page was already parsed, reuse it
            existing = self.db.scalar(
                select(ParsedPageModel)
                .where(ParsedPageModel.source_file_id == source_file.id)
                .where(ParsedPageModel.page_number == p.page_number)
            )
            if existing:
                page_models.append(existing)
                continue

            pm = ParsedPageModel(
                source_file_id=source_file.id,
                page_number=p.page_number,
                text=p.text,
                is_ocr=p.is_ocr,
                char_count=p.char_count,
            )
            self.db.add(pm)
            page_models.append(pm)

        source_file.status = "parsed"
        self.db.commit()
        logger.info("Parsed %d pages for: %s", len(page_models), source_file.filename)
        return page_models

    # ── Phase 2: Extract ───────────────────────────────────────────────────────

    def _phase2_extract(
        self,
        source_file: SourceFile,
        schema: SchemaVersion,
        parsed_pages: list[ParsedPageModel],
    ) -> None:
        source_file.status = "extracting"
        self.db.commit()

        pages_text: list[tuple[int, str]] = [
            (p.page_number, p.text) for p in parsed_pages if p.text.strip()
        ]

        ordered_types = _topological_order(schema.entity_types)
        # Maps entity_type_id → {identity_hash → Entity} for parent linking
        registry: dict[uuid.UUID, dict[str, Entity]] = {}
        # Maps entity_type.id → entity_type for O(1) parent lookup
        types_by_id = {et.id: et for et in ordered_types}

        for entity_type in ordered_types:
            registry.setdefault(entity_type.id, {})
            results = self._extractor.extract_from_pages(
                pages=pages_text,
                entity_type=entity_type,
            )
            for result in results:
                entity = self._upsert_entity(
                    result=result,
                    entity_type=entity_type,
                    schema=schema,
                    source_file=source_file,
                    registry=registry,
                    types_by_id=types_by_id,
                )
                if entity and entity.identity_hash:
                    registry[entity_type.id][entity.identity_hash] = entity

        self.db.commit()

    def _upsert_entity(
        self,
        result: ExtractionResult,
        entity_type: EntityType,
        schema: SchemaVersion,
        source_file: SourceFile,
        registry: dict[uuid.UUID, dict[str, Entity]],
        types_by_id: dict[uuid.UUID, EntityType],
    ) -> Entity | None:
        identity_hash = _compute_identity_hash(result.data, entity_type)

        # Idempotent: same logical entity → merge data, don't duplicate
        if identity_hash:
            existing = self.db.scalar(
                select(Entity)
                .where(Entity.identity_hash == identity_hash)
                .where(Entity.entity_type_id == entity_type.id)
                .where(Entity.domain_id == schema.domain_id)
            )
            if existing:
                existing.data = {**existing.data, **result.data}
                logger.debug("Merged existing entity (hash=%s)", identity_hash[:8])
                return existing

        parent_entity_id = _resolve_parent(entity_type, registry, types_by_id)

        entity = Entity(
            domain_id=schema.domain_id,
            entity_type_id=entity_type.id,
            schema_version_id=schema.id,
            parent_entity_id=parent_entity_id,
            source_file_id=source_file.id,
            source_page_start=result.page_start,
            source_page_end=result.page_end,
            data=result.data,
            identity_hash=identity_hash,
        )
        self.db.add(entity)
        self.db.flush()
        return entity

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _get_or_create_source_file(
        self, file_hash: str, filename: str, size_bytes: int
    ) -> SourceFile:
        existing = self.db.scalar(
            select(SourceFile).where(SourceFile.file_hash == file_hash)
        )
        if existing:
            # Allow retry on previously failed files
            if existing.status == "failed":
                existing.status = "pending"
                existing.error_message = None
                self.db.commit()
            return existing

        domain = self._schema_svc.get_active_schema(self.domain_name)
        sf = SourceFile(
            domain_id=domain.domain_id,
            filename=filename,
            file_hash=file_hash,
            file_size_bytes=size_bytes,
            status="pending",
        )
        self.db.add(sf)
        self.db.commit()
        return sf


# ── Module-level pure functions ────────────────────────────────────────────────

def _compute_identity_hash(data: dict, entity_type: EntityType) -> str | None:
    """SHA-256 of sorted identifier field values. Returns None if no identifiers defined."""
    id_fields = [f for f in entity_type.field_definitions if f.is_identifier]
    if not id_fields:
        return None
    parts = sorted(f"{f.name}={data.get(f.name, '')}" for f in id_fields)
    raw = "|".join(parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _resolve_parent(
    entity_type: EntityType,
    registry: dict[uuid.UUID, dict[str, Entity]],
    types_by_id: dict[uuid.UUID, EntityType],
) -> uuid.UUID | None:
    """
    Links a child entity to its parent by looking up the in-session registry.
    When a single parent exists (common case: one File per document), links automatically.
    Multi-parent resolution is left for a dedicated cross-reference pass.
    """
    if not entity_type.parent_id:
        return None
    parent_entities = registry.get(entity_type.parent_id, {})
    if not parent_entities:
        return None
    if len(parent_entities) == 1:
        return next(iter(parent_entities.values())).id
    return None  # ambiguous — resolved in cross-reference pass


def _topological_order(entity_types: list[EntityType]) -> list[EntityType]:
    """Returns entity types with roots first so parents are always processed before children."""
    ordered: list[EntityType] = []
    seen: set[uuid.UUID] = set()

    def visit(et: EntityType) -> None:
        if et.id in seen:
            return
        if et.parent_id:
            parent = next((x for x in entity_types if x.id == et.parent_id), None)
            if parent:
                visit(parent)
        seen.add(et.id)
        ordered.append(et)

    for et in entity_types:
        visit(et)
    return ordered
