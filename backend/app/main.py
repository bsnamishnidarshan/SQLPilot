from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.routes_eval import router as eval_router
from app.api.routes_health import router as health_router
from app.api.routes_query import router as query_router
from app.api.routes_schemas import router as schemas_router
from app.api.routes_security import router as security_router
from app.config import Settings, get_settings
from app.core_agent.llm_client import LLMClientProtocol, OpenAICompatibleLLMClient
from app.core_agent.pipeline import SQLPilotPipeline
from app.core_agent.semantic_cache import SemanticQueryCache
from app.core_schema.registry import SchemaRegistry
from app.core_schema.schema_linker import HashNGramEmbedder, TextEmbedder, build_embedder
from app.db.models import SchemaIndexMetadata
from app.db.session import create_engine_and_sessionmaker, init_db
from app.state import AppContainer
from data.seed_enterprise_db import seed_database


def create_app(
    settings: Settings | None = None,
    llm_override: LLMClientProtocol | None = None,
    embedder_override: TextEmbedder | None = None,
) -> FastAPI:
    """FastAPI application factory supporting clean dependency overrides in tests."""
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        data_dir = Path(cfg.sandbox_data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        enterprise_db = data_dir / "enterprise_quickcommerce.sqlite"
        if not enterprise_db.exists():
            seed_database(enterprise_db, seed=42)

        embedder = embedder_override or build_embedder(cfg.embedding_model, allow_fallback=True)
        embedder_loaded = not isinstance(embedder, HashNGramEmbedder) or embedder_override is not None

        registry = SchemaRegistry(embedder=embedder, embedding_model=cfg.embedding_model)
        registry.discover_directory(data_dir)

        llm_client = OpenAICompatibleLLMClient(
            provider=cfg.llm_provider,
            base_url=cfg.llm_base_url,
            api_key=cfg.llm_api_key,
            model=cfg.llm_model,
            timeout_seconds=cfg.llm_timeout_seconds,
        )
        effective_llm: LLMClientProtocol = llm_override or llm_client
        cache = SemanticQueryCache(
            embedder=embedder,
            redis_url=cfg.redis_url,
            similarity_threshold=cfg.semantic_cache_threshold,
        )
        await cache.ping()

        pipeline = SQLPilotPipeline(
            llm=effective_llm,
            cache=cache,
            max_sql_limit=cfg.max_sql_limit,
            sandbox_timeout_ms=cfg.sandbox_query_timeout_ms,
        )

        db_engine, session_factory = create_engine_and_sessionmaker(cfg.app_database_url)
        await init_db(db_engine)

        # Record schema metadata
        async with session_factory() as session:
            for entry in registry.all_entries():
                existing = await session.get(SchemaIndexMetadata, entry.schema.db_id)
                if existing is None:
                    session.add(
                        SchemaIndexMetadata(
                            db_id=entry.schema.db_id,
                            dialect=entry.schema.dialect,
                            schema_hash=entry.schema.schema_hash,
                            table_count=len(entry.schema.tables),
                            total_rows=entry.schema.total_rows,
                        )
                    )
                else:
                    existing.schema_hash = entry.schema.schema_hash
                    existing.table_count = len(entry.schema.tables)
                    existing.total_rows = entry.schema.total_rows
            await session.commit()

        app.state.container = AppContainer(
            settings=cfg,
            registry=registry,
            llm_client=llm_client,
            cache=cache,
            pipeline=pipeline,
            db_engine=db_engine,
            session_factory=session_factory,
            embedder_loaded=embedder_loaded,
        )
        try:
            yield
        finally:
            registry.close()
            await llm_client.aclose()
            await db_engine.dispose()

    app = FastAPI(
        title="SQLPilot API",
        description="Schema-aware NL2SQL engine with zero-trust AST sandbox and benchmark harness.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health_router)
    app.include_router(schemas_router)
    app.include_router(query_router)
    app.include_router(security_router)
    app.include_router(eval_router)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> PlainTextResponse:
        return PlainTextResponse(
            content=generate_latest().decode("utf-8"),
            media_type=CONTENT_TYPE_LATEST,
        )

    return app


app = create_app()
