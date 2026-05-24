from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engines():
    s = get_settings()
    async_engine = create_async_engine(s.postgres_dsn, echo=s.debug, pool_pre_ping=True)
    sync_engine = create_engine(s.postgres_dsn_sync, echo=s.debug, pool_pre_ping=True)
    return async_engine, sync_engine


async_engine, sync_engine = _make_engines()

AsyncSessionLocal = sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)


async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
