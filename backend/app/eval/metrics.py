from __future__ import annotations

import math
from typing import Any


def _row_canonical_multiset(rows: list[dict[str, Any]], ordered: bool) -> tuple[Any, ...]:
    from app.core_agent.pipeline import _normalize_cell

    def _norm_eval_cell(v: Any) -> Any:
        nv = _normalize_cell(v)
        if isinstance(nv, float):
            return round(nv, 2)
        return nv

    row_sigs = [
        tuple(sorted(repr(_norm_eval_cell(v)) for v in row.values()))
        for row in rows
    ]
    if ordered:
        return ("ordered", tuple(row_sigs))
    return ("unordered", tuple(sorted(row_sigs)))


def execution_match(
    pred_sql: str,
    pred_rows: list[dict[str, Any]],
    gold_sql: str,
    gold_rows: list[dict[str, Any]],
) -> bool:
    """Order-aware (when ORDER BY present in gold) or multiset execution accuracy."""
    gold_has_order = "order by" in gold_sql.lower()
    if gold_has_order and _row_canonical_multiset(pred_rows, True) == _row_canonical_multiset(gold_rows, True):
        return True
    return _row_canonical_multiset(pred_rows, False) == _row_canonical_multiset(gold_rows, False)


def valid_efficiency_score(
    ex_correct: bool,
    gold_ms: float,
    pred_ms: float,
) -> float:
    """Compute BIRD Valid Efficiency Score (VES) percentage contribution for one query."""
    if not ex_correct:
        return 0.0
    safe_pred = max(pred_ms, 0.25)
    safe_gold = max(gold_ms, 0.25)
    ratio = math.sqrt(safe_gold / safe_pred)
    return min(100.0, round(100.0 * min(ratio, 1.0), 2))


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(ordered[int(idx)], 2)
    frac = idx - lo
    return round(ordered[lo] * (1.0 - frac) + ordered[hi] * frac, 2)


def classify_failure(
    ast_allowed: bool,
    ast_violations: list[str],
    exec_error: str | None,
    pred_sql: str,
    gold_sql: str,
    pred_rows: list[dict[str, Any]],
    gold_rows: list[dict[str, Any]],
) -> str:
    """Classify an incorrect prediction into a concrete failure taxonomy."""
    if not ast_allowed:
        joined = " ".join(ast_violations).lower()
        if "unknown" in joined or "does not exist" in joined or "not found" in joined:
            return "schema_miss"
        return "syntax_error"
    if exec_error:
        low = exec_error.lower()
        if "timeout" in low:
            return "timeout"
        if "no such column" in low or "no such table" in low or "ambiguous" in low:
            return "schema_miss"
        return "syntax_error"

    pred_low = pred_sql.lower()
    gold_low = gold_sql.lower()
    if pred_low.count("join") != gold_low.count("join"):
        return "join_error"
    if len(pred_rows) == 0 and len(gold_rows) > 0:
        return "value_mismatch"
    if any(k in gold_low for k in ("sum(", "avg(", "count(", "group by", "having")):
        return "aggregation_error"
    return "value_mismatch"
