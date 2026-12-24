from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """SQLAlchemy 2.0 declarative base class."""


def create_engine_and_sessionmaker(
    database_url: str,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create async SQLAlchemy engine and session factory."""
    engine = create_async_engine(
        database_url,
        pool_pre_ping=True,
        future=True,
    )
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    return engine, session_factory


async def init_db_models(engine: AsyncEngine) -> None:
    """Create database tables if they do not yet exist."""
    from app.models import conversation  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if conn.dialect.name == "postgresql":
            await conn.execute(
                text(
                    "ALTER TABLE IF EXISTS documents ADD COLUMN IF NOT EXISTS catalog jsonb"
                )
            )
            # create_all only creates missing tables. Preserve pre-RAG messages.
            await conn.execute(
                text("ALTER TABLE messages ADD COLUMN IF NOT EXISTS citations JSON")
            )


async def check_database_health(session: AsyncSession) -> bool:
    """Verify database connectivity via a lightweight query."""
    try:
        await session.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


async def yield_db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession, None]:
    """Yield a transactional async database session."""
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
