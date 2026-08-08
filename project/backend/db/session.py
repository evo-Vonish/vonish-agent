"""Database session management for the Agent system."""

from __future__ import annotations

from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from core.config import settings
from core.logging import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Engine & Session Factory
# ---------------------------------------------------------------------------

_engine: AsyncEngine | None = None
_async_session_maker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    """Get or create the async database engine."""
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.async_database_url,
            echo=False,
            pool_size=10,
            max_overflow=20,
            pool_pre_ping=True,
            pool_recycle=300,
        )
    return _engine


def get_session_maker() -> async_sessionmaker[AsyncSession]:
    """Get or create the async session maker."""
    global _async_session_maker
    if _async_session_maker is None:
        _async_session_maker = async_sessionmaker(
            bind=get_engine(),
            expire_on_commit=False,
            autoflush=False,
            autocommit=False,
        )
    return _async_session_maker


# ---------------------------------------------------------------------------
# Dependency for FastAPI
# ---------------------------------------------------------------------------

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency: yield an async database session.

    Usage:
        @router.get("/items")
        async def list_items(db: AsyncSession = Depends(get_db)):
            ...
    """
    session_maker = get_session_maker()
    async with session_maker() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
        finally:
            await session.close()


# ---------------------------------------------------------------------------
# Database Initialization
# ---------------------------------------------------------------------------

async def init_db() -> None:
    """Initialize the database by creating all tables.

    Note: In production, use Alembic migrations instead.
    """
    from db.models import Base

    engine = get_engine()
    async with engine.begin() as conn:
        logger.info("Creating database tables...")
        await conn.run_sync(Base.metadata.create_all)
        await _run_lightweight_migrations(conn)
        logger.info("Database tables created.")


async def _run_lightweight_migrations(conn) -> None:
    """Additive, idempotent column migrations for environments without Alembic.

    ``create_all`` only creates missing tables; it never ALTERs an existing one,
    so a newly-added column on a pre-existing table must be added by hand. Each
    step checks the live schema first and is safe to run on every startup.
    """
    from sqlalchemy import inspect as sa_inspect, text

    def _columns(sync_conn, table: str) -> set[str]:
        try:
            return {c["name"] for c in sa_inspect(sync_conn).get_columns(table)}
        except Exception:
            return set()

    cols = await conn.run_sync(_columns, "conversations")
    if cols and "mode" not in cols:
        logger.info("Migrating: adding conversations.mode column (default 'chat')")
        await conn.execute(
            text("ALTER TABLE conversations ADD COLUMN mode VARCHAR(20) DEFAULT 'chat'")
        )
        try:
            await conn.execute(text("UPDATE conversations SET mode = 'chat' WHERE mode IS NULL"))
        except Exception:  # pragma: no cover - best effort backfill
            pass
    try:
        await conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_conversations_mode ON conversations (mode)")
        )
    except Exception as exc:  # pragma: no cover - non-fatal
        logger.debug(f"mode index create skipped: {exc}")

    # The first ZITADEL deployment stored only ``subject``. Preserve those
    # sessions while adding the provider namespace needed by the generic OIDC
    # boundary. A default keeps this additive migration SQLite/Postgres-safe.
    session_cols = await conn.run_sync(_columns, "account_sessions")
    if session_cols and "issuer" not in session_cols:
        logger.info("Migrating: adding account_sessions.issuer column")
        await conn.execute(
            text("ALTER TABLE account_sessions ADD COLUMN issuer VARCHAR(512) DEFAULT ''")
        )
        await conn.execute(
            text("UPDATE account_sessions SET issuer = :issuer WHERE issuer = '' OR issuer IS NULL"),
            {"issuer": settings.account_oidc_issuer.rstrip("/")},
        )


async def close_db() -> None:
    """Close the database engine."""
    global _engine
    if _engine:
        await _engine.dispose()
        _engine = None
        logger.info("Database engine disposed.")
