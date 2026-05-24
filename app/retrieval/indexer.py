import logging
import uuid

from llama_index.core.embeddings import BaseEmbedding
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

COLLECTION_PREFIX = "kb_"
UPSERT_BATCH_SIZE = 64  # keep memory bounded on large corpora

# Vector dimensions by model — must match whatever embed_model is configured.
# Qdrant collections are created with this size; changing it requires deleting
# and recreating the collection (run: docker compose exec api python scripts/reset_index.py)
VECTOR_DIM_BY_MODEL: dict[str, int] = {
    "nomic-embed-text": 768,
    "mxbai-embed-large": 1024,
    "all-minilm": 384,
    "text-embedding-3-small": 1536,
    "text-embedding-ada-002": 1536,
}
_DEFAULT_VECTOR_DIM = 768  # matches nomic-embed-text (Ollama default)


class EntityIndexer:
    """
    Converts extracted Entity rows into dense vector embeddings and upserts
    them into Qdrant. Idempotent: upserting the same entity ID overwrites
    the previous point.

    Payload stored per point (used by Searcher for filtering and result hydration):
        entity_id, domain_id, entity_type_id, entity_type_name,
        parent_entity_id, source_file_id, source_page_start, source_page_end,
        filename, text (serialized entity data)
    """

    def __init__(self, qdrant: QdrantClient, embed_model: BaseEmbedding, vector_dim: int | None = None):
        self.qdrant = qdrant
        self.embed_model = embed_model
        # Resolve vector dim from model name if not explicitly passed
        model_name = getattr(embed_model, "model_name", getattr(embed_model, "model", ""))
        self._vector_dim = vector_dim or VECTOR_DIM_BY_MODEL.get(model_name, _DEFAULT_VECTOR_DIM)
        logger.info("Vector dimension: %d (model: %s)", self._vector_dim, model_name)

    def index_domain(self, db: Session, domain_name: str) -> int:
        """Embeds and indexes all entities for a domain. Returns point count."""
        rows = self._fetch_entities(db, domain_name)
        if not rows:
            logger.info("No entities to index for domain '%s'", domain_name)
            return 0

        collection = f"{COLLECTION_PREFIX}{domain_name}"
        self._ensure_collection(collection)

        total = 0
        for batch in _batched(rows, UPSERT_BATCH_SIZE):
            texts = [_entity_to_text(r) for r in batch]
            embeddings = self.embed_model.get_text_embedding_batch(texts, show_progress=False)

            points = [
                PointStruct(
                    id=str(r["entity_id"]),
                    vector=emb,
                    payload={
                        "entity_id":        str(r["entity_id"]),
                        "domain_id":        str(r["domain_id"]),
                        "entity_type_id":   str(r["entity_type_id"]),
                        "entity_type_name": r["entity_type_name"],
                        "parent_entity_id": str(r["parent_entity_id"]) if r["parent_entity_id"] else None,
                        "source_file_id":   str(r["source_file_id"]) if r["source_file_id"] else None,
                        "source_page_start": r["source_page_start"],
                        "source_page_end":   r["source_page_end"],
                        "filename":         r["filename"],
                        "text":             texts[i],
                    },
                )
                for i, (r, emb) in enumerate(zip(batch, embeddings))
            ]
            self.qdrant.upsert(collection_name=collection, points=points)
            total += len(points)
            logger.debug("Indexed batch of %d entities", len(points))

        logger.info("Indexed %d entities for domain '%s'", total, domain_name)
        return total

    def index_entities_by_ids(
        self, db: Session, domain_name: str, entity_ids: list[uuid.UUID]
    ) -> int:
        """Indexes a specific subset of entities (used after partial re-extraction)."""
        if not entity_ids:
            return 0
        rows = self._fetch_entities(db, domain_name, entity_ids=entity_ids)
        collection = f"{COLLECTION_PREFIX}{domain_name}"
        self._ensure_collection(collection)

        texts = [_entity_to_text(r) for r in rows]
        embeddings = self.embed_model.get_text_embedding_batch(texts, show_progress=False)
        points = [
            PointStruct(
                id=str(r["entity_id"]),
                vector=emb,
                payload={
                    "entity_id":        str(r["entity_id"]),
                    "entity_type_name": r["entity_type_name"],
                    "parent_entity_id": str(r["parent_entity_id"]) if r["parent_entity_id"] else None,
                    "source_file_id":   str(r["source_file_id"]) if r["source_file_id"] else None,
                    "source_page_start": r["source_page_start"],
                    "source_page_end":   r["source_page_end"],
                    "filename":         r["filename"],
                    "text":             texts[i],
                },
            )
            for i, (r, emb) in enumerate(zip(rows, embeddings))
        ]
        self.qdrant.upsert(collection_name=collection, points=points)
        return len(points)

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _ensure_collection(self, collection_name: str) -> None:
        try:
            self.qdrant.get_collection(collection_name)
        except Exception:
            self.qdrant.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(size=self._vector_dim, distance=Distance.COSINE),
            )
            # Payload indexes for fast filtered search
            from qdrant_client.models import PayloadSchemaType
            for field in ("entity_type_name", "parent_entity_id", "source_file_id"):
                self.qdrant.create_payload_index(
                    collection_name=collection_name,
                    field_name=field,
                    field_schema=PayloadSchemaType.KEYWORD,
                )
            logger.info("Created Qdrant collection: %s", collection_name)

    @staticmethod
    def _fetch_entities(
        db: Session,
        domain_name: str,
        entity_ids: list[uuid.UUID] | None = None,
    ) -> list[dict]:
        id_filter = (
            "AND e.id = ANY(:entity_ids)" if entity_ids else ""
        )
        rows = db.execute(
            text(f"""
                SELECT
                    e.id            AS entity_id,
                    e.domain_id,
                    e.entity_type_id,
                    e.data,
                    e.parent_entity_id,
                    e.source_file_id,
                    e.source_page_start,
                    e.source_page_end,
                    et.name         AS entity_type_name,
                    sf.filename
                FROM entities e
                JOIN domains d       ON d.id  = e.domain_id
                JOIN entity_types et ON et.id = e.entity_type_id
                LEFT JOIN source_files sf ON sf.id = e.source_file_id
                WHERE d.name = :domain_name
                {id_filter}
            """),
            {
                "domain_name": domain_name,
                **({"entity_ids": [str(i) for i in entity_ids]} if entity_ids else {}),
            },
        ).mappings().fetchall()
        return [dict(r) for r in rows]


# ── Module-level pure helpers ──────────────────────────────────────────────────

def _entity_to_text(row: dict) -> str:
    """
    Serializes an entity's data dict into a human-readable string for embedding.
    Example:
        [Case]
        Case Number: C-2024-001
        Case Title: Smith v. Jones
        Case Type: civil
    """
    lines = [f"[{row['entity_type_name']}]"]
    for key, value in (row.get("data") or {}).items():
        if value is not None and str(value).strip():
            label = key.replace("_", " ").title()
            lines.append(f"{label}: {value}")
    return "\n".join(lines)


def _batched(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i : i + size]
