from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: initialise DB connections, vector store clients, etc.
    yield
    # Shutdown: close connections cleanly


app = FastAPI(
    title="Knowledge Base Service",
    description="Domain-agnostic, cited knowledge base over unstructured documents.",
    version="0.1.0",
    debug=settings.debug,
    lifespan=lifespan,
)


@app.get("/health", tags=["ops"])
async def health() -> dict:
    return {"status": "ok"}
