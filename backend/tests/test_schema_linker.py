from __future__ import annotations

import pytest

from app.core_schema.introspector import introspect_sqlite
from app.core_schema.schema_linker import HashNGramEmbedder, SchemaLinker
from data.seed_enterprise_db import seed_database


@pytest.fixture(scope="module")
def enterprise_linker(tmp_path_factory: pytest.TempPathFactory) -> SchemaLinker:
    db_path = tmp_path_factory.mktemp("db") / "enterprise_quickcommerce.sqlite"
    seed_database(db_path, seed=42)
    schema = introspect_sqlite("enterprise_quickcommerce", db_path)
    embedder = HashNGramEmbedder()
    linker = SchemaLinker(schema=schema, embedder=embedder)
    yield linker
    linker.value_grounder.close()


def test_fk_steiner_recovers_bridge_table(enterprise_linker: SchemaLinker) -> None:
    # Directly test FK Steiner closure when anchor tables omit junction table `order_items`
    closure = enterprise_linker.fk_graph.expand_closure(["orders", "products"])
    assert "order_items" in closure
    join_sqls = [e.as_join_sql() for e in enterprise_linker.fk_graph.get_join_edges(closure)]
    assert "order_items.order_id = orders.order_id" in join_sqls
    assert "order_items.product_id = products.product_id" in join_sqls


def test_schema_linker_recall_across_20_queries(enterprise_linker: SchemaLinker) -> None:
    cases: list[tuple[str, set[str]]] = [
        ("Total net GMV of delivered orders in Bangalore", {"orders", "dark_stores"}),
        ("Top 5 products by quantity sold in order_items", {"products", "order_items"}),
        ("Average rider rating by vehicle_type", {"riders"}),
        ("Total rider payouts by payout_status", {"rider_payouts"}),
        ("Revenue by product category for Gold customers", {"orders", "order_items", "products", "categories", "customers"}),
        ("Low stock inventory_snapshots below reorder_level in Mumbai dark_stores", {"inventory_snapshots", "dark_stores"}),
        ("SLA breach rate for delivered orders in Koramangala", {"orders", "dark_stores"}),
        ("Count of active riders per home dark_store", {"riders", "dark_stores"}),
        ("Total discount and refund_amount by payment_method", {"orders"}),
        ("Average selling_price and margin_pct across categories", {"products", "categories"}),
        ("How many churned customers in Hyderabad?", {"customers", "cities"}),
        ("Weekly incentive_pay and penalty_deduction for riders", {"riders", "rider_payouts"}),
        ("Orders placed by Gold membership_tier customers", {"orders", "customers"}),
        ("Dark stores capacity_orders_hr by city tier", {"dark_stores", "cities"}),
        ("Perishable products sold in order_items", {"products", "order_items"}),
        ("RTO orders count in New Delhi dark_stores", {"orders", "dark_stores"}),
        ("Which brands generated highest order_items revenue?", {"products", "order_items"}),
        ("Stock quantity of Fresh Produce products across stores", {"inventory_snapshots", "products", "categories"}),
        ("Delivered orders handled by EV scooter riders", {"orders", "riders"}),
        ("Total surge_fee collected in Pune", {"orders", "dark_stores"}),
    ]

    total_expected = 0
    total_recalled = 0
    for question, expected_tables in cases:
        linked = enterprise_linker.link(question, top_k=4)
        selected = set(linked.selected_tables)
        total_expected += len(expected_tables)
        total_recalled += len(expected_tables & selected)

    recall = total_recalled / total_expected
    assert recall >= 0.95, f"Expected >= 95% table recall, got {recall:.3f} ({total_recalled}/{total_expected})"
