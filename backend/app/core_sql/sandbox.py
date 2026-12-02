from __future__ import annotations

import asyncio
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core_schema.models import DatabaseSchema


@dataclass(slots=True)
class SandboxExecutionResult:
    success: bool
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    execution_ms: float = 0.0
    explain_plan: list[str] = field(default_factory=list)
    explain_cost_score: float = 0.0
    error: str | None = None


def _score_explain_plan(plan_lines: list[str]) -> float:
    """Heuristic cost score from SQLite EXPLAIN QUERY PLAN (lower is better)."""
    score = 0.0
    for line in plan_lines:
        upper = line.upper()
        if "SCAN" in upper and "USING INDEX" not in upper and "USING COVERING INDEX" not in upper:
            score += 10.0
        elif "SEARCH" in upper and "USING INDEX" in upper:
            score += 1.0
        elif "USING COVERING INDEX" in upper:
            score += 0.5
        elif "USE TEMP B-TREE" in upper:
            score += 2.5
        else:
            score += 2.0
    return score


def _execute_sqlite_sync(
    db_path: Path,
    sql: str,
    timeout_ms: int,
    max_rows: int,
    include_explain: bool,
) -> SandboxExecutionResult:
    resolved = db_path.resolve()
    uri = f"file:{resolved.as_posix()}?mode=ro"
    t0 = time.perf_counter()
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    deadline = time.monotonic() + (timeout_ms / 1000.0)

    def _progress_handler() -> int:
        return 1 if time.monotonic() > deadline else 0

    try:
        conn.execute("PRAGMA query_only = ON;")
        conn.set_progress_handler(_progress_handler, 5000)
        cur = conn.cursor()

        explain_lines: list[str] = []
        if include_explain:
            try:
                eqp_rows = cur.execute(f"EXPLAIN QUERY PLAN {sql}").fetchall()
                explain_lines = [str(r[-1]) for r in eqp_rows]
            except sqlite3.Error:
                explain_lines = []

        t_exec = time.perf_counter()
        cur.execute(sql)
        col_names = [desc[0] for desc in (cur.description or [])]
        fetched = cur.fetchmany(max_rows)
        rows = [dict(zip(col_names, row, strict=False)) for row in fetched]
        elapsed_ms = round((time.perf_counter() - t_exec) * 1000.0, 2)
        return SandboxExecutionResult(
            success=True,
            columns=col_names,
            rows=rows,
            row_count=len(rows),
            execution_ms=elapsed_ms,
            explain_plan=explain_lines,
            explain_cost_score=_score_explain_plan(explain_lines),
        )
    except sqlite3.OperationalError as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        msg = str(exc)
        if "interrupted" in msg.lower():
            msg = f"Query exceeded {timeout_ms}ms read-only sandbox timeout."
        return SandboxExecutionResult(
            success=False,
            execution_ms=elapsed_ms,
            error=msg,
        )
    except sqlite3.Error as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return SandboxExecutionResult(
            success=False,
            execution_ms=elapsed_ms,
            error=str(exc),
        )
    finally:
        conn.set_progress_handler(None, 0)
        conn.close()


async def execute_readonly_sql(
    schema: DatabaseSchema,
    sql: str,
    timeout_ms: int = 1500,
    max_rows: int = 500,
    include_explain: bool = True,
) -> SandboxExecutionResult:
    """Execute pre-validated read-only SQL inside a bounded sandbox thread."""
    return await asyncio.to_thread(
        _execute_sqlite_sync,
        Path(schema.db_path),
        sql,
        timeout_ms,
        max_rows,
        include_explain,
    )
