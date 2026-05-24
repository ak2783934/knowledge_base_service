# End-to-End Testing Guide

Follow these steps in order. Each phase builds on the previous one.

**Time estimate:**
- Stack setup: ~3–5 min (one-time Docker build)
- Seed data ingestion: ~2–5 min total (GPT-4o-mini is fast)
- Querying: instant once indexed

---

## Phase 0 — Check Prerequisites

Open a terminal and verify each of these:

```bash
# Docker
docker --version
# Expected: Docker version 24.x or higher

docker compose version
# Expected: Docker Compose version v2.x or higher

# Python (needed locally only for seed generation and eval)
python3 --version
# Expected: Python 3.11 or higher

# curl (for API calls)
curl --version
```

If Docker is not running, start Docker Desktop first and wait for it to show "Running".

You also need an **OpenAI API key**. Get one at platform.openai.com → API keys. A $5 credit covers this entire demo many times over.

---

## Phase 1 — Configure Environment

```bash
# Copy the example env file
cp .env.example .env
```

Open `.env` in any text editor and set these two values:

```
POSTGRES_PASSWORD=your_password_here
OPENAI_API_KEY=sk-...your-key-here...
```

Everything else can stay as-is.

> **Never commit `.env`** — it is gitignored. Keep your API key out of `.env.example` and any other tracked files.

---

## Phase 2 — Start the Docker Stack

```bash
docker compose up --build
```

This starts three services: **API** (FastAPI), **PostgreSQL**, and **Qdrant**.

Wait until you see log lines like these before moving on:
```
kb_api      | INFO:     Application startup complete.
kb_qdrant   | ... Qdrant gRPC listening on 0.0.0.0:6334
```

This takes 2–3 minutes on first run (Docker builds the image).

> **Keep this terminal open.** Open a new terminal for all remaining steps.

---

## Phase 3 — Initialize the Database

Run these in your **second terminal**:

```bash
# Run database migrations (creates all tables)
docker compose exec api alembic upgrade head
```

**Expected output:**
```
INFO  [alembic.runtime.migration] Running upgrade  -> 001, initial schema
INFO  [alembic.runtime.migration] Running upgrade 001 -> 002, source files and lineage
```

```bash
# Load the legal domain schema
docker compose exec api python scripts/load_schema.py domain_schemas/legal_demo.json
```

**Expected output:**
```
✓ Loaded: legal v1.0.0 (id=...)
  Status: active

  Entity hierarchy:
  File (5 fields)  [id: file_number]
  └─ Case (7 fields)  [id: case_number]
     └─ Party (5 fields)
     └─ Note (4 fields)
```

---

## Phase 4 — Install Local Python Dependencies

These are needed only on your local machine for seed generation and eval. They are **not** installed inside Docker.

```bash
pip3 install fpdf2 openpyxl Pillow httpx
```

Or if you prefer a virtual environment:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install fpdf2 openpyxl Pillow httpx
```

---

## Phase 5 — Generate Seed Documents

```bash
python3 scripts/generate_seed_data.py
```

This creates 10 synthetic legal documents in `data/seed/`:

**Expected output:**
```
  [digital] smith_v_jones_2024.pdf
  [digital] doe_v_state_2024.pdf
  [digital] techcorp_merger_2024.pdf
  [digital] riverside_property_2023.pdf
  [digital] henderson_custody_2024.pdf
  [digital] warren_appeals_2023.pdf
  [scanned] estate_probate_1998.pdf
  [scanned] metro_bankruptcy_2022.pdf
  [csv]     case_index_q3_2024.csv
  [xlsx]    party_registry_2024.xlsx

Generated 10 files in .../data/seed/
```

Verify the files are there:
```bash
ls -lh data/seed/
```

---

## Phase 6 — Ingest All Documents

Upload each file to the API. It returns 202 immediately and processes in the background using OpenAI.

```bash
for f in data/seed/*; do
  echo "Uploading: $f"
  curl -sX POST http://localhost:8000/api/v1/domains/legal/ingest \
       -F "file=@$f" | python3 -m json.tool
  echo "---"
done
```

Each response will look like:
```json
{
  "message": "File accepted. Processing in background.",
  "file": {
    "id": "abc123...",
    "filename": "smith_v_jones_2024.pdf",
    "status": "pending",
    ...
  }
}
```

---

## Phase 7 — Wait for Ingestion to Complete

Ingestion runs in the background. Each file goes through:
`pending → parsing → parsed → extracting → completed`

The **extracting** step calls OpenAI (GPT-4o-mini) — expect **10–30 seconds per file**. All 10 files should complete within **2–5 minutes**.

Check the status of all files:

```bash
curl -s http://localhost:8000/api/v1/domains/legal/files | python3 - <<'PY'
import json, sys
files = json.load(sys.stdin)
print(f"{'Filename':<45} {'Status':<12}")
print('-' * 60)
for f in files:
    print(f"{f['filename']:<45} {f['status']:<12}")
print()
statuses = [f['status'] for f in files]
print(f"Total: {len(files)} | completed: {statuses.count('completed')} | pending/processing: {len([s for s in statuses if s != 'completed'])}")
PY
```

Wait until **all 10 files** show `completed` before moving to the next phase.

> **If a file shows `failed`:** Check its error message:
> ```bash
> curl -s http://localhost:8000/api/v1/domains/legal/files | \
>   python3 -c "import json,sys; [print(f['filename'], '→', f.get('error_message')) for f in json.load(sys.stdin) if f['status']=='failed']"
> ```
> Re-uploading a failed file will retry it automatically.

---

## Phase 8 — Index Entities into Qdrant

Once all files are `completed`, embed entities and push them to Qdrant for semantic search:

```bash
curl -X POST http://localhost:8000/api/v1/domains/legal/index
```

**Expected output:**
```json
{
  "domain": "legal",
  "entities_indexed": 92
}
```

The exact number may vary slightly. This step is fast (a few seconds) and can be re-run safely at any time.

> **Important:** Any time you add new documents after this point, run this again after ingestion completes.

---

## Phase 9 — Run Your First Query

```bash
curl -X POST http://localhost:8000/api/v1/domains/legal/query \
  -H "Content-Type: application/json" \
  -d '{"query": "What cases were dismissed in 2024?"}' | python3 -m json.tool
```

The response includes:
- `answer` — cited answer with `[1]`, `[2]` markers
- `sources` — list of source files with page ranges and excerpts
- `confidence` — high / medium / low
- `session_id` — use this for follow-up questions

**Try a follow-up question** (copy `session_id` from above):

```bash
curl -X POST http://localhost:8000/api/v1/domains/legal/query \
  -H "Content-Type: application/json" \
  -d '{"query": "Who were the parties in that case?", "session_id": "<paste-session-id-here>"}' | python3 -m json.tool
```

**More example queries to try:**
```bash
# Simple fact lookup
curl -sX POST http://localhost:8000/api/v1/domains/legal/query \
  -H "Content-Type: application/json" \
  -d '{"query": "Who is the judge in the Smith v. Jones case?"}' | python3 -m json.tool

# Cross-document aggregation
curl -sX POST http://localhost:8000/api/v1/domains/legal/query \
  -H "Content-Type: application/json" \
  -d '{"query": "List all pending cases"}' | python3 -m json.tool

# Fact from a scanned document (uses OCR)
curl -sX POST http://localhost:8000/api/v1/domains/legal/query \
  -H "Content-Type: application/json" \
  -d '{"query": "What was the total estate value in the Whitfield probate case?"}' | python3 -m json.tool

# Fact from the CSV spreadsheet
curl -sX POST http://localhost:8000/api/v1/domains/legal/query \
  -H "Content-Type: application/json" \
  -d '{"query": "What court is handling the Park v. City of Oakland case?"}' | python3 -m json.tool
```

---

## Phase 10 — Explore the API Docs

Open in your browser: **http://localhost:8000/docs**

From there you can explore and call all endpoints interactively — no curl needed.

Also available:
- **Qdrant dashboard** (vector store): http://localhost:6333/dashboard
- **Health check**: http://localhost:8000/health

---

## Phase 11 — Run the Eval Suite (Optional)

Runs all 18 ground-truth questions and scores the answers automatically.

```bash
# Make sure httpx is installed (done in Phase 4)
python3 eval/run_eval.py
```

Results are saved to `eval/results.json`.

To run specific questions only:
```bash
python3 eval/run_eval.py --questions q01 q02 q10
```

---

## Resetting Everything

To start completely fresh:

```bash
# Removes all containers and volumes (database + Qdrant data)
docker compose down -v
```

Then start again from Phase 2.

To reset only ingestion data (keeps the stack running):
```bash
docker compose exec postgres psql -U kb_user -d knowledge_base \
  -c "DELETE FROM parsed_pages; DELETE FROM entities; DELETE FROM source_files;"
```

---

## Quick Reference

| What | Command |
|---|---|
| Start stack | `docker compose up --build` |
| Stop stack | `Ctrl+C` then `docker compose down` |
| View API logs | `docker compose logs -f api` |
| Check all file statuses | `curl -s http://localhost:8000/api/v1/domains/legal/files \| python3 -m json.tool` |
| Re-index after new uploads | `curl -X POST http://localhost:8000/api/v1/domains/legal/index` |
| Open API docs | http://localhost:8000/docs |
