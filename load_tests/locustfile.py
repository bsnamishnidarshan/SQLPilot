"""Locust load test isolating cached queries, uncached queries, and AST inspection."""

from __future__ import annotations

import itertools

from locust import HttpUser, between, task

_COUNTER = itertools.count(1)

_CACHED_QUESTIONS = [
    "Show total net GMV by city for delivered orders",
    "Top 5 products by total quantity sold",
    "How many dark stores are active in Bengaluru?",
]


class SQLPilotLoadUser(HttpUser):
    wait_time = between(0.1, 0.4)

    @task(5)
    def query_cached(self) -> None:
        idx = next(_COUNTER) % len(_CACHED_QUESTIONS)
        self.client.post(
            "/api/v1/query",
            name="POST /api/v1/query [cached]",
            json={
                "db_id": "enterprise_quickcommerce",
                "question": _CACHED_QUESTIONS[idx],
                "use_cache": True,
                "num_candidates": 3,
            },
        )

    @task(2)
    def query_uncached(self) -> None:
        n = next(_COUNTER)
        self.client.post(
            "/api/v1/query",
            name="POST /api/v1/query [uncached]",
            json={
                "db_id": "enterprise_quickcommerce",
                "question": f"Total delivered order count and net GMV across cities (sample #{n})",
                "use_cache": False,
                "num_candidates": 3,
            },
        )

    @task(3)
    def security_ast_inspect(self) -> None:
        self.client.post(
            "/api/v1/security/inspect",
            name="POST /api/v1/security/inspect",
            json={
                "db_id": "enterprise_quickcommerce",
                "sql": "SELECT city_name, city_code FROM cities ORDER BY city_id",
            },
        )
