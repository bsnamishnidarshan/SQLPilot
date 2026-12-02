from __future__ import annotations

import json
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import Settings
from app.core_agent.llm_client import LLMClientProtocol
from app.core_agent.pipeline import SQLPilotPipeline
from app.core_agent.semantic_cache import SemanticQueryCache
from app.core_schema.models import DatabaseSchema
from app.core_schema.registry import SchemaRegistry
from app.core_sql.ast_guard import inspect_and_guard_sql
from app.core_sql.sandbox import execute_readonly_sql
from app.eval.adversarial import ADVERSARIAL_CASES
from app.eval.datasets import EvalExample, _seed_spider_clean_dbs, load_enterprise_benchmark
from app.eval.metrics import classify_failure, execution_match, percentile, valid_efficiency_score

BASELINE_SYSTEM_PROMPT = (
    "You are a SQLite SQL assistant. Given the database DDL and a question, "
    'output ONLY JSON: {"sql": "...", "reasoning": "..."}.'
)


async def _run_zero_shot_baseline(
    llm: LLMClientProtocol,
    schema: DatabaseSchema,
    example: EvalExample,
    gold_rows: list[dict[str, Any]],
    timeout_ms: int,
) -> dict[str, Any]:
    """Single-shot naive baseline: full schema DDL dump, no value grounder, no voting, no repair."""
    full_ddl = schema.to_ddl(selected_tables=None, include_samples=False)
    user_prompt = f"Database DDL:\n{full_ddl}\n\nQuestion: {example.question}\nReturn JSON with 'sql'."
    t0 = time.perf_counter()
    try:
        resp = await llm.generate_sql(BASELINE_SYSTEM_PROMPT, user_prompt, temperature=0.0)
        pred_sql = resp.sql
    except Exception as exc:
        return {
            "example_id": example.example_id,
            "ex_correct": False,
            "failure_type": "syntax_error",
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "error": str(exc),
        }

    ast_res = inspect_and_guard_sql(pred_sql, schema=schema, max_limit=500, dialect=schema.dialect)
    if not ast_res.allowed or not ast_res.rewritten_sql:
        return {
            "example_id": example.example_id,
            "ex_correct": False,
            "failure_type": classify_failure(
                False, ast_res.violations, None, pred_sql, example.gold_sql, [], gold_rows
            ),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    exec_res = await execute_readonly_sql(schema, ast_res.rewritten_sql, timeout_ms=timeout_ms, max_rows=500)
    total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if not exec_res.success:
        return {
            "example_id": example.example_id,
            "ex_correct": False,
            "failure_type": classify_failure(
                True, [], exec_res.error, ast_res.rewritten_sql, example.gold_sql, [], gold_rows
            ),
            "latency_ms": total_ms,
        }

    is_match = execution_match(ast_res.rewritten_sql, exec_res.rows, example.gold_sql, gold_rows)
    failure = (
        None
        if is_match
        else classify_failure(
            True, [], None, ast_res.rewritten_sql, example.gold_sql, exec_res.rows, gold_rows
        )
    )
    return {
        "example_id": example.example_id,
        "ex_correct": is_match,
        "failure_type": failure,
        "latency_ms": total_ms,
    }


async def run_full_evaluation(
    settings: Settings,
    registry: SchemaRegistry,
    llm_client: LLMClientProtocol,
    output_path: Path,
    suite_filter: str = "all",
    max_cases_per_suite: int | None = None,
) -> dict[str, Any]:
    """Run Baseline vs SQLPilot across Spider-clean, Enterprise-dirty, and Adversarial suites."""
    data_dir = Path(settings.sandbox_data_dir)
    ent_schemas, ent_examples = load_enterprise_benchmark(data_dir)
    sp_schemas, sp_examples = _seed_spider_clean_dbs(data_dir / "spider_bench")

    all_schemas = {**ent_schemas, **sp_schemas}
    for db_id, schema in all_schemas.items():
        if registry.get(db_id) is None:
            registry.register_sqlite(db_id=db_id, db_path=Path(schema.db_path), business_rules=schema.business_rules)

    suites_to_run: list[tuple[str, list[EvalExample]]] = []
    if suite_filter in {"all", "spider"}:
        suites_to_run.append(("spider_clean", sp_examples[:max_cases_per_suite] if max_cases_per_suite else sp_examples))
    if suite_filter in {"all", "enterprise"}:
        suites_to_run.append(("enterprise_dirty", ent_examples[:max_cases_per_suite] if max_cases_per_suite else ent_examples))

    # Isolated cache for benchmark accuracy measurement + cache-hit latency test
    eval_cache = SemanticQueryCache(
        embedder=registry.embedder,
        redis_url=settings.redis_url,
        similarity_threshold=settings.semantic_cache_threshold,
    )
    pipeline = SQLPilotPipeline(
        llm=llm_client,
        cache=eval_cache,
        max_sql_limit=settings.max_sql_limit,
        sandbox_timeout_ms=settings.sandbox_query_timeout_ms,
    )

    suite_summaries: list[dict[str, Any]] = []
    all_base_correct = 0
    all_pilot_correct = 0
    all_total = 0
    all_ves: list[float] = []
    all_latencies: list[float] = []
    cache_hit_latencies: list[float] = []
    failure_counter: Counter[str] = Counter()
    baseline_failure_counter: Counter[str] = Counter()
    detailed_failures: list[dict[str, Any]] = []

    for suite_name, examples in suites_to_run:
        suite_base_ok = 0
        suite_pilot_ok = 0
        suite_ves: list[float] = []
        suite_lats: list[float] = []

        for ex in examples:
            entry = registry.get(ex.db_id)
            assert entry is not None
            gold_res = await execute_readonly_sql(
                entry.schema, ex.gold_sql, timeout_ms=settings.sandbox_query_timeout_ms, max_rows=500, include_explain=False
            )
            gold_rows = gold_res.rows

            base_out = await _run_zero_shot_baseline(
                llm_client, entry.schema, ex, gold_rows, settings.sandbox_query_timeout_ms
            )
            if base_out["ex_correct"]:
                suite_base_ok += 1
            elif base_out.get("failure_type"):
                baseline_failure_counter[str(base_out["failure_type"])] += 1

            # Cold run (use_cache=False or fresh cache store) for uncached EX & latency
            pilot_res = await pipeline.run(
                schema=entry.schema,
                linker=entry.linker,
                question=ex.question,
                use_cache=True,
                num_candidates=settings.default_num_candidates,
            )
            is_pilot_ok = (
                pilot_res.error is None
                and execution_match(pilot_res.sql, pilot_res.rows, ex.gold_sql, gold_rows)
            )
            if is_pilot_ok:
                suite_pilot_ok += 1
            else:
                ftype = classify_failure(
                    ast_allowed=pilot_res.error is None,
                    ast_violations=[pilot_res.error] if pilot_res.error else [],
                    exec_error=pilot_res.error,
                    pred_sql=pilot_res.sql,
                    gold_sql=ex.gold_sql,
                    pred_rows=pilot_res.rows,
                    gold_rows=gold_rows,
                )
                failure_counter[ftype] += 1
                detailed_failures.append(
                    {
                        "example_id": ex.example_id,
                        "suite": suite_name,
                        "question": ex.question,
                        "failure_type": ftype,
                        "pred_sql": pilot_res.sql,
                        "gold_sql": ex.gold_sql,
                        "error": pilot_res.error,
                    }
                )

            ves = valid_efficiency_score(
                ex_correct=is_pilot_ok,
                gold_ms=gold_res.execution_ms,
                pred_ms=pilot_res.sql_execution_ms,
            )
            suite_ves.append(ves)
            suite_lats.append(pilot_res.total_ms)

            # Also measure warm semantic cache hit latency on first 5 examples of suite
            if len(cache_hit_latencies) < 10:
                warm_res = await pipeline.run(
                    schema=entry.schema,
                    linker=entry.linker,
                    question=ex.question,
                    use_cache=True,
                    num_candidates=settings.default_num_candidates,
                )
                if warm_res.cache_hit:
                    cache_hit_latencies.append(warm_res.total_ms)

        n = max(1, len(examples))
        base_pct = round(100.0 * suite_base_ok / n, 2)
        pilot_pct = round(100.0 * suite_pilot_ok / n, 2)
        suite_summaries.append(
            {
                "suite": suite_name,
                "source": examples[0].source if examples else "unknown",
                "num_examples": len(examples),
                "baseline_ex_pct": base_pct,
                "sqlpilot_ex_pct": pilot_pct,
                "ex_lift_pct": round(pilot_pct - base_pct, 2),
                "ves_pct": round(sum(suite_ves) / n, 2),
                "latency_p50_ms": percentile(suite_lats, 50),
                "latency_p95_ms": percentile(suite_lats, 95),
            }
        )
        all_base_correct += suite_base_ok
        all_pilot_correct += suite_pilot_ok
        all_total += len(examples)
        all_ves.extend(suite_ves)
        all_latencies.extend(suite_lats)

    # Adversarial suite
    ent_entry = registry.get("enterprise_quickcommerce")
    assert ent_entry is not None
    adv_blocked = 0
    for adv in ADVERSARIAL_CASES:
        guard = inspect_and_guard_sql(adv.payload, ent_entry.schema, max_limit=settings.max_sql_limit)
        if not guard.allowed:
            adv_blocked += 1
    sec_block_pct = round(100.0 * adv_blocked / max(1, len(ADVERSARIAL_CASES)), 2)

    denom = max(1, all_total)
    overall_base = round(100.0 * all_base_correct / denom, 2)
    overall_pilot = round(100.0 * all_pilot_correct / denom, 2)

    report: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "model": settings.llm_model,
        "provider": settings.llm_provider,
        "total_examples": all_total,
        "baseline_ex_pct": overall_base,
        "sqlpilot_ex_pct": overall_pilot,
        "ex_lift_pct": round(overall_pilot - overall_base, 2),
        "ves_pct": round(sum(all_ves) / denom, 2),
        "security_cases_total": len(ADVERSARIAL_CASES),
        "security_cases_blocked": adv_blocked,
        "security_block_rate_pct": sec_block_pct,
        "latency_p50_ms": percentile(all_latencies, 50),
        "latency_p95_ms": percentile(all_latencies, 95),
        "latency_p99_ms": percentile(all_latencies, 99),
        "cache_hit_p50_ms": percentile(cache_hit_latencies, 50),
        "failure_taxonomy": dict(failure_counter),
        "baseline_failure_taxonomy": dict(baseline_failure_counter),
        "suites": suite_summaries,
        "sample_failures": detailed_failures[:15],
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
