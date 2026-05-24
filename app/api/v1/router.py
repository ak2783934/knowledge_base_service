from fastapi import APIRouter

from app.api.v1 import ingestion, query, schema_mgmt

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(schema_mgmt.router)
api_router.include_router(ingestion.router)
api_router.include_router(query.router)
