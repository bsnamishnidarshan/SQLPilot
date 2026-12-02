from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from app.db.schemas import (
    ColumnSchemaOut,
    DatabaseSchemaResponse,
    DatabaseSummary,
    ForeignKeyOut,
    TableSchemaOut,
)
from app.state import AppContainer

router = APIRouter(prefix="/api/v1/databases", tags=["schemas"])


@router.get("", response_model=list[DatabaseSummary])
async def list_databases(request: Request) -> list[DatabaseSummary]:
    container: AppContainer = request.app.state.container
    summaries: list[DatabaseSummary] = []
    for entry in container.registry.all_entries():
        s = entry.schema
        summaries.append(
            DatabaseSummary(
                db_id=s.db_id,
                dialect=s.dialect,
                table_count=len(s.tables),
                row_count=s.total_rows,
                schema_hash=s.schema_hash,
                business_rules=list(s.business_rules),
            )
        )
    return summaries


@router.get("/{db_id}/schema", response_model=DatabaseSchemaResponse)
async def get_database_schema(db_id: str, request: Request) -> DatabaseSchemaResponse:
    container: AppContainer = request.app.state.container
    entry = container.registry.get(db_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Database '{db_id}' not found.")

    s = entry.schema
    tables_out = [
        TableSchemaOut(
            name=t.name,
            row_count=t.row_count,
            primary_keys=list(t.primary_keys),
            columns=[
                ColumnSchemaOut(
                    name=c.name,
                    data_type=c.data_type,
                    nullable=c.nullable,
                    is_pk=c.is_pk,
                    fk_target=c.fk_target,
                    sample_values=list(c.sample_values),
                )
                for c in t.columns
            ],
        )
        for t in s.tables.values()
    ]
    fk_edges = [
        ForeignKeyOut(
            from_table=fk.from_table,
            from_column=fk.from_column,
            to_table=fk.to_table,
            to_column=fk.to_column,
        )
        for fk in s.foreign_keys
    ]
    return DatabaseSchemaResponse(
        db_id=s.db_id,
        dialect=s.dialect,
        schema_hash=s.schema_hash,
        tables=tables_out,
        fk_edges=fk_edges,
        business_rules=list(s.business_rules),
    )


@router.post("/{db_id}/reindex", response_model=DatabaseSummary)
async def reindex_database(db_id: str, request: Request) -> DatabaseSummary:
    container: AppContainer = request.app.state.container
    entry = container.registry.get(db_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Database '{db_id}' not found.")

    refreshed = container.registry.register_sqlite(
        db_id=db_id,
        db_path=Path(entry.schema.db_path),
        business_rules=entry.schema.business_rules,
    )
    await container.cache.invalidate_db(db_id)
    s = refreshed.schema
    return DatabaseSummary(
        db_id=s.db_id,
        dialect=s.dialect,
        table_count=len(s.tables),
        row_count=s.total_rows,
        schema_hash=s.schema_hash,
        business_rules=list(s.business_rules),
    )
