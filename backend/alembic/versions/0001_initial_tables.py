"""Create query_audit_logs, eval_report_records, and schema_index_metadata tables.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-02 12:00:00.000000
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "query_audit_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("db_id", sa.String(length=128), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("generated_sql", sa.Text(), nullable=False),
        sa.Column("ast_allowed", sa.Boolean(), nullable=False),
        sa.Column("violations_json", sa.Text(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("cache_hit", sa.Boolean(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("total_ms", sa.Float(), nullable=False),
        sa.Column("tokens_total", sa.Integer(), nullable=False),
        sa.Column("stage_timings_json", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_query_audit_logs_db_id", "query_audit_logs", ["db_id"])
    op.create_index("ix_query_audit_logs_created_at", "query_audit_logs", ["created_at"])

    op.create_table(
        "eval_report_records",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_name", sa.String(length=128), nullable=False),
        sa.Column("baseline_ex_pct", sa.Float(), nullable=False),
        sa.Column("sqlpilot_ex_pct", sa.Float(), nullable=False),
        sa.Column("ex_lift_pct", sa.Float(), nullable=False),
        sa.Column("ves_pct", sa.Float(), nullable=False),
        sa.Column("security_block_rate_pct", sa.Float(), nullable=False),
        sa.Column("latency_p50_ms", sa.Float(), nullable=False),
        sa.Column("latency_p95_ms", sa.Float(), nullable=False),
        sa.Column("latency_p99_ms", sa.Float(), nullable=False),
        sa.Column("report_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_eval_report_records_created_at", "eval_report_records", ["created_at"])

    op.create_table(
        "schema_index_metadata",
        sa.Column("db_id", sa.String(length=128), nullable=False),
        sa.Column("dialect", sa.String(length=32), nullable=False),
        sa.Column("schema_hash", sa.String(length=64), nullable=False),
        sa.Column("table_count", sa.Integer(), nullable=False),
        sa.Column("total_rows", sa.Integer(), nullable=False),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("db_id"),
    )


def downgrade() -> None:
    op.drop_table("schema_index_metadata")
    op.drop_index("ix_eval_report_records_created_at", table_name="eval_report_records")
    op.drop_table("eval_report_records")
    op.drop_index("ix_query_audit_logs_created_at", table_name="query_audit_logs")
    op.drop_index("ix_query_audit_logs_db_id", table_name="query_audit_logs")
    op.drop_table("query_audit_logs")
