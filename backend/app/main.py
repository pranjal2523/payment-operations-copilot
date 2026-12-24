from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.db.session import create_engine_and_sessionmaker, init_db_models
from app.integrations.llm.gemini_client import GeminiClient
from app.services.grounding import KnowledgeBase
from app.services.query_planner import QueryPlanner
from app.services.redis_service import RedisService

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    init_db_on_startup: bool = True,
) -> FastAPI:
    """Application factory creating a configured FastAPI instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine, session_factory = create_engine_and_sessionmaker(
            resolved_settings.database_url
        )
        redis_service = RedisService(resolved_settings.redis_url)
        gemini_client = GeminiClient(api_key=resolved_settings.google_api_key)

        application.state.engine = engine
        application.state.session_factory = session_factory
        application.state.redis_service = redis_service
        application.state.gemini_client = gemini_client
        application.state.knowledge_base = KnowledgeBase(
            engine, QueryPlanner(gemini_client, resolved_settings.google_rewrite_model)
        )

        await redis_service.connect()
        if init_db_on_startup:
            try:
                await init_db_models(engine)
            except Exception as exc:
                logger.warning(
                    "Database initialization deferred/unavailable on startup: %s",
                    type(exc).__name__,
                )

        logger.info("Payment Operations Copilot backend started (Gemini)")
        try:
            yield
        finally:
            await redis_service.close()
            await engine.dispose()
            logger.info("Payment Operations Copilot backend stopped")

    application = FastAPI(
        title=resolved_settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.backend_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(application)
    application.include_router(api_v1_router, prefix=resolved_settings.api_v1_prefix)
    return application


app = create_app()
