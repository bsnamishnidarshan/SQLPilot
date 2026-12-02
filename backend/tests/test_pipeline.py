from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.core_agent.llm_client import LLMResponse
from app.core_agent.pipeline import SQLPilotPipeline, result_signature
from app.core_agent.semantic_cache import SemanticQueryCache
from app.core_schema.introspector import introspect_sqlite
from app.core_schema.models import DatabaseSchema
from app.core_schema.schema_linker import HashNGramEmbedder, SchemaLinker
from data.seed_enterprise_db import seed_database


class ScriptedLLMClient:
    """Deterministic async test double for verifying voting, repair, and caching."""

    def __init__(self, handler: Any) -> None:
        self.handler = handler
        self.calls: list[tuple[str, str, float]] = []

    async def generate_sql(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
    ) -> LLMResponse:
        self.calls.append((system_prompt, user_prompt, temperature))
        sql = self.handler(system_prompt, user_prompt, temperature, len(self.calls))
        await asyncio.sleep(0.005)
        return LLMResponse(
            sql=sql,
            reasoning="test",
            raw_text=sql,
            prompt_tokens=100,
            completion_tokens=40,
            latency_ms=5.0,
            model="scripted-test",
        )


@pytest.fixture(scope="module")
def enterprise_env(tmp_path_factory: pytest.TempPathFactory) -> tuple[DatabaseSchema, SchemaLinker, HashNGramEmbedder]:
    db_path = tmp_path_factory.mktemp("pipe_db") / "enterprise_quickcommerce.sqlite"
    seed_database(db_path, seed=42)
    schema = introspect_sqlite("enterprise_quickcommerce", db_path)
    embedder = HashNGramEmbedder()
    linker = SchemaLinker(schema=schema, embedder=embedder)
    yield schema, linker, embedder
    linker.value_grounder.close()


@pytest.mark.asyncio
async def test_semantic_cache_hit_and_entity_guard(
    enterprise_env: tuple[DatabaseSchema, SchemaLinker, HashNGramEmbedder],
) -> None:
    schema, linker, embedder = enterprise_env

    def handler(_sys: str, user_prompt: str, _temp: float, _idx: int) -> str:
        question_line = user_prompt.splitlines()[0]
        if "Mumbai" in question_line:
            return "SELECT COUNT(*) AS cnt FROM dark_stores WHERE UPPER(city) IN ('MUMBAI', 'BOM')"
        return "SELECT COUNT(*) AS cnt FROM dark_stores WHERE UPPER(city) IN ('BENGALURU', 'BLR', 'BANGALORE')"

    llm = ScriptedLLMClient(handler)
    cache = SemanticQueryCache(embedder=embedder, redis_url="redis://127.0.0.1:6399/9", similarity_threshold=0.95)
    pipeline = SQLPilotPipeline(llm=llm, cache=cache)

    res1 = await pipeline.run(
        schema,
        linker,
        "How many dark stores are in Bengaluru?",
        use_cache=True,
        num_candidates=2,
    )
    assert res1.cache_hit is False
    assert res1.row_count == 1
    assert res1.rows[0]["cnt"] == 6
    calls_after_first = len(llm.calls)

    # Identical / near-identical question should hit cache in < 150ms without calling LLM
    res2 = await pipeline.run(
        schema,
        linker,
        "How many dark stores are in Bengaluru?",
        use_cache=True,
        num_candidates=2,
    )
    assert res2.cache_hit is True
    assert res2.total_ms < 150.0
    assert res2.tokens_total == 0
    assert len(llm.calls) == calls_after_first

    # Different city entity must NOT falsely hit the Bengaluru cache entry!
    res3 = await pipeline.run(
        schema,
        linker,
        "How many dark stores are in Mumbai?",
        use_cache=True,
        num_candidates=2,
    )
    assert res3.cache_hit is False
    assert res3.rows[0]["cnt"] == 5


@pytest.mark.asyncio
async def test_repair_loop_recovers_broken_column(
    enterprise_env: tuple[DatabaseSchema, SchemaLinker, HashNGramEmbedder],
) -> None:
    schema, linker, embedder = enterprise_env

    def handler(sys_prompt: str, _user: str, _temp: float, _idx: int) -> str:
        if "fixing a broken" in sys_prompt.lower():
            return "SELECT city_name, city_code FROM cities ORDER BY city_id"
        # Broken column name triggers AST validation error -> 1-hop repair
        return "SELECT city_title, city_code FROM cities ORDER BY city_id"

    llm = ScriptedLLMClient(handler)
    cache = SemanticQueryCache(embedder=embedder, redis_url="redis://127.0.0.1:6399/9")
    pipeline = SQLPilotPipeline(llm=llm, cache=cache)

    res = await pipeline.run(
        schema,
        linker,
        "List all city names and codes",
        use_cache=False,
        num_candidates=1,
    )
    assert res.error is None
    assert res.repairs_triggered == 1
    assert res.row_count == 6
    assert res.rows[0]["city_code"] == "BLR"


@pytest.mark.asyncio
async def test_execution_guided_majority_voting(
    enterprise_env: tuple[DatabaseSchema, SchemaLinker, HashNGramEmbedder],
) -> None:
    schema, linker, embedder = enterprise_env

    def handler(_sys: str, _user: str, temp: float, _idx: int) -> str:
        if temp == 0.0:
            # Candidate 1: exact count (6)
            return "SELECT COUNT(*) AS store_total FROM dark_stores WHERE city_id = 1"
        if temp < 0.2:
            # Candidate 2: different SQL, same consensus result (6)
            return "SELECT COUNT(store_id) AS total_stores FROM dark_stores JOIN cities ON dark_stores.city_id = cities.city_id WHERE cities.city_code = 'BLR'"
        # Candidate 3: wrong filter returning 0
        return "SELECT COUNT(*) AS store_total FROM dark_stores WHERE city = 'NONEXISTENT'"

    llm = ScriptedLLMClient(handler)
    cache = SemanticQueryCache(embedder=embedder, redis_url="redis://127.0.0.1:6399/9")
    pipeline = SQLPilotPipeline(llm=llm, cache=cache)

    res = await pipeline.run(
        schema,
        linker,
        "Count dark stores for city_id 1",
        use_cache=False,
        num_candidates=3,
    )
    assert res.error is None
    assert list(res.rows[0].values())[0] == 6
    assert res.confidence >= 0.66


def test_result_signature_equivalence() -> None:
    sig_a = result_signature("SELECT a, b FROM cities", [{"a": 1, "b": "BLR"}, {"a": 2, "b": "BOM"}])
    sig_b = result_signature("SELECT a AS x, b AS y FROM cities", [{"x": 2, "y": "BOM"}, {"x": 1, "y": "BLR"}])
    assert sig_a == sig_b

    ord_a = result_signature("SELECT a FROM cities ORDER BY a", [{"a": 1}, {"a": 2}])
    ord_b = result_signature("SELECT a FROM cities ORDER BY a DESC", [{"a": 2}, {"a": 1}])
    assert ord_a != ord_b
