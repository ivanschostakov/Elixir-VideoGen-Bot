from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config import ASYNC_DB_URL
from src.database.enums import DEFAULT_POOL_RECYCLE_SECONDS


ENGINE_OPTIONS: dict[str, bool | int] = {
    "future": True,
    "pool_pre_ping": True,
    "pool_recycle": DEFAULT_POOL_RECYCLE_SECONDS,
}
engine = create_async_engine(ASYNC_DB_URL, **ENGINE_OPTIONS)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


@asynccontextmanager
async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
