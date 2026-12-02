from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from prometheus_client import Counter, Histogram
from sqlalchemy import desc, select

from app.core_agent.pipeline import PipelineResult
from app.db.models import QueryAuditLog
from app.db.schemas import ChartSpecOut, QueryHistoryItem, QueryRequest, QueryResponse
from app.state import AppContainer

router = APIRouter(prefix="/api/v1/query", tags=["query"])

QUERY_REQUESTS_TOTAL = Counter(
    "sqlpilot_query_requests_total",
    "Total NL2SQL query requests",
    ["db_id", "cache_hit", "status"],
)
QUERY_LATENCY_SECONDS = Histogram(
    "sqlpilot_query_latency_seconds",
    "End-to-end NL2SQL query latency in seconds",
    ["db_id", "cache_hit"],
)


def _to_response(res: PipelineResult) -> QueryResponse:
    return QueryResponse(
        db_id=res.db_id,
        question=res.question,
        sql=res.sql,
        columns=res.columns,
        rows=res.rows,
        row_count=res.row_count,
        chart_spec=ChartSpecOut(
            chart_type=res.chart_spec.chart_type,
            x_key=res.chart_spec.x_key,
            y_keys=res.chart_spec.y_keys,
            title=res.chart_spec.title,
            reason=res.chart_spec.reason,
        ),
        explain_plan=res.explain_plan,
        stage_timings_ms=res.stage_timings_ms,
        total_ms=res.total_ms,
        cache_hit=res.cache_hit,
        confidence=res.confidence,
        linked_tables=res.linked_tables,
        bridge_tables=res.bridge_tables,
        value_hints=res.value_hints,
        candidates_evaluated=res.candidates_evaluated,
        repairs_triggered=res.repairs_triggered,
        tokens_total=res.tokens_total,
        error=res.error,
    )


async def _persist_audit_log(container: AppContainer, res: PipelineResult) -> None:
    try:
        async with container.session_factory() as session:
            record = QueryAuditLog(
                db_id=res.db_id,
                question=res.question,
                generated_sql=res.sql,
                ast_allowed=res.error is None,
                violations_json=json.dumps([res.error] if res.error else []),
                row_count=res.row_count,
                cache_hit=res.cache_hit,
                confidence=res.confidence,
                total_ms=res.total_ms,
                tokens_total=res.tokens_total,
                stage_timings_json=json.dumps(res.stage_timings_ms),
                error=res.error,
            )
            session.add(record)
            await session.commit()
    except Exception:
        pass


@router.post("", response_model=QueryResponse)
async def run_query(payload: QueryRequest, request: Request) -> QueryResponse:
    container: AppContainer = request.app.state.container
    entry = container.registry.get(payload.db_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Database '{payload.db_id}' not found.")

    res = await container.pipeline.run(
        schema=entry.schema,
        linker=entry.linker,
        question=payload.question,
        use_cache=payload.use_cache,
        num_candidates=payload.num_candidates,
    )

    status_label = "error" if res.error else "ok"
    cache_label = str(res.cache_hit).lower()
    QUERY_REQUESTS_TOTAL.labels(db_id=res.db_id, cache_hit=cache_label, status=status_label).inc()
    QUERY_LATENCY_SECONDS.labels(db_id=res.db_id, cache_hit=cache_label).observe(res.total_ms / 1000.0)

    await _persist_audit_log(container, res)
    return _to_response(res)


@router.post("/stream")
async def stream_query(payload: QueryRequest, request: Request) -> StreamingResponse:
    container: AppContainer = request.app.state.container
    entry = container.registry.get(payload.db_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Database '{payload.db_id}' not found.")

    queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()

    async def on_progress(event: str, data: dict[str, Any]) -> None:
        await queue.put((event, data))

    async def _worker() -> None:
        try:
            res = await container.pipeline.run(
                schema=entry.schema,
                linker=entry.linker,
                question=payload.question,
                use_cache=payload.use_cache,
                num_candidates=payload.num_candidates,
                progress_cb=on_progress,
            )
            await _persist_audit_log(container, res)
            resp_obj = _to_response(res).model_dump()
            await queue.put(("result", resp_obj))
        except Exception as exc:
            await queue.put(("error", {"detail": str(exc)}))
        finally:
            await queue.put(None)

    async def event_generator() -> AsyncGenerator[str, None]:
        task = asyncio.create_task(_worker())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                ev_name, data = item
                yield f"event: {ev_name}\ndata: {json.dumps(data, default=str)}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/history", response_model=list[QueryHistoryItem])
async def get_query_history(
    request: Request,
    db_id: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=200),
) -> list[QueryHistoryItem]:
    container: AppContainer = request.app.state.container
    async with container.session_factory() as session:
        stmt = select(QueryAuditLog).order_by(desc(QueryAuditLog.created_at)).limit(limit)
        if db_id:
            stmt = (
                select(QueryAuditLog)
                .where(QueryAuditLog.db_id == db_id)
                .order_by(desc(QueryAuditLog.created_at))
                .limit(limit)
            )
        rows = (await session.execute(stmt)).scalars().all()
        return [
            QueryHistoryItem(
                id=r.id,
                db_id=r.db_id,
                question=r.question,
                generated_sql=r.generated_sql,
                ast_allowed=r.ast_allowed,
                row_count=r.row_count,
                cache_hit=r.cache_hit,
                confidence=r.confidence,
                total_ms=r.total_ms,
                error=r.error,
                created_at=r.created_at,
            )
            for r in rows
        ]
