from __future__ import annotations

import pytest

from app.core_schema.introspector import introspect_sqlite
from app.core_schema.value_grounder import ValueGrounder
from data.seed_enterprise_db import seed_database


@pytest.fixture(scope="module")
def enterprise_grounder(tmp_path_factory: pytest.TempPathFactory) -> ValueGrounder:
    db_path = tmp_path_factory.mktemp("db") / "enterprise_quickcommerce.sqlite"
    seed_database(db_path, seed=42)
    schema = introspect_sqlite("enterprise_quickcommerce", db_path)
    grounder = ValueGrounder(schema)
    yield grounder
    grounder.close()


def test_city_alias_resolves_dirty_variants(enterprise_grounder: ValueGrounder) -> None:
    matches = enterprise_grounder.match_question("What was the net revenue in Bangalore last month?")
    city_matches = [m for m in matches if m.table == "dark_stores" and m.column == "city"]
    assert city_matches, f"Expected dark_stores.city match, got {matches}"
    matched_vals = set(city_matches[0].matched_values)
    assert {"Bengaluru", "BLR", "bengaluru", "Bangalore"}.issubset(matched_vals)


def test_locality_fts5_prefix_resolution(enterprise_grounder: ValueGrounder) -> None:
    matches = enterprise_grounder.match_question("Show delivered orders from Koramangala")
    loc_matches = [m for m in matches if m.table == "dark_stores" and m.column == "locality"]
    assert loc_matches
    assert "Koramangala 4th Blk" in loc_matches[0].matched_values


def test_membership_tier_mixed_casing(enterprise_grounder: ValueGrounder) -> None:
    matches = enterprise_grounder.match_question("How many Gold tier customers placed orders?")
    tier_matches = [m for m in matches if m.table == "customers" and m.column == "membership_tier"]
    assert tier_matches
    assert {"Gold", "gold", "GOLD"}.issubset(set(tier_matches[0].matched_values))


def test_vehicle_type_dirty_normalization(enterprise_grounder: ValueGrounder) -> None:
    matches = enterprise_grounder.match_question("Average rating for EV scooter riders")
    veh_matches = [m for m in matches if m.table == "riders" and m.column == "vehicle_type"]
    assert veh_matches
    assert {"EV-Scooter", "ev_scooter"}.issubset(set(veh_matches[0].matched_values))


def test_category_name_grounding(enterprise_grounder: ValueGrounder) -> None:
    matches = enterprise_grounder.match_question("Top selling items in Fresh Produce")
    cat_matches = [m for m in matches if m.table == "categories" and m.column == "category_name"]
    assert cat_matches
    assert "Fresh Produce" in cat_matches[0].matched_values
