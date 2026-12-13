"""Unit tests for sim-data shipping literals (Plan 17 Phase 4.2, section 6).

Drift-guard exact pins for the distance/shipping tables, store-profile and
flat shipping-table shape, and the ACC-042/ACC-062 data legs. The 20.00
below-threshold amount is an oracle-side frozen literal and is deliberately
not re-pinned here (decision D8).
"""

from sim_data.catalog import CATALOG
from sim_data.postal_code_distance import (
    MARA_STORES_FREE_SHIPPING_THRESHOLD,
    POSTAL_CODE_DISTANCE_KM,
    SHIPPING_BASE,
    SHIPPING_COST_PER_KM,
)
from sim_data.store_profiles import SHIPPING_TABLE, STORE_PROFILES

CANONICAL_STORES = {"china_store", "libre_store", "mara_stores"}


def test_shipping_base_exact_pin():
    assert SHIPPING_BASE == {
        "china_store": 5.00,
        "libre_store": 8.00,
        "mara_stores": 0.00,
    }


def test_shipping_cost_per_km_exact_pin():
    assert SHIPPING_COST_PER_KM == {
        "china_store": 0.03,
        "libre_store": 0.05,
        "mara_stores": 0.00,
    }


def test_postal_code_distances_exact_pin():
    assert POSTAL_CODE_DISTANCE_KM == {
        "01310-000": 5.0,
        "01001-000": 1.0,
        "20000-000": 430.0,
    }


def test_mara_free_shipping_threshold_exact_pin():
    assert MARA_STORES_FREE_SHIPPING_THRESHOLD == 150.00
    assert type(MARA_STORES_FREE_SHIPPING_THRESHOLD) is float


def test_store_profiles_exactly_three_store_keys():
    assert set(STORE_PROFILES) == CANONICAL_STORES
    assert len(STORE_PROFILES) == 3


def test_shipping_table_exactly_three_store_keys_and_exact_values():
    assert set(SHIPPING_TABLE) == CANONICAL_STORES
    assert len(SHIPPING_TABLE) == 3
    assert SHIPPING_TABLE == {
        "china_store": {"standard": 5.00, "express": 12.00},
        "libre_store": {"standard": 8.00, "express": 15.00},
        "mara_stores": {"standard": 0.00, "express": 6.00},
    }


def test_acc042_data_leg_fone_xyz_mara_at_or_above_threshold():
    # Plan 60 re-pick: fone-abc at mara is now 125.04 (< 150), so the
    # threshold leg uses fone-xyz at mara (216.53 >= 150).
    product = CATALOG["fone-xyz"]
    assert product["prices_by_store"]["mara_stores"] == 216.53
    assert (
        product["prices_by_store"]["mara_stores"]
        >= MARA_STORES_FREE_SHIPPING_THRESHOLD
    )
    assert "mara_stores" in product["prices_by_store"]


def test_acc062_data_leg_prod_2005hw904_mara_below_threshold():
    product = CATALOG["prod_2005hw904"]
    assert product["prices_by_store"]["mara_stores"] == 42.79
    assert (
        product["prices_by_store"]["mara_stores"]
        < MARA_STORES_FREE_SHIPPING_THRESHOLD
    )
    assert "mara_stores" in product["prices_by_store"]
