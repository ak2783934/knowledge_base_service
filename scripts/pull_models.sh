#!/bin/bash
# Run once after first `docker compose up` to download the Ollama models.
# Models are cached in the ollama_data volume — only downloads on first run.

set -e

echo "Pulling LLM model: mistral:7b (~4 GB, please wait)..."
docker compose exec ollama ollama pull mistral:7b

echo "Pulling embedding model: nomic-embed-text (~274 MB)..."
docker compose exec ollama ollama pull nomic-embed-text

echo ""
echo "Done. Models are cached in the ollama_data Docker volume."
echo "You only need to run this once — they survive container restarts."
