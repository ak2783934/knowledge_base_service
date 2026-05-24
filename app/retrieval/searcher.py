import logging
import uuid
from collections import defaultdict

from llama_index.core.embeddings import BaseEmbedding
from qdrant_client import QdrantClient
from qdrant_client.models import FieldCondition, Filter, MatchValue
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.retrieval.indexer import COLLECTION_PREFIX, _entity_to_text
from app.retrieval.models import RetrievalResult, SearchQuery

logger = logging.getLogger(__name__)

# Standard RRF constant from the original paper (Cormack et al., 2009).
# Higher k = less aggressive penalisation of lower-ranked results.
RRF_K = 60

# RRF score thresholds for confidence labelling.
# With k=60: top-1 in both lists ≈ 0.0328, top-1 in one list ≈ 0.0164.
_CONF_HIGH = 0.025
_CONF_MED = 0.015


class HybridSearcher:
    """
    Implements hybrid search over the knowledge base:

    1. Semantic leg   — Qdrant cosine similarity (dense vectors)
    2. Lexical leg    — PostgreSQL full-text search (ts_rank on JSONB data)
    3. Fusion         — Reciprocal Rank Fusion (RRF) combines both ranked lists
    4. Scoped queries — both legs accept identical filters (entity_type, parent_entity_id)

    Results are returned as RetrievalResult objects containing text, citation
    info, and a confidence signal derived from the RRF score.
    """

    def __init__(self, db: Session, qdrant: QdrantClient, embed_model: BaseEmbedding):
        self.db = db
        self.qdrant = qdrant
        self.embed_model = embed_model

    # ── Public API ─────────────────────────────────────────────────────────────

    def search(self, query: SearchQuery) -> list[RetrievalResult]:
        """Runs hybrid search and returns RRF-fused results."""
        query_embedding = self.embed_model.get_text_embedding(query.text)

        semantic_hits = self._semantic_search(query, query_embedding)
        lexical_hits = self._lexical_search(query)

        fused = _reciprocal_rank_fusion(
            semantic_ranked=[h["entity_id"] for h in semantic_hits],
            lexical_ranked=[h["entity_id"] for h in lexical_hits],
        )

        # Build a lookup by entity_id from both legs for payload hydration
        payload_map: dict[str, dict] = {}
        for hit in semantic_hits:
            payload_map[hit["entity_id"]] = hit
        for hit in lexical_hits:
            payload_map.setdefault(hit["entity_id"], hit)

        # Semantic and lexical sets for confidence labelling
        semantic_ids = {h["entity_id"] for h in semantic_hits}
        lexical_ids = {h["entity_id"] for h in lexical_hits}

        results: list[RetrievalResult] = []
        for entity_id, rrf_score in sorted(fused.items(), key=lambda x: -x[1]):
            payload = payload_map.get(entity_id, {})
            in_s = entity_id in semantic_ids
            in_l = entity_id in lexical_ids
            confidence, reason = _confidence(rrf_score, in_s, in_l)

            results.append(
                RetrievalResult(
                    entity_id=uuid.UUID(entity_id),
                    entity_type=payload.get("entity_type_name", ""),
                    text=payload.get("text", ""),
                    source_file_id=uuid.UUID(payload["source_file_id"]) if payload.get("source_file_id") else None,
                    source_filename=payload.get("filename"),
                    page_start=payload.get("source_page_start"),
                    page_end=payload.get("source_page_end"),
                    rrf_score=rrf_score,
                    confidence=confidence,
                    confidence_reason=reason,
                    in_semantic=in_s,
                    in_lexical=in_l,
                )
            )

        return results[: query.top_k]

    def scoped_search(
        self,
        query_text: str,
        domain_name: str,
        entity_type: str,
        parent_entity_id: uuid.UUID,
        top_k: int = 10,
    ) -> list[RetrievalResult]:
        """
        Convenience wrapper for scoped queries.
        Example: 'Find all Notes within Case X'
            → entity_type='Note', parent_entity_id=<case_uuid>
        """
        return self.search(
            SearchQuery(
                text=query_text,
                domain_name=domain_name,
                entity_type=entity_type,
                parent_entity_id=parent_entity_id,
                top_k=top_k,
            )
        )

    # ── Semantic leg (Qdrant) ──────────────────────────────────────────────────

    def _semantic_search(self, query: SearchQuery, embedding: list[float]) -> list[dict]:
        collection = f"{COLLECTION_PREFIX}{query.domain_name}"
        try:
            self.qdrant.get_collection(collection)
        except Exception:
            logger.warning("Qdrant collection '%s' not found — skipping semantic leg", collection)
            return []

        qdrant_filter = _build_qdrant_filter(query.entity_type, query.parent_entity_id)

        hits = self.qdrant.search(
            collection_name=collection,
            query_vector=embedding,
            query_filter=qdrant_filter,
            limit=query.top_k * 2,  # over-fetch before RRF trim
            with_payload=True,
        )

        return [
            {
                "entity_id": hit.payload["entity_id"],
                "entity_type_name": hit.payload.get("entity_type_name", ""),
                "parent_entity_id": hit.payload.get("parent_entity_id"),
                "source_file_id": hit.payload.get("source_file_id"),
                "source_page_start": hit.payload.get("source_page_start"),
                "source_page_end": hit.payload.get("source_page_end"),
                "filename": hit.payload.get("filename"),
                "text": hit.payload.get("text", ""),
            }
            for hit in hits
        ]

    # ── Lexical leg (PostgreSQL full-text search) ──────────────────────────────

    def _lexical_search(self, query: SearchQuery) -> list[dict]:
        try:
            # plainto_tsquery is permissive: handles short/noisy queries gracefully
            rows = self.db.execute(
                text("""
                    SELECT
                        e.id::text                          AS entity_id,
                        et.name                             AS entity_type_name,
                        e.parent_entity_id::text            AS parent_entity_id,
                        e.source_file_id::text              AS source_file_id,
                        e.source_page_start,
                        e.source_page_end,
                        sf.filename,
                        e.data,
                        ts_rank(
                            to_tsvector('english', e.data::text),
                            plainto_tsquery('english', :query)
                        )                                   AS rank
                    FROM entities e
                    JOIN domains d       ON d.id  = e.domain_id
                    JOIN entity_types et ON et.id = e.entity_type_id
                    LEFT JOIN source_files sf ON sf.id = e.source_file_id
                    WHERE d.name = :domain_name
                      AND to_tsvector('english', e.data::text)
                          @@ plainto_tsquery('english', :query)
                      AND (:entity_type IS NULL OR et.name = :entity_type)
                      AND (:parent_id   IS NULL OR e.parent_entity_id = :parent_id::uuid)
                    ORDER BY rank DESC
                    LIMIT :limit
                """),
                {
                    "query":       query.text,
                    "domain_name": query.domain_name,
                    "entity_type": query.entity_type,
                    "parent_id":   str(query.parent_entity_id) if query.parent_entity_id else None,
                    "limit":       query.top_k * 2,
                },
            ).mappings().fetchall()
        except Exception:
            logger.warning("Lexical search failed — skipping", exc_info=True)
            return []

        return [
            {
                "entity_id":        row["entity_id"],
                "entity_type_name": row["entity_type_name"],
                "parent_entity_id": row["parent_entity_id"],
                "source_file_id":   row["source_file_id"],
                "source_page_start": row["source_page_start"],
                "source_page_end":   row["source_page_end"],
                "filename":         row["filename"],
                "text":             _entity_to_text({**dict(row), "entity_type_name": row["entity_type_name"]}),
            }
            for row in rows
        ]


# ── RRF + confidence (pure functions) ─────────────────────────────────────────

def _reciprocal_rank_fusion(
    semantic_ranked: list[str],
    lexical_ranked: list[str],
    k: int = RRF_K,
) -> dict[str, float]:
    """
    Reciprocal Rank Fusion.
    score(d) = Σ_r  1 / (k + rank_r(d))

    Documents appearing in only one list still receive a score from that list.
    Documents absent from a list contribute 0 from that list.
    """
    scores: dict[str, float] = defaultdict(float)
    for rank, entity_id in enumerate(semantic_ranked, start=1):
        scores[entity_id] += 1.0 / (k + rank)
    for rank, entity_id in enumerate(lexical_ranked, start=1):
        scores[entity_id] += 1.0 / (k + rank)
    return dict(scores)


def _confidence(
    rrf_score: float, in_semantic: bool, in_lexical: bool
) -> tuple[str, str]:
    if in_semantic and in_lexical:
        reason = "semantic + keyword"
        level = "high" if rrf_score >= _CONF_HIGH else "medium"
    elif in_semantic:
        reason = "semantic only"
        level = "medium" if rrf_score >= _CONF_MED else "low"
    else:
        reason = "keyword only"
        level = "medium" if rrf_score >= _CONF_MED else "low"
    return level, reason


def _build_qdrant_filter(
    entity_type: str | None,
    parent_entity_id: uuid.UUID | None,
) -> Filter | None:
    conditions = []
    if entity_type:
        conditions.append(
            FieldCondition(key="entity_type_name", match=MatchValue(value=entity_type))
        )
    if parent_entity_id:
        conditions.append(
            FieldCondition(key="parent_entity_id", match=MatchValue(value=str(parent_entity_id)))
        )
    return Filter(must=conditions) if conditions else None
