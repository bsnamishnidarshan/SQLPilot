from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.core_agent.llm_client import OpenAICompatibleLLMClient
from app.core_agent.pipeline import SQLPilotPipeline
from app.core_agent.semantic_cache import SemanticQueryCache
from app.core_schema.registry import SchemaRegistry


@dataclass(slots=True)
class AppContainer:
    settings: Settings
    registry: SchemaRegistry
    llm_client: OpenAICompatibleLLMClient
    cache: SemanticQueryCache
    pipeline: SQLPilotPipeline
    db_engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    embedder_loaded: bool = False
