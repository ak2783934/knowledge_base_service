import logging

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_embed_model, get_llm, get_qdrant
from app.api.v1.schemas import QueryRequest, QueryResponse, SearchResponse, SearchResultItem
from app.generation.chain import GenerationChain
from app.retrieval.models import SearchQuery
from app.retrieval.searcher import HybridSearcher
from app.retrieval.session import session_store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/domains/{domain}", tags=["query"])


@router.post(
    "/query",
    response_model=QueryResponse,
    summary="Ask a natural language question and get a cited answer",
    description=(
        "Runs hybrid search (semantic + keyword) over the domain's knowledge base, "
        "then generates a cited answer using the LLM. "
        "Pass session_id from a previous response to continue a conversation."
    ),
)
def query(
    body: QueryRequest,
    domain: str = Path(...),
    db: Session = Depends(get_db),
    llm=Depends(get_llm),
    qdrant=Depends(get_qdrant),
    embed_model=Depends(get_embed_model),
):
    _require_domain(db, domain)

    # Resolve or create session (enables follow-up questions)
    session = session_store.get_or_create(
        session_id=body.session_id,
        domain_name=domain,
    )

    # Hybrid retrieval
    search_query = SearchQuery(
        text=body.query,
        domain_name=domain,
        entity_type=body.entity_type,
        parent_entity_id=body.parent_entity_id,
        top_k=body.top_k,
    )
    searcher = HybridSearcher(db=db, qdrant=qdrant, embed_model=embed_model)
    results = searcher.search(search_query)

    # Cited generation
    chain = GenerationChain(llm=llm)
    generation_result = chain.generate(
        query=body.query,
        results=results,
        session=session,
    )

    return generation_result


@router.post(
    "/search",
    response_model=SearchResponse,
    summary="Hybrid search without answer generation",
    description=(
        "Returns ranked retrieved entities without calling the LLM. "
        "Useful for browsing, debugging retrieval quality, or building custom UIs."
    ),
)
def search(
    body: QueryRequest,
    domain: str = Path(...),
    db: Session = Depends(get_db),
    qdrant=Depends(get_qdrant),
    embed_model=Depends(get_embed_model),
):
    _require_domain(db, domain)

    search_query = SearchQuery(
        text=body.query,
        domain_name=domain,
        entity_type=body.entity_type,
        parent_entity_id=body.parent_entity_id,
        top_k=body.top_k,
    )
    searcher = HybridSearcher(db=db, qdrant=qdrant, embed_model=embed_model)
    results = searcher.search(search_query)

    return SearchResponse(
        results=[
            SearchResultItem(
                entity_id=r.entity_id,
                entity_type=r.entity_type,
                text=r.text,
                source_filename=r.source_filename,
                page_start=r.page_start,
                page_end=r.page_end,
                rrf_score=r.rrf_score,
                confidence=r.confidence,
                confidence_reason=r.confidence_reason,
            )
            for r in results
        ],
        total=len(results),
        domain=domain,
        query=body.query,
    )


# ── Helpers ────────────────────────────────────────────────────────────────────

def _require_domain(db: Session, domain_name: str) -> None:
    from sqlalchemy import select
    from app.db.models.schema_models import Domain

    domain = db.scalar(select(Domain).where(Domain.name == domain_name))
    if not domain:
        raise HTTPException(status_code=404, detail=f"Domain '{domain_name}' not found.")
