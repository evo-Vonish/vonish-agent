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

RUNTIME_SCHEMA_VERSION = 1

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
        await _prepare_runtime_schema_version(conn)
        logger.info("Creating database tables...")
        await conn.run_sync(Base.metadata.create_all)
        await _run_lightweight_migrations(conn)
        await _commit_runtime_schema_version(conn)
        logger.info("Database tables created.")


async def _prepare_runtime_schema_version(conn) -> int:
    """Create/read the runtime schema gate and reject newer databases.

    Version ``0`` means legacy/unmigrated. Additive migrations run below and
    publish the supported version only after every step succeeds. A newer
    database is never opened by an older binary.
    """

    from sqlalchemy import text

    await conn.execute(
        text(
            "CREATE TABLE IF NOT EXISTS agent_runtime_schema_metadata ("
            "id INTEGER PRIMARY KEY, schema_version INTEGER NOT NULL)"
        )
    )
    await conn.execute(
        text(
            "INSERT INTO agent_runtime_schema_metadata (id, schema_version) "
            "SELECT 1, 0 WHERE NOT EXISTS ("
            "SELECT 1 FROM agent_runtime_schema_metadata WHERE id = 1)"
        )
    )
    version = int(
        await conn.scalar(
            text(
                "SELECT schema_version FROM agent_runtime_schema_metadata WHERE id = 1"
            )
        )
        or 0
    )
    if version > RUNTIME_SCHEMA_VERSION:
        raise RuntimeError(
            "Unsupported Agent Runtime database schema "
            f"v{version}; this binary supports up to v{RUNTIME_SCHEMA_VERSION}."
        )
    return version


async def _commit_runtime_schema_version(conn) -> None:
    from sqlalchemy import text

    await conn.execute(
        text(
            "UPDATE agent_runtime_schema_metadata SET schema_version = :version "
            "WHERE id = 1"
        ),
        {"version": RUNTIME_SCHEMA_VERSION},
    )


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

    # Runtime V2 settles tools by the provider call id and stores a compact,
    # stable projection beside the authoritative raw result. All columns are
    # additive so existing local/cloud databases remain readable during rollout.
    tool_cols = await conn.run_sync(_columns, "tool_calls")
    tool_additions = {
        "external_call_id": "VARCHAR(255)",
        "normalized_result": "JSON",
        "error_code": "VARCHAR(80)",
        "retryable": "BOOLEAN DEFAULT FALSE",
        "execution_time_ms": "FLOAT",
        "presentation": "JSON",
        "fence": "BIGINT",
    }
    for column, ddl_type in tool_additions.items():
        if tool_cols and column not in tool_cols:
            logger.info("Migrating: adding tool_calls.%s column", column)
            await conn.execute(
                text(f"ALTER TABLE tool_calls ADD COLUMN {column} {ddl_type}")
            )
    try:
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_tool_calls_external_call_id "
                "ON tool_calls (external_call_id)"
            )
        )
    except Exception as exc:  # pragma: no cover - non-fatal
        logger.debug("tool call id index create skipped: %s", exc)

    projection_cols = await conn.run_sync(_columns, "agent_runtime_projections")
    if projection_cols and "state" not in projection_cols:
        logger.info("Migrating: adding agent_runtime_projections.state column")
        await conn.execute(
            text("ALTER TABLE agent_runtime_projections ADD COLUMN state JSON")
        )

    is_postgres = conn.dialect.name == "postgresql"
    tenant_ddl = "UUID" if is_postgres else "CHAR(32)"
    timestamp_ddl = "TIMESTAMP WITH TIME ZONE" if is_postgres else "DATETIME"
    runtime_additions = {
        "agent_runtime_states": {
            "tenant_id": tenant_ddl,
            "heartbeat_at": timestamp_ddl,
            "runtime_generation": "BIGINT DEFAULT 0",
        },
        "agent_runtime_turns": {"tenant_id": tenant_ddl},
        "agent_runtime_steps": {"tenant_id": tenant_ddl},
        "agent_prepared_requests": {"tenant_id": tenant_ddl},
        "agent_runtime_events": {"tenant_id": tenant_ddl},
        "agent_runtime_projections": {"tenant_id": tenant_ddl},
        "agent_compactions": {"tenant_id": tenant_ddl},
        "tool_calls": {"tenant_id": tenant_ddl},
    }
    for table, additions in runtime_additions.items():
        columns = await conn.run_sync(_columns, table)
        for column, ddl_type in additions.items():
            if columns and column not in columns:
                logger.info("Migrating: adding %s.%s column", table, column)
                await conn.execute(
                    text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}")
                )
        try:
            await conn.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS ix_{table}_tenant_id "
                    f"ON {table} (tenant_id)"
                )
            )
        except Exception as exc:  # pragma: no cover - dialect fallback
            logger.debug("tenant index create skipped for %s: %s", table, exc)


async def close_db() -> None:
    """Close the database engine."""
    global _engine
    if _engine:
        await _engine.dispose()
        _engine = None
        logger.info("Database engine disposed.")
