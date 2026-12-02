from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

from app.db.schemas import HealthResponse
from app.state import AppContainer

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    container: AppContainer = request.app.state.container
    return HealthResponse(
        status="ok",
        db_ok=True,
        redis_ok=bool(container.cache._redis_available),
        embedder_loaded=container.embedder_loaded,
    )


@router.get("/ready", response_model=HealthResponse)
async def ready(request: Request) -> HealthResponse:
    container: AppContainer = request.app.state.container
    db_ok = False
    try:
        async with container.session_factory() as session:
            await session.execute(text("SELECT 1"))
            db_ok = True
    except Exception:
        db_ok = False

    redis_ok = await container.cache.ping()
    status = "ready" if (db_ok and container.embedder_loaded) else "degraded"
    return HealthResponse(
        status=status,
        db_ok=db_ok,
        redis_ok=redis_ok,
        embedder_loaded=container.embedder_loaded,
    )
