from __future__ import annotations

import asyncio
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import sqlglot
from sqlglot import exp

from app.core_agent.llm_client import LLMClientProtocol, LLMResponse
from app.core_agent.repair_loop import repair_sql_candidate
from app.core_agent.semantic_cache import SemanticQueryCache
from app.core_schema.models import DatabaseSchema
from app.core_schema.schema_linker import LinkedSchema, SchemaLinker
from app.core_schema.value_grounder import ValueGrounder
from app.core_sql.ast_guard import AstGuardResult, inspect_and_guard_sql
from app.core_sql.profiler import ChartSpec, recommend_chart
from app.core_sql.sandbox import SandboxExecutionResult, execute_readonly_sql

ProgressCallback = Callable[[str, dict[str, Any]], Awaitable[None]]

_SHARED_SYSTEM_PROMPT = (
    "You are an expert SQLite SQL generator. Generate ONE read-only SELECT or WITH CTE query using ONLY "
    "the provided tables, columns, FK_JOINS, Value Hints, and Business Rules. "
    "Use Net GMV formula ONLY when asked for GMV or net revenue; for refund/discount/count use the exact asked column. "
    "For monthly trends use GROUP BY SUBSTR(created_at, 1, 7). "
    "Do NOT join extra tables if all needed columns exist in one table. "
    "Handle dirty casing/abbreviations with IN (...) or UPPER(...) in both WHERE and GROUP BY. "
    'Return STRICT JSON with ONLY one key: {"sql": "<SQL>"}.'
)

_VARIANT_SPECS: list[tuple[str, float, str]] = [
    ("strict_ddl", 0.0, "Strategy: Emit the cleanest, minimal indexed query."),
    ("join_decomposition", 0.15, "Strategy: Double-check every FK join key and GROUP BY column."),
    ("dirty_data_aware", 0.25, "Strategy: Double-check dirty text casing, NULLs, and edge-case filters."),
]


@dataclass(slots=True)
class CandidateEvaluation:
    strategy: str
    raw_sql: str
    rewritten_sql: str | None
    ast_result: AstGuardResult
    exec_result: SandboxExecutionResult | None
    repaired: bool = False
    repair_error: str | None = None
    tokens_used: int = 0


@dataclass(slots=True)
class PipelineResult:
    db_id: str
    question: str
    sql: str
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    chart_spec: ChartSpec
    explain_plan: list[str]
    stage_timings_ms: dict[str, float]
    total_ms: float
    sql_execution_ms: float
    cache_hit: bool
    confidence: float
    linked_tables: list[str]
    bridge_tables: list[str]
    value_hints: list[dict[str, Any]]
    candidates_evaluated: int
    repairs_triggered: int
    tokens_total: int
    error: str | None = None


def _normalize_cell(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, float):
        return round(val, 4)
    if isinstance(val, int):
        return val
    return str(val).strip()


def result_signature(sql: str, rows: list[dict[str, Any]]) -> tuple[Any, ...]:
    """Compute canonical order-aware (when ORDER BY present) or multiset row signature."""
    has_order_by = False
    try:
        parsed = sqlglot.parse_one(sql, read="sqlite")
        if parsed and parsed.find(exp.Order) is not None:
            has_order_by = True
    except Exception:
        has_order_by = "order by" in sql.lower()

    normalized_rows = [tuple(_normalize_cell(v) for v in row.values()) for row in rows]
    if has_order_by:
        return ("ordered", tuple(normalized_rows))
    counts = Counter(normalized_rows)
    return ("unordered", tuple(sorted(counts.items(), key=lambda item: repr(item[0]))))


def _build_candidate_prompt(question: str, linked: LinkedSchema) -> str:
    schema_block = linked.compact_prompt or linked.pruned_ddl
    value_lines = "\n".join(
        f"- {vm.table}.{vm.column}: IN ({', '.join(repr(v) for v in vm.matched_values)}) [for '{vm.query_phrase}']"
        for vm in linked.value_matches
    )
    rule_lines = "\n".join(f"- {r}" for r in linked.business_rules)

    sections = [
        f"Question: {question}",
        f"Schema (SQLite):\n{schema_block}",
    ]
    if value_lines:
        sections.append(f"Value Hints (dirty variants):\n{value_lines}")
    if rule_lines:
        sections.append(f"Business Rules:\n{rule_lines}")
    return "\n\n".join(sections)


def _check_fk_join_sanity(sql: str, schema: DatabaseSchema) -> str | None:
    """Detect obvious wrong-key JOIN conditions (e.g. dept_id = student_id) against schema FK graph."""
    try:
        root = sqlglot.parse_one(sql, read=schema.dialect)
    except Exception:
        return None
    if root is None:
        return None

    alias_map: dict[str, str] = {}
    for tbl in root.find_all(exp.Table):
        if tbl.name:
            t_low = tbl.name.lower()
            alias_map[t_low] = t_low
            if tbl.alias:
                alias_map[tbl.alias.lower()] = t_low

    valid_fk_pairs: set[tuple[str, str, str, str]] = set()
    tables_with_fk: set[tuple[str, str]] = set()
    for fk in schema.foreign_keys:
        ft, fc = fk.from_table.lower(), fk.from_column.lower()
        tt, tc = fk.to_table.lower(), fk.to_column.lower()
        valid_fk_pairs.add((ft, fc, tt, tc))
        valid_fk_pairs.add((tt, tc, ft, fc))
        tables_with_fk.add((ft, tt))
        tables_with_fk.add((tt, ft))

    for join_node in root.find_all(exp.Join):
        on_expr = join_node.args.get("on")
        if on_expr is None:
            continue
        for eq in on_expr.find_all(exp.EQ):
            left, right = eq.left, eq.right
            if isinstance(left, exp.Column) and isinstance(right, exp.Column):
                lt = alias_map.get((left.table or "").lower(), "")
                rt = alias_map.get((right.table or "").lower(), "")
                lc, rc = left.name.lower(), right.name.lower()
                if lt and rt and lt != rt:
                    if (lt, rt) in tables_with_fk and (lt, lc, rt, rc) not in valid_fk_pairs:
                        return f"Wrong JOIN condition {lt}.{lc} = {rt}.{rc}; follow exact FK_JOINS."
                    if (lt, rt) not in tables_with_fk and lc != rc and not (
                        lc.endswith("_code") and rc.endswith("_code")
                    ):
                        return f"Unrelated tables joined on {lt}.{lc} = {rt}.{rc}; verify FK_JOINS."
    return None


def _expand_dirty_value_filters(
    sql: str,
    schema: DatabaseSchema,
    value_grounder: ValueGrounder,
) -> str:
    """Expand single-literal equality predicates on dirty columns to IN (all matching variants)."""
    try:
        root = sqlglot.parse_one(sql, read=schema.dialect)
    except Exception:
        return sql
    if root is None:
        return sql

    alias_map: dict[str, str] = {}
    ref_tables: list[str] = []
    for tbl in root.find_all(exp.Table):
        if tbl.name and tbl.name in schema.tables:
            t_name = tbl.name
            if t_name not in ref_tables:
                ref_tables.append(t_name)
            alias_map[t_name.lower()] = t_name
            if tbl.alias:
                alias_map[tbl.alias.lower()] = t_name

    if not ref_tables:
        return sql

    changed = False
    for eq in list(root.find_all(exp.EQ)):
        if isinstance(eq.this, exp.Column) and isinstance(eq.expression, exp.Literal) and eq.expression.is_string:
            col_name = eq.this.name
            qual = (eq.this.table or "").lower()
            target_table: str | None = None
            if qual and qual in alias_map:
                target_table = alias_map[qual]
            elif not qual and len(ref_tables) == 1:
                target_table = ref_tables[0]
            elif not qual:
                for rt in ref_tables:
                    if schema.tables[rt].get_column(col_name) is not None:
                        target_table = rt
                        break
            if not target_table:
                continue
            variants = value_grounder.variants_for(target_table, col_name, str(eq.expression.this))
            if len(variants) > 1:
                in_expr = exp.In(
                    this=eq.this.copy(),
                    expressions=[exp.Literal.string(v) for v in variants],
                )
                eq.replace(in_expr)
                changed = True

    # Align GROUP BY bare columns to UPPER(col) if SELECT projects UPPER(col)
    if isinstance(root, exp.Select):
        upper_cols: set[str] = set()
        for u in root.find_all(exp.Upper):
            if isinstance(u.this, exp.Column):
                upper_cols.add(u.this.name.lower())
        grp = root.args.get("group")
        if upper_cols and isinstance(grp, exp.Group):
            for idx, g_expr in enumerate(grp.expressions):
                if isinstance(g_expr, exp.Column) and g_expr.name.lower() in upper_cols:
                    grp.expressions[idx] = exp.Upper(this=g_expr.copy())
                    changed = True

    return root.sql(dialect=schema.dialect) if changed else sql


class SQLPilotPipeline:
    """End-to-end NL2SQL orchestrator: Cache -> Link -> Parallel Gen -> Repair -> Vote -> Execute."""

    def __init__(
        self,
        llm: LLMClientProtocol,
        cache: SemanticQueryCache,
        max_sql_limit: int = 500,
        sandbox_timeout_ms: int = 1500,
    ) -> None:
        self.llm = llm
        self.cache = cache
        self.max_sql_limit = max_sql_limit
        self.sandbox_timeout_ms = sandbox_timeout_ms

    async def _emit(
        self,
        callback: ProgressCallback | None,
        event: str,
        payload: dict[str, Any],
    ) -> None:
        if callback is not None:
            await callback(event, payload)

    async def run(
        self,
        schema: DatabaseSchema,
        linker: SchemaLinker,
        question: str,
        use_cache: bool = True,
        num_candidates: int = 3,
        progress_cb: ProgressCallback | None = None,
    ) -> PipelineResult:
        t_start = time.perf_counter()
        timings: dict[str, float] = {}

        # Stage 1: Schema Linking & Value Grounding (fast, ~10-30ms in-memory; also provides entity signature for safe caching)
        await self._emit(progress_cb, "stage_start", {"stage": "schema_linking"})
        t_link = time.perf_counter()
        linked = linker.link(question, top_k=4, include_value_grounding=True)
        timings["schema_link_ms"] = round((time.perf_counter() - t_link) * 1000.0, 2)

        grounded_flat = [v for vm in linked.value_matches for v in vm.matched_values]
        value_hints_payload = [
            {
                "table": vm.table,
                "column": vm.column,
                "matched_values": vm.matched_values,
                "query_phrase": vm.query_phrase,
                "score": vm.score,
            }
            for vm in linked.value_matches
        ]
        await self._emit(
            progress_cb,
            "schema_linked",
            {
                "selected_tables": linked.selected_tables,
                "bridge_tables": linked.bridge_tables,
                "value_hints": value_hints_payload,
                "duration_ms": timings["schema_link_ms"],
            },
        )

        # Stage 0/Tier 0: Semantic Cache lookup
        if use_cache:
            t_cache = time.perf_counter()
            cached = await self.cache.lookup(
                db_id=schema.db_id,
                schema_hash=schema.schema_hash,
                question=question,
                grounded_values=grounded_flat,
            )
            timings["cache_lookup_ms"] = round((time.perf_counter() - t_cache) * 1000.0, 2)
            if cached is not None:
                t_ast = time.perf_counter()
                ast_res = inspect_and_guard_sql(
                    cached.sql,
                    schema=schema,
                    max_limit=self.max_sql_limit,
                    dialect=schema.dialect,
                )
                timings["ast_guard_ms"] = round((time.perf_counter() - t_ast) * 1000.0, 2)
                if ast_res.allowed and ast_res.rewritten_sql:
                    exec_res = await execute_readonly_sql(
                        schema,
                        ast_res.rewritten_sql,
                        timeout_ms=self.sandbox_timeout_ms,
                        max_rows=self.max_sql_limit,
                    )
                    timings["execute_ms"] = exec_res.execution_ms
                    if exec_res.success:
                        chart = recommend_chart(exec_res.columns, exec_res.rows, question)
                        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
                        res = PipelineResult(
                            db_id=schema.db_id,
                            question=question,
                            sql=ast_res.rewritten_sql,
                            columns=exec_res.columns,
                            rows=exec_res.rows,
                            row_count=exec_res.row_count,
                            chart_spec=chart,
                            explain_plan=exec_res.explain_plan,
                            stage_timings_ms=timings,
                            total_ms=total_ms,
                            sql_execution_ms=exec_res.execution_ms,
                            cache_hit=True,
                            confidence=0.99,
                            linked_tables=linked.selected_tables,
                            bridge_tables=linked.bridge_tables,
                            value_hints=value_hints_payload,
                            candidates_evaluated=1,
                            repairs_triggered=0,
                            tokens_total=0,
                        )
                        await self._emit(progress_cb, "completed", {"cache_hit": True, "total_ms": total_ms})
                        return res

        # Tier 1 + Tier 2: Adaptive Parallel Candidate Generation + AST Gate + Execution
        k = max(1, min(num_candidates, 5))
        variants = [_VARIANT_SPECS[i % len(_VARIANT_SPECS)] for i in range(k)]
        base_prompt = _build_candidate_prompt(question, linked)

        await self._emit(progress_cb, "stage_start", {"stage": "parallel_generation", "num_candidates": k})
        t_gen = time.perf_counter()

        first_batch = variants[:2] if k >= 3 else variants
        remaining_batch = variants[2:] if k >= 3 else []

        async def _gen_batch(batch: list[tuple[str, float, str]]) -> list[tuple[str, LLMResponse]]:
            tasks = [
                self.llm.generate_sql(
                    system_prompt=_SHARED_SYSTEM_PROMPT,
                    user_prompt=f"{base_prompt}\n\n{cue}",
                    temperature=temp,
                )
                for _, temp, cue in batch
            ]
            raw = await asyncio.gather(*tasks, return_exceptions=True)
            out: list[tuple[str, LLMResponse]] = []
            for (strat, _, _), resp in zip(batch, raw, strict=False):
                if isinstance(resp, LLMResponse):
                    out.append((strat, resp))
            return out

        candidates = await _gen_batch(first_batch)
        timings["generation_ms"] = round((time.perf_counter() - t_gen) * 1000.0, 2)

        tokens_total = sum(r.prompt_tokens + r.completion_tokens for _, r in candidates)

        async def _ast_and_exec(
            batch_cands: list[tuple[str, LLMResponse]],
        ) -> list[CandidateEvaluation]:
            batch_evals: list[CandidateEvaluation] = []
            exec_coros: list[tuple[int, Awaitable[SandboxExecutionResult]]] = []
            for strat, resp in batch_cands:
                ast_res = inspect_and_guard_sql(
                    resp.sql,
                    schema=schema,
                    max_limit=self.max_sql_limit,
                    dialect=schema.dialect,
                )
                rewritten = ast_res.rewritten_sql
                if ast_res.allowed and rewritten:
                    expanded = _expand_dirty_value_filters(rewritten, schema, linker.value_grounder)
                    if expanded != rewritten:
                        ast_res = inspect_and_guard_sql(
                            expanded,
                            schema=schema,
                            max_limit=self.max_sql_limit,
                            dialect=schema.dialect,
                        )
                        rewritten = ast_res.rewritten_sql
                ev = CandidateEvaluation(
                    strategy=strat,
                    raw_sql=resp.sql,
                    rewritten_sql=rewritten,
                    ast_result=ast_res,
                    exec_result=None,
                    tokens_used=resp.prompt_tokens + resp.completion_tokens,
                )
                batch_evals.append(ev)
                if ast_res.allowed and rewritten:
                    exec_coros.append(
                        (
                            len(batch_evals) - 1,
                            execute_readonly_sql(
                                schema,
                                rewritten,
                                timeout_ms=self.sandbox_timeout_ms,
                                max_rows=self.max_sql_limit,
                            ),
                        )
                    )
            if exec_coros:
                exec_results = await asyncio.gather(*(c for _, c in exec_coros))
                for (idx, _), exec_res in zip(exec_coros, exec_results, strict=False):
                    batch_evals[idx].exec_result = exec_res
            return batch_evals

        t_ast = time.perf_counter()
        evals = await _ast_and_exec(candidates)
        timings["ast_guard_ms"] = round((time.perf_counter() - t_ast) * 1000.0, 2)

        # Adaptive tie-breaker: only fire remaining candidates if first 2 did NOT reach unanimous non-empty consensus
        unanimous_two = False
        if len(evals) == 2 and all(
            e.ast_result.allowed
            and e.rewritten_sql
            and e.exec_result is not None
            and e.exec_result.success
            and e.exec_result.row_count > 0
            and _check_fk_join_sanity(e.rewritten_sql, schema) is None
            for e in evals
        ):
            sig0 = result_signature(evals[0].rewritten_sql or "", evals[0].exec_result.rows)  # type: ignore[union-attr]
            sig1 = result_signature(evals[1].rewritten_sql or "", evals[1].exec_result.rows)  # type: ignore[union-attr]
            if sig0 == sig1:
                unanimous_two = True

        if remaining_batch and not unanimous_two:
            t_gen2 = time.perf_counter()
            extra_cands = await _gen_batch(remaining_batch)
            timings["generation_ms"] = round(
                timings["generation_ms"] + (time.perf_counter() - t_gen2) * 1000.0, 2
            )
            tokens_total += sum(r.prompt_tokens + r.completion_tokens for _, r in extra_cands)
            candidates.extend(extra_cands)
            evals.extend(await _ast_and_exec(extra_cands))

        await self._emit(
            progress_cb,
            "candidates_generated",
            {"count": len(candidates), "duration_ms": timings["generation_ms"]},
        )
        await self._emit(
            progress_cb,
            "ast_verified",
            {
                "passed": sum(1 for e in evals if e.ast_result.allowed),
                "rejected": sum(1 for e in evals if not e.ast_result.allowed),
            },
        )
        timings["execute_ms"] = round(
            sum(e.exec_result.execution_ms for e in evals if e.exec_result is not None), 2
        )

        # Trigger targeted 1-hop repair for failed AST-schema or runtime-error candidates (only if needed or for broken candidates)
        repairs_triggered = 0
        repair_indices: list[tuple[int, str]] = []
        for idx, ev in enumerate(evals):
            if not ev.ast_result.allowed:
                # Only repair schema/syntax mistakes, not explicit security attacks
                err = "; ".join(ev.ast_result.violations)
                if "Forbidden" not in err and "blocked" not in err.lower():
                    repair_indices.append((idx, f"AST Validation Error: {err}"))
            elif ev.exec_result is not None and not ev.exec_result.success:
                repair_indices.append((idx, f"SQLite Execution Error: {ev.exec_result.error}"))
            elif ev.rewritten_sql:
                fk_err = _check_fk_join_sanity(ev.rewritten_sql, schema)
                if fk_err:
                    repair_indices.append((idx, fk_err))

        # If all succeeded with 0 rows and we have grounded value hints, repair candidate 0 once
        all_succeeded_empty = (
            bool(evals)
            and all(e.exec_result is not None and e.exec_result.success and e.exec_result.row_count == 0 for e in evals)
            and bool(linked.value_matches)
        )
        if all_succeeded_empty and not repair_indices:
            repair_indices.append(
                (
                    0,
                    "Query returned 0 rows. Check WHERE filter string casing/abbreviations against the Verified Database Cell Values.",
                )
            )

        if repair_indices:
            t_rep = time.perf_counter()
            any_valid_already = any(
                e.ast_result.allowed and e.exec_result is not None and e.exec_result.success
                for e in evals
            )
            max_repairs = 1 if any_valid_already else 2
            repair_targets = repair_indices[:max_repairs]
            repairs_triggered = len(repair_targets)
            repair_resps = await asyncio.gather(
                *[
                    repair_sql_candidate(
                        llm=self.llm,
                        question=question,
                        failed_sql=evals[idx].raw_sql,
                        error_message=err_msg,
                        linked_schema=linked,
                    )
                    for idx, err_msg in repair_targets
                ],
                return_exceptions=True,
            )
            repaired_exec_tasks: list[tuple[int, str, Awaitable[SandboxExecutionResult]]] = []
            for (idx, err_msg), rep_resp in zip(repair_targets, repair_resps, strict=False):
                if isinstance(rep_resp, LLMResponse):
                    rep_sql = _expand_dirty_value_filters(rep_resp.sql, schema, linker.value_grounder)
                    tokens_total += rep_resp.prompt_tokens + rep_resp.completion_tokens
                    rep_ast = inspect_and_guard_sql(
                        rep_sql,
                        schema=schema,
                        max_limit=self.max_sql_limit,
                        dialect=schema.dialect,
                    )
                    if rep_ast.allowed and rep_ast.rewritten_sql:
                        evals[idx].raw_sql = rep_sql
                        evals[idx].rewritten_sql = rep_ast.rewritten_sql
                        evals[idx].ast_result = rep_ast
                        evals[idx].repaired = True
                        evals[idx].repair_error = err_msg
                        repaired_exec_tasks.append(
                            (
                                idx,
                                rep_ast.rewritten_sql,
                                execute_readonly_sql(
                                    schema,
                                    rep_ast.rewritten_sql,
                                    timeout_ms=self.sandbox_timeout_ms,
                                    max_rows=self.max_sql_limit,
                                ),
                            )
                        )
            if repaired_exec_tasks:
                rep_exec_results = await asyncio.gather(*(t for _, _, t in repaired_exec_tasks))
                for (idx, _, _), exec_res in zip(repaired_exec_tasks, rep_exec_results, strict=False):
                    evals[idx].exec_result = exec_res
            timings["repair_ms"] = round((time.perf_counter() - t_rep) * 1000.0, 2)

        # Tier 3: Execution-Guided Majority Voting + EXPLAIN Cost Tie-Break
        valid_evals = [
            e
            for e in evals
            if e.ast_result.allowed and e.rewritten_sql and e.exec_result is not None and e.exec_result.success
        ]
        if not valid_evals:
            first_err = next(
                (
                    (e.exec_result.error if e.exec_result else None) or "; ".join(e.ast_result.violations)
                    for e in evals
                ),
                "No valid SQL candidate produced.",
            )
            total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            return PipelineResult(
                db_id=schema.db_id,
                question=question,
                sql=evals[0].raw_sql if evals else "",
                columns=[],
                rows=[],
                row_count=0,
                chart_spec=ChartSpec(chart_type="table", title="Query Failed"),
                explain_plan=[],
                stage_timings_ms=timings,
                total_ms=total_ms,
                sql_execution_ms=0.0,
                cache_hit=False,
                confidence=0.0,
                linked_tables=linked.selected_tables,
                bridge_tables=linked.bridge_tables,
                value_hints=value_hints_payload,
                candidates_evaluated=len(evals),
                repairs_triggered=repairs_triggered,
                tokens_total=tokens_total,
                error=first_err,
            )

        clusters: dict[tuple[Any, ...], list[CandidateEvaluation]] = {}
        for ev in valid_evals:
            assert ev.exec_result is not None and ev.rewritten_sql is not None
            sig = result_signature(ev.rewritten_sql, ev.exec_result.rows)
            clusters.setdefault(sig, []).append(ev)

        def _cluster_rank(item: tuple[tuple[Any, ...], list[CandidateEvaluation]]) -> tuple[float, float, float]:
            _, members = item
            is_non_empty = any(m.exec_result is not None and m.exec_result.row_count > 0 for m in members)
            weight = 0.0
            for m in members:
                w = 1.0 if (m.exec_result and m.exec_result.row_count > 0) else 0.25
                if m.rewritten_sql and _check_fk_join_sanity(m.rewritten_sql, schema) is not None:
                    w *= 0.2
                weight += w
            if not is_non_empty:
                weight *= 0.25
            min_cost = min(m.exec_result.explain_cost_score for m in members if m.exec_result)
            min_lat = min(m.exec_result.execution_ms for m in members if m.exec_result)
            return (-weight, min_cost, min_lat)

        best_sig, winning_cluster = sorted(clusters.items(), key=_cluster_rank)[0]
        _ = best_sig
        winner = min(
            winning_cluster,
            key=lambda m: (
                m.exec_result.explain_cost_score if m.exec_result else 999.0,
                m.exec_result.execution_ms if m.exec_result else 9999.0,
            ),
        )
        assert winner.rewritten_sql is not None and winner.exec_result is not None

        confidence = round(len(winning_cluster) / max(1, len(valid_evals)), 3)
        chart = recommend_chart(winner.exec_result.columns, winner.exec_result.rows, question)

        if use_cache:
            await self.cache.store(
                db_id=schema.db_id,
                schema_hash=schema.schema_hash,
                question=question,
                sql=winner.rewritten_sql,
                grounded_values=grounded_flat,
            )

        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        await self._emit(
            progress_cb,
            "executed",
            {
                "row_count": winner.exec_result.row_count,
                "confidence": confidence,
                "explain_cost_score": winner.exec_result.explain_cost_score,
            },
        )
        await self._emit(progress_cb, "completed", {"cache_hit": False, "total_ms": total_ms})

        return PipelineResult(
            db_id=schema.db_id,
            question=question,
            sql=winner.rewritten_sql,
            columns=winner.exec_result.columns,
            rows=winner.exec_result.rows,
            row_count=winner.exec_result.row_count,
            chart_spec=chart,
            explain_plan=winner.exec_result.explain_plan,
            stage_timings_ms=timings,
            total_ms=total_ms,
            sql_execution_ms=winner.exec_result.execution_ms,
            cache_hit=False,
            confidence=confidence,
            linked_tables=linked.selected_tables,
            bridge_tables=linked.bridge_tables,
            value_hints=value_hints_payload,
            candidates_evaluated=len(evals),
            repairs_triggered=repairs_triggered,
            tokens_total=tokens_total,
        )
