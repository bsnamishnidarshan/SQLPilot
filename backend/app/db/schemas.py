from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    db_ok: bool
    redis_ok: bool
    embedder_loaded: bool


class DatabaseSummary(BaseModel):
    db_id: str
    dialect: str
    table_count: int
    row_count: int
    schema_hash: str
    business_rules: list[str] = Field(default_factory=list)


class ColumnSchemaOut(BaseModel):
    name: str
    data_type: str
    nullable: bool
    is_pk: bool
    fk_target: str | None = None
    sample_values: list[str] = Field(default_factory=list)


class TableSchemaOut(BaseModel):
    name: str
    row_count: int
    primary_keys: list[str]
    columns: list[ColumnSchemaOut]


class ForeignKeyOut(BaseModel):
    from_table: str
    from_column: str
    to_table: str
    to_column: str


class DatabaseSchemaResponse(BaseModel):
    db_id: str
    dialect: str
    schema_hash: str
    tables: list[TableSchemaOut]
    fk_edges: list[ForeignKeyOut]
    business_rules: list[str] = Field(default_factory=list)


class QueryRequest(BaseModel):
    db_id: str = Field(default="enterprise_quickcommerce")
    question: str = Field(min_length=2, max_length=2000)
    use_cache: bool = True
    num_candidates: int = Field(default=3, ge=1, le=5)


class ChartSpecOut(BaseModel):
    chart_type: str
    x_key: str | None = None
    y_keys: list[str] | None = None
    title: str
    reason: str = ""


class QueryResponse(BaseModel):
    db_id: str
    question: str
    sql: str
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    chart_spec: ChartSpecOut
    explain_plan: list[str]
    stage_timings_ms: dict[str, float]
    total_ms: float
    cache_hit: bool
    confidence: float
    linked_tables: list[str] = Field(default_factory=list)
    bridge_tables: list[str] = Field(default_factory=list)
    value_hints: list[dict[str, Any]] = Field(default_factory=list)
    candidates_evaluated: int = 1
    repairs_triggered: int = 0
    tokens_total: int = 0
    error: str | None = None


class QueryHistoryItem(BaseModel):
    id: int
    db_id: str
    question: str
    generated_sql: str
    ast_allowed: bool
    row_count: int
    cache_hit: bool
    confidence: float
    total_ms: float
    error: str | None = None
    created_at: datetime


class SecurityInspectRequest(BaseModel):
    db_id: str = Field(default="enterprise_quickcommerce")
    sql: str = Field(min_length=1, max_length=20000)


class SecurityInspectResponse(BaseModel):
    allowed: bool
    violations: list[str]
    parsed_tables: list[str]
    parsed_columns: list[str]
    rewritten_sql: str | None = None


class EvalRunRequest(BaseModel):
    suite: str = Field(default="all", description="all | enterprise | spider")
    limit: int | None = Field(default=None, ge=1, le=200)
