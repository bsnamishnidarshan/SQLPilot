from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.core_sql.ast_guard import inspect_and_guard_sql
from app.db.schemas import SecurityInspectRequest, SecurityInspectResponse
from app.state import AppContainer

router = APIRouter(prefix="/api/v1/security", tags=["security"])


@router.post("/inspect", response_model=SecurityInspectResponse)
async def inspect_sql(payload: SecurityInspectRequest, request: Request) -> SecurityInspectResponse:
    container: AppContainer = request.app.state.container
    entry = container.registry.get(payload.db_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Database '{payload.db_id}' not found.")

    res = inspect_and_guard_sql(
        sql=payload.sql,
        schema=entry.schema,
        max_limit=container.settings.max_sql_limit,
        dialect=entry.schema.dialect,
    )
    return SecurityInspectResponse(
        allowed=res.allowed,
        violations=res.violations,
        parsed_tables=res.parsed_tables,
        parsed_columns=res.parsed_columns,
        rewritten_sql=res.rewritten_sql,
    )
