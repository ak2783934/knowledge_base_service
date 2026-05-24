#!/bin/bash
# Pull the required Ollama models into your local (native) Ollama installation.
# Ollama must be running natively — do NOT run this inside Docker.
# Models are cached in ~/.ollama/models and survive restarts.

set -e

echo "Pulling LLM model: llama3.2:3b (~2 GB, please wait)..."
ollama pull llama3.2:3b

echo "Pulling embedding model: nomic-embed-text (~274 MB)..."
ollama pull nomic-embed-text

echo ""
echo "Done. Models are cached in ~/.ollama/models."
echo "You only need to run this once — they survive restarts."
