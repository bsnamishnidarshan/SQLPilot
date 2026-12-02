from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import desc, select

from app.db.models import EvalReportRecord
from app.db.schemas import EvalRunRequest
from app.state import AppContainer

router = APIRouter(prefix="/api/v1/eval", tags=["eval"])


@router.get("/latest")
async def get_latest_eval(request: Request) -> dict[str, Any]:
    container: AppContainer = request.app.state.container
    artifact_path = Path(container.settings.artifacts_dir) / "eval_report.json"
    if artifact_path.exists():
        data = json.loads(artifact_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data

    async with container.session_factory() as session:
        stmt = select(EvalReportRecord).order_by(desc(EvalReportRecord.created_at)).limit(1)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is not None:
            parsed = json.loads(row.report_json)
            if isinstance(parsed, dict):
                return parsed

    return {
        "status": "no_eval_run_yet",
        "message": "Run `python scripts/run_eval.py` or POST /api/v1/eval/run to generate real benchmark metrics.",
        "baseline_ex_pct": None,
        "sqlpilot_ex_pct": None,
        "ex_lift_pct": None,
        "ves_pct": None,
        "security_block_rate_pct": None,
        "latency_p50_ms": None,
        "latency_p95_ms": None,
        "latency_p99_ms": None,
        "cache_hit_p50_ms": None,
        "failure_taxonomy": {},
        "suites": [],
    }


@router.post("/run")
async def trigger_eval_run(payload: EvalRunRequest, request: Request) -> dict[str, Any]:
    from app.eval.runner import run_full_evaluation

    container: AppContainer = request.app.state.container
    if not container.settings.llm_api_key and container.settings.llm_provider not in {"ollama", "vllm"}:
        raise HTTPException(
            status_code=400,
            detail="LLM_API_KEY is not configured. Configure an OpenAI/Gemini/Groq key or Ollama/vLLM endpoint.",
        )

    artifact_path = Path(container.settings.artifacts_dir) / "eval_report.json"
    report = await run_full_evaluation(
        settings=container.settings,
        registry=container.registry,
        llm_client=container.llm_client,
        output_path=artifact_path,
        suite_filter=payload.suite,
        max_cases_per_suite=payload.limit,
    )

    try:
        async with container.session_factory() as session:
            rec = EvalReportRecord(
                run_name=payload.suite,
                baseline_ex_pct=float(report["baseline_ex_pct"]),
                sqlpilot_ex_pct=float(report["sqlpilot_ex_pct"]),
                ex_lift_pct=float(report["ex_lift_pct"]),
                ves_pct=float(report["ves_pct"]),
                security_block_rate_pct=float(report["security_block_rate_pct"]),
                latency_p50_ms=float(report["latency_p50_ms"]),
                latency_p95_ms=float(report["latency_p95_ms"]),
                latency_p99_ms=float(report["latency_p99_ms"]),
                report_json=json.dumps(report),
            )
            session.add(rec)
            await session.commit()
    except Exception:
        pass

    return report
