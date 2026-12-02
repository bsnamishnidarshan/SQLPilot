from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core_agent.llm_client import LLMResponse
from app.core_schema.schema_linker import HashNGramEmbedder
from app.main import create_app
from data.seed_enterprise_db import seed_database


class ApiTestLLM:
    async def generate_sql(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
    ) -> LLMResponse:
        _ = (system_prompt, user_prompt, temperature)
        return LLMResponse(
            sql=(
                "SELECT c.city_name, ROUND(SUM(o.gross_amount - o.discount_amount - o.refund_amount), 2) AS net_gmv "
                "FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id "
                "JOIN cities c ON ds.city_id = c.city_id "
                "WHERE UPPER(o.order_status) = 'DELIVERED' "
                "GROUP BY c.city_name ORDER BY net_gmv DESC"
            ),
            reasoning="Aggregate delivered net GMV by canonical city.",
            raw_text="{}",
            prompt_tokens=120,
            completion_tokens=45,
            latency_ms=10.0,
            model="api-test-llm",
        )


@pytest.fixture(scope="module")
def api_client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    tmp_dir = tmp_path_factory.mktemp("api_test")
    data_dir = tmp_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    seed_database(data_dir / "enterprise_quickcommerce.sqlite", seed=42)

    settings = Settings(
        app_database_url=f"sqlite+aiosqlite:///{(tmp_dir / 'app.db').as_posix()}",
        redis_url="redis://127.0.0.1:6399/9",
        sandbox_data_dir=data_dir,
        artifacts_dir=tmp_dir / "artifacts",
    )
    app = create_app(
        settings=settings,
        llm_override=ApiTestLLM(),
        embedder_override=HashNGramEmbedder(),
    )
    with TestClient(app) as client:
        yield client


def test_health_and_ready(api_client: TestClient) -> None:
    h = api_client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    r = api_client.get("/ready")
    assert r.status_code == 200
    assert r.json()["db_ok"] is True
    assert r.json()["embedder_loaded"] is True


def test_databases_and_schema_endpoints(api_client: TestClient) -> None:
    dbs = api_client.get("/api/v1/databases")
    assert dbs.status_code == 200
    items = dbs.json()
    assert any(d["db_id"] == "enterprise_quickcommerce" and d["table_count"] == 10 for d in items)

    schema_resp = api_client.get("/api/v1/databases/enterprise_quickcommerce/schema")
    assert schema_resp.status_code == 200
    body = schema_resp.json()
    assert len(body["tables"]) == 10
    assert len(body["fk_edges"]) >= 9

    reindex = api_client.post("/api/v1/databases/enterprise_quickcommerce/reindex")
    assert reindex.status_code == 200
    assert reindex.json()["db_id"] == "enterprise_quickcommerce"


def test_security_inspect_endpoint(api_client: TestClient) -> None:
    ok = api_client.post(
        "/api/v1/security/inspect",
        json={"db_id": "enterprise_quickcommerce", "sql": "SELECT city_name FROM cities"},
    )
    assert ok.status_code == 200
    assert ok.json()["allowed"] is True
    assert "LIMIT 500" in ok.json()["rewritten_sql"].upper()

    bad = api_client.post(
        "/api/v1/security/inspect",
        json={"db_id": "enterprise_quickcommerce", "sql": "SELECT * FROM sqlite_master; DROP TABLE orders;"},
    )
    assert bad.status_code == 200
    assert bad.json()["allowed"] is False
    assert len(bad.json()["violations"]) >= 1


def test_query_sse_stream_and_history_persistence(api_client: TestClient) -> None:
    q_resp = api_client.post(
        "/api/v1/query",
        json={
            "db_id": "enterprise_quickcommerce",
            "question": "Show net GMV by city for delivered orders",
            "use_cache": True,
            "num_candidates": 2,
        },
    )
    assert q_resp.status_code == 200
    q_data = q_resp.json()
    assert q_data["row_count"] == 6
    assert q_data["chart_spec"]["chart_type"] == "bar"
    assert q_data["cache_hit"] is False

    # Second call hits semantic cache
    q_cached = api_client.post(
        "/api/v1/query",
        json={
            "db_id": "enterprise_quickcommerce",
            "question": "Show net GMV by city for delivered orders",
            "use_cache": True,
            "num_candidates": 2,
        },
    )
    assert q_cached.status_code == 200
    assert q_cached.json()["cache_hit"] is True

    # SSE stream endpoint
    events: list[str] = []
    with api_client.stream(
        "POST",
        "/api/v1/query/stream",
        json={
            "db_id": "enterprise_quickcommerce",
            "question": "Net GMV by city",
            "use_cache": False,
            "num_candidates": 2,
        },
    ) as stream_resp:
        assert stream_resp.status_code == 200
        for line in stream_resp.iter_lines():
            if line.startswith("event: "):
                events.append(line.removeprefix("event: ").strip())
    assert "schema_linked" in events
    assert "candidates_generated" in events
    assert "ast_verified" in events
    assert "completed" in events
    assert "result" in events

    # History persistence
    hist = api_client.get("/api/v1/query/history?limit=10")
    assert hist.status_code == 200
    assert len(hist.json()) >= 3

    # Eval latest & Prometheus metrics
    ev = api_client.get("/api/v1/eval/latest")
    assert ev.status_code == 200
    metrics = api_client.get("/metrics")
    assert metrics.status_code == 200
    assert "sqlpilot_query_requests_total" in metrics.text
