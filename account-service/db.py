"""Database engine + session for account-service.

Every SQLite connection is opened with the "stable + accurate" pragmas:
  - foreign_keys=ON   -> referential integrity is actually enforced (off by default!)
  - journal_mode=WAL  -> concurrent reads + serialized writes, far fewer 'locked'
  - busy_timeout      -> a write that hits a lock waits instead of erroring out
  - synchronous=NORMAL-> safe under WAL, much faster than FULL
"""

from __future__ import annotations

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config import CONFIG, sqlite_url
from models import Base

engine = create_async_engine(sqlite_url(), echo=False, future=True)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragmas(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute(f"PRAGMA busy_timeout={int(CONFIG.sqlite_busy_timeout_ms)}")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.close()


SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _migrate(conn)


async def _migrate(conn) -> None:
    """Idempotent, additive-only micro-migrations for SQLite.

    create_all() creates NEW tables but never ALTERs an existing one, so a column
    added to an already-created table (e.g. verification_tokens.invite_code) must be
    added explicitly. Each step checks PRAGMA table_info first, so this is safe to
    run on every startup and on both fresh and existing databases.
    """
    cols = {
        row[1]
        for row in (await conn.exec_driver_sql("PRAGMA table_info(verification_tokens)")).fetchall()
    }
    if "invite_code" not in cols:
        # SQLite can't add an inline FK via ALTER, but the reference is advisory here
        # (the reaper reads it, and ondelete=SET NULL is enforced only for rows the ORM
        # creates on a fresh DB); a plain nullable column is sufficient for existing DBs.
        await conn.exec_driver_sql(
            "ALTER TABLE verification_tokens ADD COLUMN invite_code VARCHAR(64)"
        )


async def get_db() -> AsyncSession:  # FastAPI dependency
    async with SessionLocal() as session:
        yield session
