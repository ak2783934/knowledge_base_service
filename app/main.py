import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


def _build_llm():
    if settings.llm_provider == "openai":
        from llama_index.llms.openai import OpenAI
        logger.info("LLM provider: OpenAI (%s)", settings.openai_llm_model)
        return OpenAI(
            model=settings.openai_llm_model,
            temperature=0.0,
            api_key=settings.openai_api_key,
        )

    # Default: Ollama
    from llama_index.llms.ollama import Ollama
    logger.info(
        "LLM provider: Ollama (%s @ %s)",
        settings.ollama_llm_model,
        settings.ollama_base_url,
    )
    return Ollama(
        model=settings.ollama_llm_model,
        base_url=settings.ollama_base_url,
        request_timeout=settings.ollama_request_timeout,
        json_mode=True,   # required for structured_predict with Ollama
    )


def _build_embed_model():
    if settings.llm_provider == "openai":
        from llama_index.embeddings.openai import OpenAIEmbedding
        logger.info("Embed model: OpenAI (%s)", settings.openai_embed_model)
        return OpenAIEmbedding(
            model=settings.openai_embed_model,
            api_key=settings.openai_api_key,
        )

    # Default: Ollama
    from llama_index.embeddings.ollama import OllamaEmbedding
    logger.info(
        "Embed model: Ollama (%s @ %s)",
        settings.ollama_embed_model,
        settings.ollama_base_url,
    )
    return OllamaEmbedding(
        model_name=settings.ollama_embed_model,
        base_url=settings.ollama_base_url,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ────────────────────────────────────────────────────────────────
    from qdrant_client import QdrantClient

    app.state.llm = _build_llm()
    app.state.embed_model = _build_embed_model()
    app.state.qdrant = QdrantClient(
        host=settings.qdrant_host,
        port=settings.qdrant_port,
    )
    logger.info("Startup complete.")

    yield

    # ── Shutdown ───────────────────────────────────────────────────────────────
    app.state.qdrant.close()
    logger.info("Shutdown complete.")


app = FastAPI(
    title="Knowledge Base Service",
    description=(
        "Domain-agnostic, cited knowledge base. "
        "Upload documents → extract structured entities → ask cited questions."
    ),
    version="0.1.0",
    debug=settings.debug,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.get("/health", tags=["ops"])
async def health() -> dict:
    return {
        "status": "ok",
        "llm_provider": settings.llm_provider,
        "llm_model": (
            settings.ollama_llm_model
            if settings.llm_provider == "ollama"
            else settings.openai_llm_model
        ),
    }
