# Knowledge Base Service

Domain-agnostic, cited knowledge base that turns unstructured documents into structured, queryable knowledge with source citations.

**Stack**: FastAPI · PostgreSQL · Qdrant · LlamaIndex · Ollama · PyMuPDF / Tesseract

**LLM**: Runs fully locally via Ollama — no API keys required.

**Supported file types**: PDF (digital), PDF (scanned / OCR), CSV, XLSX

---

## Prerequisites

| Requirement | Notes |
|---|---|
| Docker ≥ 24.x | |
| Docker Compose ≥ 2.x | |
| ~6 GB free disk space | Ollama model downloads |
| ~6 GB RAM | For running mistral:7b |
| Python 3.11+ (local) | Only needed for seed data generation and running eval — not for the service itself |

---

## 1. First-Time Stack Setup

```bash
# Clone and enter the repo
git clone <repo-url> && cd knowledge_base_service

# Create your local env file
cp .env.example .env
# Open .env and set a secure POSTGRES_PASSWORD before continuing

# Start all services (API, PostgreSQL, Qdrant, Ollama)
docker compose up --build

# In a second terminal — pull Ollama models (one-time, ~4.3 GB total)
bash scripts/pull_models.sh
#   mistral:7b       — LLM for entity extraction + answer generation
#   nomic-embed-text — embeddings for semantic search (768 dims)
# Models are cached in the ollama_data Docker volume and survive restarts.

# Run database migrations
docker compose exec api alembic upgrade head

# Load the demo legal domain schema
python scripts/load_schema.py domain_schemas/legal_demo.json
```

Services now running:

| Service | URL |
|---|---|
| FastAPI interactive docs | http://localhost:8000/docs |
| FastAPI health check | http://localhost:8000/health |
| Qdrant dashboard | http://localhost:6333/dashboard |
| Ollama API | http://localhost:11434 |
| PostgreSQL | `localhost:5432` |

---

## 2. Load the Demo Dataset (Legal Domain)

The repo includes a seed-data generator that creates 10 synthetic legal documents:
- 6 digital PDFs (text-selectable)
- 2 scanned PDFs (image-only, processed via OCR)
- 1 CSV (case index spreadsheet)
- 1 XLSX (party registry)

```bash
# Step 1 — generate the 10 seed documents into data/seed/
#           (run locally, requires: pip install fpdf2 openpyxl Pillow)
python scripts/generate_seed_data.py

# Step 2 — ingest all seed documents (uploads + background extraction)
for f in data/seed/*; do
  curl -sX POST http://localhost:8000/api/v1/domains/legal/ingest \
       -F "file=@$f"
  echo
done

# Step 3 — poll a specific file until status = "completed"
#           (replace {file_id} with the id returned from the ingest call)
curl http://localhost:8000/api/v1/domains/legal/files/{file_id}

# Or list all files and their statuses at once
curl http://localhost:8000/api/v1/domains/legal/files

# Step 4 — embed entities and push to Qdrant (run once after all ingestion is done)
curl -X POST http://localhost:8000/api/v1/domains/legal/index
```

> **Why is indexing a separate step?**
> Ingestion (parse + LLM extract) writes structured entities into PostgreSQL.
> Indexing embeds those entities and pushes them to Qdrant for semantic search.
> They are decoupled so you can ingest many files in a batch and index once at the end.
> Any new documents added later require another `POST /index` call.

---

## 3. Querying

```bash
# Ask a cited question
curl -X POST http://localhost:8000/api/v1/domains/legal/query \
  -H "Content-Type: application/json" \
  -d '{"query": "What cases were dismissed in 2024?"}'

# Follow-up question in the same session (pass the session_id from the first response)
curl -X POST http://localhost:8000/api/v1/domains/legal/query \
  -H "Content-Type: application/json" \
  -d '{"query": "Who were the parties?", "session_id": "<session_id>"}'

# Semantic + lexical search only (no LLM generation — faster)
curl -X POST http://localhost:8000/api/v1/domains/legal/search \
  -H "Content-Type: application/json" \
  -d '{"query": "settlement agreement 2024", "top_k": 5}'

# Scope a query to a specific entity type
curl -X POST http://localhost:8000/api/v1/domains/legal/query \
  -H "Content-Type: application/json" \
  -d '{"query": "List all defendants", "entity_type": "Party"}'
```

Every answer includes:
- Inline citation markers `[1]`, `[2]` …
- `sources[]` with source filename, page range, and excerpt
- `confidence` label (`high` / `medium` / `low`) with a reason

---

## 4. Adding Your Own Documents

```bash
# Upload a PDF, CSV, or XLSX
curl -X POST http://localhost:8000/api/v1/domains/legal/ingest \
  -F "file=@/path/to/your/document.pdf"

# Returns 202 immediately with a file_id. Poll for status:
curl http://localhost:8000/api/v1/domains/legal/files/{file_id}
# status moves through: pending → parsing → parsed → extracting → completed

# Once completed, re-index to include the new entities in search
curl -X POST http://localhost:8000/api/v1/domains/legal/index
```

If a file is uploaded again (same content), it is a no-op — ingestion is idempotent via SHA-256 file hash.

---

## 5. Schema Management

```bash
# Load or update a domain schema from a JSON file
python scripts/load_schema.py domain_schemas/legal_demo.json

# Validate a schema without touching the database
python scripts/load_schema.py domain_schemas/legal_demo.json --dry-run

# View all domains and their active schema versions
curl http://localhost:8000/api/v1/domains

# View the full active schema for a domain (entity types, fields, hierarchy)
curl http://localhost:8000/api/v1/domains/legal/schema
```

When you update a schema, re-extraction from cached pages is supported in the pipeline (`IngestionPipeline.re_extract()`) but a dedicated API endpoint is not yet exposed. For now, re-ingest your documents after a schema version update.

---

## 6. Running the Eval

The eval set contains 18 ground-truth Q&A pairs covering the seed dataset.

```bash
# Requires: pip install httpx
# Stack must be running with seed data ingested and indexed.

python eval/run_eval.py                            # all 18 questions
python eval/run_eval.py --questions q01 q05 q10   # specific questions
python eval/run_eval.py --url http://localhost:8000 --out eval/results.json
```

Scores per question:
- **key_facts_score** — fraction of expected facts found in the answer
- **cited** — at least one source citation present
- **source_match** — correct source file cited
- **composite** — weighted aggregate (0.5 × key_facts + 0.2 × cited + 0.2 × source_match + 0.1 × sufficient)

---

## 7. Switching to OpenAI (optional)

If you have an OpenAI API key and prefer cloud-hosted models:

```bash
# In .env:
LLM_PROVIDER=openai
OPENAI_API_KEY=sk-...
OPENAI_LLM_MODEL=gpt-4o-mini        # or gpt-4o
OPENAI_EMBED_MODEL=text-embedding-3-small
```

Then rebuild the API and reset the Qdrant index (vector dimensions differ — 1536 vs 768):

```bash
docker compose up --build api
# Drop and recreate the Qdrant collection, then re-index:
curl -X POST http://localhost:8000/api/v1/domains/legal/index
```

No code changes required — the switch is config-only.

---

## 8. Development

```bash
# Rebuild only the API after code changes
docker compose up --build api

# Tail logs
docker compose logs -f api
docker compose logs -f ollama

# Open a psql shell
docker compose exec postgres psql -U kb_user -d knowledge_base

# Full reset — removes all data and downloaded Ollama models
docker compose down -v
```

### Database migrations

```bash
# Apply all pending migrations
docker compose exec api alembic upgrade head

# Auto-generate a migration after changing SQLAlchemy models
docker compose exec api alembic revision --autogenerate -m "describe the change"
```

### Running tests

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

pytest                                       # all tests
pytest -m "not integration" -v              # unit tests only (no running stack needed)
pytest tests/test_generation.py -v          # specific module
pytest --cov=app --cov-report=term-missing  # with coverage
```

---

## Environment Variables

Copy `.env.example` to `.env` and edit before starting. The only required change is `POSTGRES_PASSWORD`.

| Variable | Default | Description |
|---|---|---|
| `POSTGRES_PASSWORD` | — | **Required.** Set a strong password. |
| `LLM_PROVIDER` | `ollama` | `ollama` (local, free) or `openai` |
| `OLLAMA_LLM_MODEL` | `mistral:7b` | Any model pulled into Ollama |
| `OLLAMA_EMBED_MODEL` | `nomic-embed-text` | Embedding model (768 dims) |
| `OLLAMA_REQUEST_TIMEOUT` | `120.0` | Seconds — increase for slow machines |
| `OPENAI_API_KEY` | — | Only needed if `LLM_PROVIDER=openai` |
| `OPENAI_LLM_MODEL` | `gpt-4o-mini` | Only used if `LLM_PROVIDER=openai` |
| `OPENAI_EMBED_MODEL` | `text-embedding-3-small` | Only used if `LLM_PROVIDER=openai` |
| `DEBUG` | `false` | Set `true` for verbose FastAPI logs |
| `LOG_LEVEL` | `INFO` | Python log level |
| `CORS_ORIGINS` | `[...]` | Allowed origins for browser requests |
