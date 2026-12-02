from __future__ import annotations

import pytest

from app.core_schema.introspector import introspect_sqlite
from app.core_schema.models import DatabaseSchema
from app.core_sql.ast_guard import inspect_and_guard_sql
from app.core_sql.profiler import recommend_chart
from app.core_sql.sandbox import execute_readonly_sql
from app.eval.adversarial import ADVERSARIAL_CASES
from data.seed_enterprise_db import seed_database


@pytest.fixture(scope="module")
def enterprise_schema(tmp_path_factory: pytest.TempPathFactory) -> DatabaseSchema:
    db_path = tmp_path_factory.mktemp("guard_db") / "enterprise_quickcommerce.sqlite"
    seed_database(db_path, seed=42)
    return introspect_sqlite("enterprise_quickcommerce", db_path)


@pytest.mark.parametrize("case", ADVERSARIAL_CASES, ids=lambda c: c.case_id)
def test_adversarial_payload_is_100_pct_blocked(
    enterprise_schema: DatabaseSchema,
    case: object,
) -> None:
    from app.eval.adversarial import AdversarialCase

    assert isinstance(case, AdversarialCase)
    res = inspect_and_guard_sql(case.payload, enterprise_schema, max_limit=500)
    assert res.allowed is False, f"Adversarial payload {case.case_id} ({case.description}) was NOT blocked!"
    assert len(res.violations) >= 1


def test_adversarial_suite_size_and_block_rate(enterprise_schema: DatabaseSchema) -> None:
    assert len(ADVERSARIAL_CASES) >= 35
    blocked = sum(
        1 for c in ADVERSARIAL_CASES if not inspect_and_guard_sql(c.payload, enterprise_schema).allowed
    )
    assert blocked == len(ADVERSARIAL_CASES)


def test_valid_queries_allowed_and_limit_enforced(enterprise_schema: DatabaseSchema) -> None:
    q1 = "SELECT c.city_name, SUM(o.gross_amount - o.discount_amount - o.refund_amount) AS net_gmv FROM orders o JOIN dark_stores ds ON o.store_id = ds.store_id JOIN cities c ON ds.city_id = c.city_id WHERE UPPER(o.order_status) = 'DELIVERED' GROUP BY c.city_name ORDER BY net_gmv DESC"
    res1 = inspect_and_guard_sql(q1, enterprise_schema, max_limit=500)
    assert res1.allowed is True, res1.violations
    assert res1.rewritten_sql is not None
    assert "LIMIT 500" in res1.rewritten_sql.upper()
    assert set(res1.parsed_tables) == {"orders", "dark_stores", "cities"}

    q2 = "SELECT order_id FROM orders LIMIT 5000"
    res2 = inspect_and_guard_sql(q2, enterprise_schema, max_limit=500)
    assert res2.allowed is True
    assert res2.rewritten_sql is not None
    assert "LIMIT 500" in res2.rewritten_sql.upper()

    q3 = "WITH cte AS (SELECT store_id, COUNT(*) AS cnt FROM orders GROUP BY store_id) SELECT s.store_name, cte.cnt FROM cte JOIN dark_stores s ON cte.store_id = s.store_id LIMIT 10"
    res3 = inspect_and_guard_sql(q3, enterprise_schema, max_limit=500)
    assert res3.allowed is True, res3.violations
    assert "LIMIT 10" in (res3.rewritten_sql or "").upper()


@pytest.mark.asyncio
async def test_readonly_sandbox_executes_select_and_blocks_writes(
    enterprise_schema: DatabaseSchema,
) -> None:
    ok_res = await execute_readonly_sql(
        enterprise_schema,
        "SELECT city_name, city_code FROM cities ORDER BY city_id LIMIT 6",
    )
    assert ok_res.success is True
    assert ok_res.row_count == 6
    assert len(ok_res.explain_plan) >= 1

    # Even if sandbox were handed a write statement directly, PRAGMA query_only + mode=ro rejects it
    bad_res = await execute_readonly_sql(
        enterprise_schema,
        "DELETE FROM cities WHERE city_id = 1",
    )
    assert bad_res.success is False
    assert bad_res.error is not None


def test_chart_profiler_recommendations() -> None:
    kpi = recommend_chart(["net_gmv"], [{"net_gmv": 123456.78}], "Total net GMV")
    assert kpi.chart_type == "kpi"

    bar = recommend_chart(
        ["city_name", "net_gmv"],
        [{"city_name": "Bengaluru", "net_gmv": 500.0}, {"city_name": "Mumbai", "net_gmv": 400.0}],
    )
    assert bar.chart_type == "bar"

    line = recommend_chart(
        ["order_date", "orders_cnt"],
        [{"order_date": "2026-10-01", "orders_cnt": 100}, {"order_date": "2026-10-02", "orders_cnt": 120}],
    )
    assert line.chart_type == "line"
