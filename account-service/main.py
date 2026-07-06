"""Vonish Account Service — the single source of truth for accounts + tokens.

The website (register/login/account-center), the gateway (verifies the tokens we
sign), and the desktop client all talk to this one service.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy.ext.asyncio import AsyncSession

import flags
import reaper
from admin import router as admin_router
from api import router as api_router
from config import CONFIG
from db import SessionLocal, get_db, init_db
from deps import limiter
from web import router as web_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    async with SessionLocal() as session:
        await flags.seed_defaults(session)
        await session.commit()
    # background reaper: reclaims abandoned 'claiming' shells + expired tokens, refunds
    # unused invite seats. Startup sweep + interval; cancelled cleanly on shutdown.
    reaper_task = asyncio.create_task(reaper.run_periodic())
    try:
        yield
    finally:
        reaper_task.cancel()
        try:
            await reaper_task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Vonish Account Service", version="0.1.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.include_router(api_router)
app.include_router(web_router)
app.include_router(admin_router)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "vonish-account", "db": "sqlite"}


@app.get("/service-status")
async def service_status(db: AsyncSession = Depends(get_db)):
    """Public toggle snapshot for sibling services (the gateway polls this to
    decide whether to serve LLM traffic). Booleans only — nothing sensitive."""
    f = await flags.get_flags(db)
    return {
        "api_service_enabled": f["api_service_enabled"],
        "maintenance_mode": f["maintenance_mode"],
    }


def main() -> None:
    import uvicorn

    uvicorn.run(app, host=CONFIG.host, port=CONFIG.port)


if __name__ == "__main__":
    main()
