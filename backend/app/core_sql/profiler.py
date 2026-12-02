from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ChartSpec:
    chart_type: str  # "kpi" | "bar" | "line" | "scatter" | "table"
    x_key: str | None = None
    y_keys: list[str] | None = None
    title: str = "Query Results"
    reason: str = ""


_DATE_LIKE_RE = re.compile(r"^\d{4}-\d{2}(?:-\d{2})?(?:\s+\d{2}:\d{2}:\d{2})?$")
_DATE_COL_HINTS = ("date", "month", "week", "day", "year", "time", "created_at", "quarter")


def _is_numeric(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def recommend_chart(columns: list[str], rows: list[dict[str, Any]], question: str = "") -> ChartSpec:
    """Infer the best visualization spec from result shape and column types."""
    if not columns or not rows:
        return ChartSpec(chart_type="table", title="Empty Result", reason="No rows returned.")

    if len(rows) == 1 and len(columns) <= 3:
        single_numeric_cols = [c for c in columns if _is_numeric(rows[0].get(c))]
        if single_numeric_cols:
            return ChartSpec(
                chart_type="kpi",
                y_keys=single_numeric_cols,
                title=question[:60] if question else "Summary Metric",
                reason="Single-row numeric aggregation.",
            )

    numeric_cols: list[str] = []
    categorical_cols: list[str] = []
    date_cols: list[str] = []

    sample_rows = rows[:20]
    for col in columns:
        non_null = [r.get(col) for r in sample_rows if r.get(col) is not None]
        if not non_null:
            categorical_cols.append(col)
            continue
        if all(_is_numeric(v) for v in non_null):
            numeric_cols.append(col)
        else:
            is_date_name = any(h in col.lower() for h in _DATE_COL_HINTS)
            is_date_val = all(isinstance(v, str) and bool(_DATE_LIKE_RE.match(v)) for v in non_null)
            if is_date_name or is_date_val:
                date_cols.append(col)
            else:
                categorical_cols.append(col)

    if date_cols and numeric_cols and len(rows) >= 2:
        return ChartSpec(
            chart_type="line",
            x_key=date_cols[0],
            y_keys=numeric_cols[:3],
            title="Trend Over Time",
            reason="Time-series dimension paired with numeric metric(s).",
        )

    if categorical_cols and numeric_cols and 2 <= len(rows) <= 30:
        return ChartSpec(
            chart_type="bar",
            x_key=categorical_cols[0],
            y_keys=numeric_cols[:2],
            title=f"{numeric_cols[0]} by {categorical_cols[0]}",
            reason="Categorical dimension with bounded row count.",
        )

    if not categorical_cols and len(numeric_cols) >= 2 and 3 <= len(rows) <= 200:
        return ChartSpec(
            chart_type="scatter",
            x_key=numeric_cols[0],
            y_keys=[numeric_cols[1]],
            title=f"{numeric_cols[1]} vs {numeric_cols[0]}",
            reason="Two numeric dimensions without category column.",
        )

    return ChartSpec(
        chart_type="table",
        title="Detailed Results",
        reason="Multi-column or high-cardinality tabular output.",
    )
