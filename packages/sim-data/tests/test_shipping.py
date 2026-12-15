"""Unit tests for sim-data shipping literals (Plan 17 Phase 4.2, section 6).

Drift-guard exact pins for the distance/shipping tables, store-profile and
flat shipping-table shape, and the ACC-042/ACC-062 data legs. The 20.00
below-threshold amount is an oracle-side frozen literal and is deliberately
not re-pinned here (decision D8).
"""

import pytest

from sim_data.catalog import CATALOG
from sim_data.postal_code_distance import (
    INVALID_POSTAL_CODE_DETAIL,
    MARA_STORES_FREE_SHIPPING_THRESHOLD,
    POSTAL_CODE_DISTANCE_KM,
    SHIPPING_BASE,
    SHIPPING_COST_PER_KM,
    postal_distance_km,
)
from sim_data.store_profiles import SHIPPING_TABLE, STORE_PROFILES

CANONICAL_STORES = {"china_store", "libre_store", "mara_stores"}


def test_shipping_base_exact_pin():
    assert SHIPPING_BASE == {
        "china_store": 9.90,
        "libre_store": 14.90,
        "mara_stores": 0.00,
    }


def test_shipping_cost_per_km_exact_pin():
    assert SHIPPING_COST_PER_KM == {
        "china_store": 0.09,
        "libre_store": 0.13,
        "mara_stores": 0.02,
    }


def test_postal_code_distances_exact_pin():
    assert POSTAL_CODE_DISTANCE_KM == {
        "01310-000": 5.0,
        "01001-000": 1.0,
        "20000-000": 430.0,
        "30130-000": 45.0,
        "90000-000": 120.0,
    }


def test_mara_free_shipping_threshold_exact_pin():
    assert MARA_STORES_FREE_SHIPPING_THRESHOLD == 199.00
    assert type(MARA_STORES_FREE_SHIPPING_THRESHOLD) is float


def test_store_profiles_exactly_three_store_keys():
    assert set(STORE_PROFILES) == CANONICAL_STORES
    assert len(STORE_PROFILES) == 3


def test_shipping_table_exactly_three_store_keys_and_exact_values():
    assert set(SHIPPING_TABLE) == CANONICAL_STORES
    assert len(SHIPPING_TABLE) == 3
    assert SHIPPING_TABLE == {
        "china_store": {"standard": 9.90, "express": 21.78},
        "libre_store": {"standard": 14.90, "express": 32.78},
        "mara_stores": {"standard": 0.00, "express": 0.00},
    }


def test_acc042_data_leg_fone_xyz_mara_at_or_above_threshold():
    # Plan 60 re-pick: fone-abc at mara is now 125.04 (< 199), so the
    # threshold leg uses fone-xyz at mara (216.53 >= 199).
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


def test_postal_distance_known_table_values():
    assert postal_distance_km("01310-000") == 5.0
    assert postal_distance_km("01001-000") == 1.0
    assert postal_distance_km("20000-000") == 430.0
    assert postal_distance_km("30130-000") == 45.0
    assert postal_distance_km("90000-000") == 120.0


def test_postal_distance_fallback_deterministic_and_spread():
    # 5.0 + (18109 % 430) = 5.0 + 49.0 = 54.0; hyphen optional.
    assert postal_distance_km("18109-899") == 54.0
    assert postal_distance_km("18109899") == 54.0
    assert postal_distance_km(" 18109-899 ") == postal_distance_km("18109-899")
    assert postal_distance_km("90000-001") != postal_distance_km("18109-899")


@pytest.mark.parametrize(
    "bad", ["", "abc", "1810-899", "181098999", "18109-89a", None]
)
def test_postal_distance_invalid_exact_detail(bad):
    with pytest.raises(ValueError) as excinfo:
        postal_distance_km(bad)
    assert str(excinfo.value) == INVALID_POSTAL_CODE_DETAIL
    assert str(excinfo.value) == "CEP inválido: informe 8 dígitos (ex.: 01310-000)"
