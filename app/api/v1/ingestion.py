import logging

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Path, UploadFile
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_embed_model, get_llm, get_qdrant
from app.api.v1.schemas import FileStatusResponse, IndexResponse, IngestResponse
from app.config import get_settings
from app.db.models.ingestion_models import SourceFile
from app.ingestion.parser import is_supported
from app.ingestion.pipeline import IngestionPipeline
from app.retrieval.indexer import EntityIndexer
from app.services.schema_service import SchemaService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/domains/{domain}", tags=["ingestion"])


@router.post(
    "/ingest",
    status_code=202,
    response_model=IngestResponse,
    summary="Upload a file for ingestion",
    description=(
        "Accepts a PDF, CSV, or XLSX file and enqueues it for background processing. "
        "Returns immediately with the SourceFile record. Poll /files/{id} for status."
    ),
)
async def ingest_file(
    background_tasks: BackgroundTasks,
    domain: str = Path(..., description="Domain name (e.g. 'legal')"),
    file: UploadFile = File(..., description="PDF file to ingest"),
    db: Session = Depends(get_db),
    llm=Depends(get_llm),
):
    _require_active_schema(db, domain)

    filename = file.filename or "upload"
    if not is_supported(filename):
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type. Accepted: .pdf, .csv, .xlsx",
        )

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    # Check idempotency: if already completed, return existing record immediately
    import hashlib
    file_hash = hashlib.sha256(file_bytes).hexdigest()
    existing = db.scalar(select(SourceFile).where(SourceFile.file_hash == file_hash))
    if existing and existing.status == "completed":
        return IngestResponse(
            message="File already ingested. Returning existing record.",
            file=FileStatusResponse.model_validate(existing),
        )

    # Create the SourceFile row now so the caller has an ID to poll
    pipeline = IngestionPipeline(db=db, llm=llm, domain_name=domain)
    source_file = pipeline._get_or_create_source_file(
        file_hash=file_hash,
        filename=filename,
        size_bytes=len(file_bytes),
    )
    db.commit()

    # Heavy processing in background — creates its own DB session
    settings = get_settings()
    background_tasks.add_task(
        _run_ingestion_background,
        file_bytes=file_bytes,
        filename=filename,
        domain_name=domain,
        dsn=settings.postgres_dsn_sync,
        llm=llm,
    )

    return IngestResponse(
        message="File accepted. Processing in background.",
        file=FileStatusResponse.model_validate(source_file),
    )


@router.get(
    "/files",
    response_model=list[FileStatusResponse],
    summary="List all files for a domain",
)
def list_files(
    domain: str = Path(...),
    db: Session = Depends(get_db),
):
    from app.db.models.schema_models import Domain

    domain_row = db.scalar(select(Domain).where(Domain.name == domain))
    if not domain_row:
        raise HTTPException(status_code=404, detail=f"Domain '{domain}' not found.")

    files = db.scalars(
        select(SourceFile)
        .where(SourceFile.domain_id == domain_row.id)
        .order_by(SourceFile.created_at.desc())
    ).all()

    return [FileStatusResponse.model_validate(f) for f in files]


@router.get(
    "/files/{file_id}",
    response_model=FileStatusResponse,
    summary="Get ingestion status for a specific file",
)
def get_file_status(
    domain: str = Path(...),
    file_id: str = Path(...),
    db: Session = Depends(get_db),
):
    import uuid as _uuid

    try:
        fid = _uuid.UUID(file_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid file_id format.")

    source_file = db.get(SourceFile, fid)
    if not source_file:
        raise HTTPException(status_code=404, detail="File not found.")

    return FileStatusResponse.model_validate(source_file)


@router.post(
    "/index",
    response_model=IndexResponse,
    summary="Embed entities and push to Qdrant",
    description=(
        "Run after ingestion is complete. Embeds all entities for the domain "
        "and upserts them into the Qdrant vector store. Safe to re-run (idempotent)."
    ),
)
def index_domain(
    domain: str = Path(...),
    db: Session = Depends(get_db),
    qdrant=Depends(get_qdrant),
    embed_model=Depends(get_embed_model),
):
    _require_active_schema(db, domain)
    indexer = EntityIndexer(qdrant=qdrant, embed_model=embed_model)
    count = indexer.index_domain(db=db, domain_name=domain)
    return IndexResponse(domain=domain, entities_indexed=count)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _require_active_schema(db: Session, domain_name: str) -> None:
    svc = SchemaService(db)
    schema = svc.get_active_schema(domain_name)
    if not schema:
        raise HTTPException(
            status_code=404,
            detail=f"No active schema found for domain '{domain_name}'. Load a schema first.",
        )


def _run_ingestion_background(
    file_bytes: bytes,
    filename: str,
    domain_name: str,
    dsn: str,
    llm,
) -> None:
    """Runs the full ingestion pipeline in a background thread with its own DB session."""
    engine = create_engine(dsn)
    with Session(engine) as db:
        try:
            pipeline = IngestionPipeline(db=db, llm=llm, domain_name=domain_name)
            pipeline.ingest(file_bytes=file_bytes, filename=filename)
        except Exception:
            logger.exception("Background ingestion failed for file: %s", filename)
