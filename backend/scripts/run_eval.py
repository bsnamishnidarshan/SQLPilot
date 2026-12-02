"""Run Baseline vs SQLPilot + Adversarial Evaluation Harness and emit artifacts/eval_report.json."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.core_agent.llm_client import OpenAICompatibleLLMClient
from app.core_schema.registry import SchemaRegistry
from app.core_schema.schema_linker import build_embedder
from app.eval.runner import run_full_evaluation


async def _async_main(suite: str, limit: int | None, output: Path) -> int:
    settings = get_settings()
    if not settings.llm_api_key and settings.llm_provider not in {"ollama", "vllm"}:
        print(
            "ERROR: LLM_API_KEY is not set and LLM_PROVIDER is not ollama/vllm. "
            "Configure .env or environment variables before running live evaluation.",
            file=sys.stderr,
        )
        return 2

    embedder = build_embedder(settings.embedding_model, allow_fallback=True)
    registry = SchemaRegistry(embedder=embedder, embedding_model=settings.embedding_model)
    llm_client = OpenAICompatibleLLMClient(
        provider=settings.llm_provider,
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
    )
    try:
        report = await run_full_evaluation(
            settings=settings,
            registry=registry,
            llm_client=llm_client,
            output_path=output,
            suite_filter=suite,
            max_cases_per_suite=limit,
        )
        print(json.dumps(report, indent=2))
        return 0
    finally:
        registry.close()
        await llm_client.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run SQLPilot benchmark evaluation suite.")
    parser.add_argument("--suite", choices=["all", "enterprise", "spider"], default="all")
    parser.add_argument("--limit", type=int, default=None, help="Optional cap on examples per suite.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "artifacts" / "eval_report.json",
    )
    args = parser.parse_args()
    code = asyncio.run(_async_main(args.suite, args.limit, args.output))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
