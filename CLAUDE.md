# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Domain-agnostic, cited Knowledge Base Service: unstructured documents (PDF, scanned PDF, CSV, XLSX) → structured, queryable knowledge with source citations.

**Stack**: FastAPI · PostgreSQL · Qdrant · LlamaIndex · Ollama (llama3.2:3b + nomic-embed-text) · PyMuPDF / Tesseract

LLM runs fully locally via Ollama — no API keys required. Provider can be switched to OpenAI via `.env`.

## Architecture at a Glance

```
Schema (meta-schema in PG rows) → Ingestion (Phase 1: parse, Phase 2: LLM extract)
  → Entities (PG JSONB) → Index (Qdrant dense vectors)
  → Query (hybrid RRF) → Generation (Ollama structured_predict) → cited answer
```

- `app/ingestion/` — parser (PDF/OCR/CSV/XLSX), extractor (LLM → entities), pipeline orchestrator
- `app/retrieval/` — indexer (embed → Qdrant), searcher (hybrid RRF), session store (in-memory)
- `app/generation/` — chain (context selection → LLM → citation validation), prompts (from YAML)
- `app/api/v1/` — schema_mgmt, ingestion, query routers; deps.py for request-scoped resources
- `app/services/` — schema_service (load/version/hierarchy)
- `pipeline_config.yaml` — prompts, thresholds, model names (no code change needed to tune)

## Common Commands

```bash
# First-time setup
cp .env.example .env                                          # set POSTGRES_PASSWORD
docker compose up --build
bash scripts/pull_models.sh                                   # downloads ~4.3 GB of Ollama models (one-time)
docker compose exec api alembic upgrade head
python scripts/load_schema.py domain_schemas/legal_demo.json  # loads demo legal schema

# Generate and ingest seed documents
python scripts/generate_seed_data.py           # creates data/seed/ (requires fpdf2, openpyxl, Pillow)
for f in data/seed/*; do
  curl -sX POST http://localhost:8000/api/v1/domains/legal/ingest -F "file=@$f"; echo
done
curl -X POST http://localhost:8000/api/v1/domains/legal/index  # embed + push to Qdrant

# Development
docker compose up --build api                  # rebuild API only after code changes
pytest                                         # all tests
pytest -m "not integration" -v                 # unit tests (no running stack)
pytest --cov=app --cov-report=term-missing

# Alembic migrations
docker compose exec api alembic upgrade head
docker compose exec api alembic revision --autogenerate -m "describe change"

# Eval
python eval/run_eval.py                        # requires running stack with seed data ingested
python eval/run_eval.py --questions q01 q05   # run specific questions only

# Reset
docker compose down -v                         # removes all data + downloaded models
```

## Key Design Decisions

**Meta-schema (not DDL)**: Domain schemas stored as PG rows (`entity_types`, `field_definitions`), not as generated tables. Enables versioning and domain-agnostic code. Entity data lives in `entities.data JSONB`.

**Two-phase ingestion**: Phase 1 (parse) cached in `parsed_pages`; Phase 2 (LLM extract) reads from cache. Schema changes re-run Phase 2 only — no re-OCR. `IngestionPipeline.re_extract()` triggers Phase 2 only.

**Hybrid search + RRF**: Qdrant (semantic) + PostgreSQL full-text (`plainto_tsquery`) fused via Reciprocal Rank Fusion (`k=60`). Avoids cosine/ts_rank score incompatibility.

**Structured LLM output**: `llm.structured_predict(LLMCitedResponse, ...)` with `json_mode=True` (Ollama). Two-layer citation validation: LLM must declare index in `citations_used` AND use `[n]` marker in answer text.

**File type dispatch**: `app/ingestion/parser.get_parser(filename)` dispatches to `DocumentParser` (PDF), `CSVParser`, or `XLSXParser` based on extension.

## Deliverables Status

| Deliverable | Status | Location |
|---|---|---|
| Runnable service | ✅ | docker-compose.yml, README.md |
| Demo schema | ✅ | domain_schemas/legal_demo.json |
| Seed data (10 docs) | ✅ | scripts/generate_seed_data.py → data/seed/ |
| Eval set (18 Q&A) | ✅ | eval/ground_truth.json |
| Eval scoring script | ✅ | eval/run_eval.py |
| Design write-up | ✅ | DESIGN.md |
