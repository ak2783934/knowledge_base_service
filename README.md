# Knowledge Base Service

Domain-agnostic, cited knowledge base that turns unstructured documents into structured, queryable knowledge.

**Stack**: FastAPI · PostgreSQL · Qdrant · LlamaIndex · LangChain · PyMuPDF

---

## Prerequisites

- Docker ≥ 24.x
- Docker Compose ≥ 2.x

---

## One-Command Bootstrap

```bash
# 1. Clone and enter the repo
git clone <repo-url> && cd knowledge_base_service

# 2. Create your local env file
cp .env.example .env
# Edit .env — at minimum set OPENAI_API_KEY and a secure POSTGRES_PASSWORD

# 3. Start the full stack
docker compose up --build
```

Services will be available at:

| Service | URL |
|---|---|
| FastAPI (docs) | http://localhost:8000/docs |
| FastAPI (health) | http://localhost:8000/health |
| Qdrant dashboard | http://localhost:6333/dashboard |
| PostgreSQL | `localhost:5432` |

---

## Development Workflow

```bash
# Rebuild only the API container after dependency changes
docker compose up --build api

# Tail logs for a specific service
docker compose logs -f api

# Open a psql shell
docker compose exec postgres psql -U kb_user -d knowledge_base

# Stop and remove volumes (full reset)
docker compose down -v
```

---

## Running Tests

```bash
# Install deps locally (use a virtualenv)
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Run all tests
pytest

# Run a single test
pytest tests/path/to/test_file.py::test_function_name -v

# With coverage
pytest --cov=app --cov-report=term-missing
```

---

## Project Structure

```
knowledge_base_service/
├── app/
│   ├── main.py          # FastAPI app entry point
│   ├── config.py        # Pydantic settings (reads from .env)
│   └── ...              # ingestion/, retrieval/, api/ added per component
├── tests/
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

---

## Environment Variables

See `.env.example` for the full list. Required before first run:

| Variable | Description |
|---|---|
| `POSTGRES_PASSWORD` | PostgreSQL password |
| `OPENAI_API_KEY` | Used by LlamaIndex for embeddings |
