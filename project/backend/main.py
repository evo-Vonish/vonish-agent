"""FastAPI application entry point for backend.

Registers all routes, middleware, exception handlers, and
lifespan events for the Agent system backend.
"""

from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

# Add project root to path for imports
project_root = Path(__file__).parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

# Frontend dist path (sibling to backend/)
FRONTEND_DIST = project_root.parent / "frontend" / "dist"

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from core.config import settings
from core.errors import register_exception_handlers
from core.logging import get_logger, setup_logging
from core.security import get_cors_origins

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Lifespan Events
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler.

    Handles startup and shutdown events.
    """
    # Startup
    logger.info("=" * 60)
    logger.info("Agent Backend v2 Starting Up...")
    logger.info(f"Environment: {settings.log_level}")
    logger.info(f"Database: {settings.async_database_url.split('@')[-1]}")
    logger.info(f"Workspace Root: {settings.workspace_root}")
    logger.info("=" * 60)

    # Initialize database
    try:
        from db.session import init_db

        await init_db()
        logger.info("Database initialized.")
    except Exception as e:
        logger.warning(f"Database initialization skipped: {e}")

    # Repair any Turn/Step/tool records left open by a previous process crash.
    # Fresh leases are not touched, which keeps multi-worker cloud deployments safe.
    try:
        from agent.runtime_v2.service import RuntimeService

        await RuntimeService().recover_expired_runs()
    except Exception as e:
        logger.warning(f"Agent runtime recovery skipped: {e}")

    try:
        from agent.runtime_v2.compaction import CompactionService

        repaired_compactions = await CompactionService().repair_orphans()
        if repaired_compactions:
            logger.warning(
                "Abandoned %s orphaned compaction plan(s)", repaired_compactions
            )
    except Exception as e:
        logger.warning(f"Compaction recovery skipped: {e}")

    # Register default tools
    try:
        from agent.tool_registry import register_default_tools

        register_default_tools()
        logger.info("Default tools registered.")

        # Sync tool configs to cover all registered tools
        from api.prompt import _sync_tool_configs_from_registry
        _sync_tool_configs_from_registry()
    except Exception as e:
        logger.error(f"Tool registration failed: {e}")

    try:
        if settings.hollow_search_core_enabled:
            from tools.research_runtime_client import HollowSearchCoreClient

            health = await HollowSearchCoreClient().ensure_ready()
            logger.info(
                "hollow-search-core ready",
                extra={"version": health.get("version"), "engines": health.get("engines")},
            )
    except Exception as e:
        logger.warning(f"hollow-search-core startup skipped: {e}")

    try:
        if settings.browser_runtime_enabled and settings.browser_runtime_auto_start:
            from tools.browser_runtime_client import BrowserRuntimeClient

            health = await BrowserRuntimeClient().ensure_ready()
            logger.info(
                "browser_runtime ready",
                extra={"version": health.get("version"), "playwright": health.get("playwright")},
            )
    except Exception as e:
        logger.warning(f"browser_runtime startup skipped: {e}")

    # Optional, recoverable quarantine for workspace directories with no DB
    # conversation. Disabled by default; no startup path permanently deletes data.
    try:
        if not settings.workspace_orphan_quarantine_enabled:
            logger.info("Workspace orphan quarantine disabled")
        else:
            from db.models import Conversation as ConvModel
            from db.session import get_session_maker
            from services.workspace_gc import quarantine_orphan_workspaces

            ws_root = Path(settings.workspace_root)
            if ws_root.exists():
                # Get all valid conversation/workspace IDs from DB. Some folders
                # use UUID hex while SQLAlchemy stringifies UUIDs with dashes.
                session_maker = get_session_maker()
                async with session_maker() as db_session:
                    from sqlalchemy import select
                    result = await db_session.execute(select(ConvModel.id, ConvModel.metadata_))
                    valid_ids: set[str] = set()
                    for conv_id, meta in result.all():
                        valid_ids.add(str(conv_id))
                        valid_ids.add(conv_id.hex)
                        if isinstance(meta, dict):
                            for key in ("workspace_id", "project_id"):
                                value = str(meta.get(key) or "").strip()
                                if value:
                                    valid_ids.add(value)

                quarantined = await asyncio.to_thread(
                    quarantine_orphan_workspaces,
                    ws_root,
                    valid_ids,
                )
                for source, destination in quarantined:
                    logger.warning("Workspace quarantined: %s -> %s", source, destination)
                if quarantined:
                    logger.warning("Workspace quarantine moved %d orphan(s)", len(quarantined))
    except Exception as e:
        logger.warning(f"Workspace orphan quarantine skipped: {e}")

    try:
        from services.memory_projection import start_memory_projection_worker

        start_memory_projection_worker()
    except Exception as e:
        logger.warning(f"TencentDB memory projection startup skipped: {e}")

    logger.info("Agent Backend v2 is ready!")

    yield

    # Shutdown
    logger.info("Agent Backend v2 Shutting Down...")

    try:
        from tools.research_runtime_client import shutdown_hollow_search_core

        await shutdown_hollow_search_core()
    except Exception as e:
        logger.warning(f"hollow-search-core shutdown error: {e}")

    try:
        from tools.browser_runtime_client import shutdown_browser_runtime

        await shutdown_browser_runtime()
    except Exception as e:
        logger.warning(f"browser_runtime shutdown error: {e}")

    try:
        from services.long_term_memory import shutdown_long_term_memory

        await shutdown_long_term_memory()
    except Exception as e:
        logger.warning(f"Long-term memory shutdown error: {e}")

    try:
        from services.memory_projection import shutdown_memory_projection_worker

        await shutdown_memory_projection_worker()
    except Exception as e:
        logger.warning(f"TencentDB memory projection shutdown error: {e}")

    try:
        from services.tencentdb_memory import shutdown_tencentdb_memory_client

        await shutdown_tencentdb_memory_client()
    except Exception as e:
        logger.warning(f"TencentDB memory shutdown error: {e}")

    try:
        from db.session import close_db

        await close_db()
        logger.info("Database connection closed.")
    except Exception as e:
        logger.warning(f"Database shutdown error: {e}")

    logger.info("Goodbye!")


# ---------------------------------------------------------------------------
# FastAPI App
# ---------------------------------------------------------------------------

def create_app() -> FastAPI:
    """Create and configure the FastAPI application.

    Returns:
        Configured FastAPI app instance.
    """
    # Setup logging
    setup_logging(settings.log_level)

    app = FastAPI(
        title="Agent Backend v2",
        description="FastAPI backend for the Agent Workbench System",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    # CORS Middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register exception handlers
    register_exception_handlers(app)

    @app.get("/health")
    async def health_check() -> dict[str, str]:
        return {"status": "healthy", "version": "1.0.0", "service": "agent-backend-v2"}

    # Register routers
    _register_routers(app)

    return app


def _register_routers(app: FastAPI) -> None:
    """Register all API routers."""
    # Import and register all route modules
    from api.chat import router as chat_router
    from api.conversations import router as conversations_router
    from api.workspace import router as workspace_router
    from api.uploads import router as uploads_router
    from api.tools import router as tools_router
    from api.context import router as context_router
    from api.memory import router as memory_router
    from api.memory_platform import router as memory_platform_router
    from api.models import router as models_router
    from api.api_configs import router as api_configs_router
    from api.ai_settings import router as ai_settings_router
    from api.prompt import router as prompt_router
    from api.account import router as account_router
    from api.browser_runtime import router as browser_runtime_router
    from api.reader import router as reader_router
    from api.terminal import router as terminal_router

    app.include_router(account_router)
    app.include_router(browser_runtime_router)
    app.include_router(reader_router)
    app.include_router(terminal_router)
    app.include_router(chat_router)
    app.include_router(conversations_router)
    app.include_router(workspace_router)
    app.include_router(uploads_router)
    app.include_router(tools_router)
    app.include_router(context_router)
    app.include_router(memory_router)
    app.include_router(memory_platform_router)
    app.include_router(models_router)
    app.include_router(api_configs_router)
    app.include_router(ai_settings_router)
    app.include_router(prompt_router)

    # ── Frontend static files (disabled in dev mode — use Vite dev server on :18473)
    # if FRONTEND_DIST.is_dir() and (FRONTEND_DIST / "index.html").exists():
    #     app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")
    #     @app.get("/{full_path:path}", include_in_schema=False)
    #     async def spa_fallback(full_path: str):
    #         fp = FRONTEND_DIST / full_path
    #         if fp.is_file():
    #             return FileResponse(fp)
    #         return FileResponse(FRONTEND_DIST / "index.html")
    #     logger.info(f"Frontend static files mounted from {FRONTEND_DIST}")
    # else:
    #     logger.warning(f"Frontend dist not found at {FRONTEND_DIST}")
    logger.info("Frontend static files serving disabled - use Vite dev server on http://127.0.0.1:18473")

    logger.info("All API routers registered.")


# ---------------------------------------------------------------------------
# Health Check
# ---------------------------------------------------------------------------

app = create_app()


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
        log_level=settings.log_level.lower(),
    )
