# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

A domain-agnostic, cited Knowledge Base Service. Stack: **FastAPI**, **Qdrant** (vector store), **PostgreSQL** (metadata/relational), **LlamaIndex** (RAG orchestration), **Pydantic** (data validation).

The service is in early development — `prompt.txt` defines the initial specification.

## Intended Architecture

- **API layer**: FastAPI with Pydantic models for request/response validation
- **RAG pipeline**: LlamaIndex for ingestion, chunking, embedding, and retrieval
- **Vector store**: Qdrant for semantic search over embedded chunks
- **Relational store**: PostgreSQL for document metadata, user data, and citation tracking
- **Citations**: Every response must include source references traceable back to ingested documents

## Development Commands

```bash
# Bootstrap the full stack (one command)
cp .env.example .env  # fill in secrets first
docker compose up --build

# Rebuild only the API after dependency changes
docker compose up --build api

# Run tests (local venv)
pytest
pytest tests/path/to/test_file.py::test_function_name -v
pytest --cov=app --cov-report=term-missing

# Reset everything including volumes
docker compose down -v
```

## Design Principles (from spec)

- **Clean, modular, production-ready code** — separate concerns across ingestion, retrieval, and API layers
- **Domain-agnostic** — the service should work for any document corpus without hardcoded domain logic
- **Cited responses** — every answer must be traceable to source chunks with metadata
- Prioritize error handling at integration boundaries (vector store, database, embedding API)
