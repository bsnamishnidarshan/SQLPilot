from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base SQLAlchemy 2.0 declarative class."""


def _utcnow() -> datetime:
    return datetime.now(UTC)


class QueryAuditLog(Base):
    __tablename__ = "query_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    db_id: Mapped[str] = mapped_column(String(128), index=True)
    question: Mapped[str] = mapped_column(Text)
    generated_sql: Mapped[str] = mapped_column(Text, default="")
    ast_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    violations_json: Mapped[str] = mapped_column(Text, default="[]")
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    cache_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    total_ms: Mapped[float] = mapped_column(Float, default=0.0)
    tokens_total: Mapped[int] = mapped_column(Integer, default=0)
    stage_timings_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class EvalReportRecord(Base):
    __tablename__ = "eval_report_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_name: Mapped[str] = mapped_column(String(128), default="default")
    baseline_ex_pct: Mapped[float] = mapped_column(Float)
    sqlpilot_ex_pct: Mapped[float] = mapped_column(Float)
    ex_lift_pct: Mapped[float] = mapped_column(Float)
    ves_pct: Mapped[float] = mapped_column(Float)
    security_block_rate_pct: Mapped[float] = mapped_column(Float)
    latency_p50_ms: Mapped[float] = mapped_column(Float)
    latency_p95_ms: Mapped[float] = mapped_column(Float)
    latency_p99_ms: Mapped[float] = mapped_column(Float)
    report_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class SchemaIndexMetadata(Base):
    __tablename__ = "schema_index_metadata"

    db_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    dialect: Mapped[str] = mapped_column(String(32), default="sqlite")
    schema_hash: Mapped[str] = mapped_column(String(64))
    table_count: Mapped[int] = mapped_column(Integer)
    total_rows: Mapped[int] = mapped_column(Integer)
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
