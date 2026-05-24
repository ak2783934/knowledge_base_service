# Knowledge Base Service — Design Write-Up

---

## 1. Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                     Client / Frontend                            │
└──────────────────────────────┬───────────────────────────────────┘
                               │ HTTP/REST
┌──────────────────────────────▼───────────────────────────────────┐
│                    FastAPI  (port 8000)                          │
│  ┌─────────────────┐  ┌──────────────────┐  ┌─────────────────┐ │
│  │  Schema Mgmt    │  │    Ingestion     │  │  Query / Gen    │ │
│  │  POST /schemas  │  │  POST /ingest    │  │  POST /query    │ │
│  │  GET  /domains  │  │  GET  /files     │  │  POST /search   │ │
│  └────────┬────────┘  └────────┬─────────┘  └───────┬─────────┘ │
└───────────┼────────────────────┼────────────────────┼───────────┘
            │                   │  202 + background   │
            │                   │                     │
┌───────────▼───────────────────▼─────────────────────▼───────────┐
│                         PostgreSQL  (port 5432)                  │
│   domains · schema_versions · entity_types · field_definitions  │
│   entities · entity_relationships · source_files · parsed_pages │
└─────────────────────────────────────────────────────────────────┘

        Ingestion flow                       Query flow
        ─────────────                        ──────────
     ┌──────────────────┐              ┌──────────────────────┐
     │ PDF / CSV / XLSX │              │  Natural-language    │
     └────────┬─────────┘              │  question            │
              │                        └──────────┬───────────┘
     ┌────────▼─────────┐                        │
     │  Phase 1: Parse  │             ┌──────────▼───────────┐
     │  PyMuPDF / OCR   │             │   Hybrid Search      │
     │  CSV / XLSX rows │             │  ┌────────────────┐  │
     └────────┬─────────┘             │  │ Qdrant (dense) │  │
              │ cached                │  │ PG (lexical)   │  │
     ┌────────▼─────────┐             │  └────────────────┘  │
     │  Phase 2: Extract│             │  RRF Fusion          │
     │  LLM → entities  │             └──────────┬───────────┘
     │  identity hash   │                        │ top-k results
     └────────┬─────────┘             ┌──────────▼───────────┐
              │                       │  Ollama (llama3.2:3b)│
     ┌────────▼─────────┐             │  structured_predict  │
     │  Qdrant Index    │◄── embed ───│  citation validation │
     │  (port 6333)     │             └──────────────────────┘
     └──────────────────┘
```

**Key data flows:**
- Schema → PostgreSQL rows (meta-schema pattern, not DDL)
- Ingestion → `source_files` + `parsed_pages` (Phase 1) → `entities` (Phase 2)
- Index → entity rows embedded → Qdrant upserted
- Query → hybrid search → LLM generation → `GenerationResult` with inline citations

---

## 2. The Three Trickiest Decisions

### Decision 1 — Meta-schema over per-domain DDL tables

**The choice:** Store domain schemas as data rows (`entity_types`, `field_definitions`) rather than generating actual database tables with `CREATE TABLE` statements.

**Why:** Dynamic DDL needs a migration for every schema change, breaks Alembic's version graph, and makes the system code-aware of each domain. Meta-schema keeps the code fully domain-agnostic — a new domain is a JSON file, not a deployment. It also enables schema versioning: the old version is just an inactive row, and re-running extraction against a new version doesn't require a DB migration.

**Trade-off:** Entity data lives in a JSONB column (`entities.data`). Postgres can index JSONB, but ad-hoc SQL joins on specific fields are verbose and lose static type safety. For analytical workloads this would be painful; for a knowledge-base query surface it's acceptable.

---

### Decision 2 — Two-phase ingestion with parse cache

**The choice:** Separate PDF parsing/OCR (Phase 1) from LLM-driven extraction (Phase 2). Store the parsed page text in `parsed_pages` before running the LLM.

**Why:** Schema changes happen more often than documents change. If parsing and extraction were a single pass, a schema update would force re-OCRing every scanned document — the most expensive operation in the pipeline. With the cache, `re_extract()` reads from `parsed_pages` and skips Phase 1 entirely. Phase 1 failures also don't cascade: if OCR fails on page 3, pages 1-2 are still cached.

**Trade-off:** DB storage grows with page count (average ~2 KB/page of text). For a 500-page corpus this is trivial; at millions of pages it would require a TTL or cold storage tier.

---

### Decision 3 — Reciprocal Rank Fusion over score normalization

**The choice:** Combine Qdrant's cosine similarity scores with PostgreSQL's `ts_rank` scores using rank position only (`score += 1 / (60 + rank)`) rather than normalizing the raw scores into a common range.

**Why:** Cosine similarity (bounded 0–1) and `ts_rank` (unbounded float reflecting term frequency) have fundamentally different distributions. Any static normalization (`min-max`, `z-score`) requires knowing the distribution in advance — which changes with every document added. RRF is hyperparameter-free beyond the smoothing constant k=60 (the standard value from the original paper) and is proven to be robust across diverse relevance signals. The rank-based view also means an extremely high semantic score on a marginal match doesn't swamp a strong lexical hit.

**Trade-off:** RRF discards score magnitude information. A cosine similarity of 0.98 and 0.62 both get `1/61` from position 1 — the gap between them is invisible. This occasionally promotes mediocre matches when both legs agree on their rank order but disagree on confidence.

---

## 3. What I'd Do Differently With More Time

**Persistent session store.** The in-memory `SessionStore` is lost on every container restart. A Redis-backed session store would make conversation history survive deploys and horizontal scaling.

**Async ingestion queue.** FastAPI `BackgroundTasks` run in the same process and block the event loop for CPU-heavy work. A proper queue (Celery + Redis, or pg-based task table) would give retries, prioritization, dead-letter handling, and a real status webhook instead of polling.

**Structured LLM output hardening.** `llama3.2:3b` with `json_mode=True` occasionally produces malformed JSON for deeply nested schemas. A retry wrapper with exponential backoff + a simpler fallback prompt (asking for the answer as plain text, then re-parsing citations) would improve p95 reliability.

**Multi-parent entity resolution.** The current `_resolve_parent()` auto-links only when a single parent entity exists per document. When a document contains multiple cases (e.g. a docket sheet), child entities can't be linked to the right parent. A cross-reference pass after extraction — matching identifiers mentioned in child text back to parent identity hashes — would fix this.

**Confidence calibration.** Confidence scores come directly from the LLM's self-report (`confidence_score` field in `LLMCitedResponse`). Self-reported confidence is notoriously miscalibrated. A post-hoc calibration layer (Platt scaling against a held-out set) would make the confidence labels actually useful.

---

## 4. Known Breakpoints

| Scenario | What breaks | Mitigation in place |
|---|---|---|
| Document > ~80 pages | Page-window LLM context may exceed `llama3.2:3b`'s 128 K token window; later windows produce empty extractions | Log warning, continue; increase `page_window_size` or switch to larger model |
| Heavily degraded scans (< 150 DPI, pencil text) | Tesseract OCR returns noise; extractor sees garbage text | `is_ocr` flag + `char_count` exposed in API — operator can filter and re-submit |
| Schema identifier fields absent from document | `identity_hash = None`; every extraction of the same entity creates a duplicate | Only identifier-equipped entity types benefit from deduplication; log a warning |
| Ollama JSON mode + complex nested schema | `structured_predict` raises `ValidationError`; extraction window skipped | Per-window try/except with logging; other windows still succeed |
| Container restart during ingestion | `source_file.status` stuck at `parsing` or `extracting` | Re-upload same file: SHA-256 idempotency resets failed files to `pending` and retries |
| `session_store` in-memory | All conversation history lost on restart | Known limitation; use `/query` without `session_id` for stateless operation |
| CSV/XLSX with non-standard column names | LLM cannot map columns to schema fields without descriptions | Schema field `description` provides NL context; column names must be human-readable |
