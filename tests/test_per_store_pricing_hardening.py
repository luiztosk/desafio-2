"""Mutation-hardening tests for Plan 60 per-store pricing (public interfaces).

Root mirror for the S1 production changes: sim-data/oracle ``prices_by_store``
parity for all 104 products, derivation vectors (helper and inline SHA256
formula agree with the committed literals), ``rank_offers`` sort/tie-break
mutant killers, per-store coupon eligibility flips, and unknown-store /
unknown-product error paths.
"""

import hashlib
from decimal import ROUND_HALF_UP, Decimal, localcontext

import pytest

from shared_python import oracle
from shared_python.oracle import (
    compute_final_price,
    price_for_store,
    rank_offers,
)
from shared_python.schemas import InvocationState, OrderCommit
from sim_data.catalog import CATALOG as SIM_CATALOG
from sim_data.price_derivation import derive_price_brl


def make_inv(shipping_method="pickup", user_postal_code=None, customer_profile=None):
    return InvocationState(
        user_id="user-1",
        task_id="task-1",
        shipping_method=shipping_method,
        user_postal_code=user_postal_code,
        customer_profile=customer_profile or {},
    )


def make_commit(store="libre_store", product_id="fone-xyz", coupon_code=None):
    return OrderCommit(store=store, product_id=product_id, coupon_code=coupon_code)


def inline_price(store, product_id, anchor):
    material = f"{store}:{product_id}".encode()
    u64 = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
    with localcontext() as ctx:
        ctx.prec = 50
        multiplier = Decimal("0.8") + Decimal("0.4") * (Decimal(u64) / Decimal(2**64))
        return float(
            (Decimal(str(anchor)) * multiplier).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        )


def install_fixture(monkeypatch, product_id, prices_by_store):
    monkeypatch.setitem(
        oracle.CATALOG,
        product_id,
        {
            "name": "Hardening Fixture",
            "prices_by_store": prices_by_store,
            "weight_kg": 0.1,
            "category": "electronics",
        },
    )


# --- Parity: sim-data map == oracle map for every product ---


def test_prices_by_store_parity_all_104_products():
    assert len(SIM_CATALOG) == 104
    assert len(oracle.CATALOG) == 104
    assert set(SIM_CATALOG) == set(oracle.CATALOG)
    for product_id, sim_product in SIM_CATALOG.items():
        assert (
            sim_product["prices_by_store"]
            == oracle.CATALOG[product_id]["prices_by_store"]
        ), product_id


def test_prices_by_store_coverage_counts_both_sides():
    for catalog in (SIM_CATALOG, oracle.CATALOG):
        total = sum(len(p["prices_by_store"]) for p in catalog.values())
        assert total == 212
        for store, expected in (
            ("china_store", 68),
            ("libre_store", 72),
            ("mara_stores", 72),
        ):
            count = sum(1 for p in catalog.values() if store in p["prices_by_store"])
            assert count == expected, store


# --- Derivation vectors: helper and inline formula agree with literals ---


@pytest.mark.parametrize(
    ("store", "product_id", "anchor", "expected"),
    [
        ("china_store", "fone-xyz", 200.00, 175.14),
        ("libre_store", "fone-xyz", 200.00, 182.01),
        ("mara_stores", "fone-xyz", 200.00, 216.53),
        ("mara_stores", "fone-abc", 150.00, 125.04),
        ("libre_store", "prod_2003hw286", 1000.00, 806.89),
        ("mara_stores", "prod_2005hw904", 50.00, 42.79),
    ],
)
def test_derivation_vectors_helper_and_inline_agree_with_literals(
    store, product_id, anchor, expected
):
    assert derive_price_brl(store, product_id, anchor) == expected
    assert inline_price(store, product_id, anchor) == expected
    assert SIM_CATALOG[product_id]["prices_by_store"][store] == expected
    assert oracle.CATALOG[product_id]["prices_by_store"][store] == expected


# --- rank_offers sort mutation killers ---


def test_rank_total_is_primary_sort_key(monkeypatch):
    # Cheaper libre must beat canonical-first china on total (pickup).
    install_fixture(
        monkeypatch,
        "rank-total-fixture",
        {"china_store": 100.00, "libre_store": 50.00},
    )
    offers = rank_offers("rank-total-fixture", make_inv())
    assert [o["store"] for o in offers] == ["libre_store", "china_store"]
    assert offers[0]["total"] == 50.00


def test_rank_shipping_is_secondary_sort_key(monkeypatch):
    # Equal totals 108.00: china shipping 5.15 < libre 8.25 wins; not tied.
    install_fixture(
        monkeypatch,
        "rank-shipping-fixture",
        {"china_store": 102.85, "libre_store": 99.75},
    )
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    offers = rank_offers("rank-shipping-fixture", inv)
    assert [o["total"] for o in offers] == [108.00, 108.00]
    assert [o["store"] for o in offers] == ["china_store", "libre_store"]
    assert all(o["tied"] is False for o in offers)


def test_rank_discount_is_tertiary_sort_key(monkeypatch):
    # Equal total (100.00) and shipping (pickup 0): higher discount first.
    install_fixture(
        monkeypatch,
        "rank-discount-fixture",
        {"china_store": 100.00, "libre_store": 111.11},
    )
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    offers = rank_offers(
        "rank-discount-fixture", inv, {"libre_store": "PRIMEIRA30"}
    )
    assert [o["total"] for o in offers] == [100.00, 100.00]
    assert [o["store"] for o in offers] == ["libre_store", "china_store"]
    assert offers[0]["discount"] == 11.11
    assert all(o["tied"] is False for o in offers)


def test_rank_canonical_order_is_display_key_only_and_tie_group_of_three(monkeypatch):
    install_fixture(
        monkeypatch,
        "rank-tie3-fixture",
        {
            "china_store": 100.00,
            "libre_store": 100.00,
            "mara_stores": 100.00,
        },
    )
    offers = rank_offers("rank-tie3-fixture", make_inv())
    assert len(offers) == 3
    assert [o["store"] for o in offers] == [
        "china_store",
        "libre_store",
        "mara_stores",
    ]
    assert all(o["tied"] is True for o in offers)


def test_rank_tie_group_of_two_both_flagged(monkeypatch):
    install_fixture(
        monkeypatch,
        "rank-tie2-fixture",
        {"libre_store": 80.00, "mara_stores": 80.00},
    )
    offers = rank_offers("rank-tie2-fixture", make_inv())
    assert len(offers) == 2
    assert [o["store"] for o in offers] == ["libre_store", "mara_stores"]
    assert all(o["tied"] is True for o in offers)


def test_rank_real_singletons_are_not_tied():
    offers = rank_offers("fone-xyz", make_inv())
    assert len(offers) == 3
    assert all(o["tied"] is False for o in offers)
    assert offers[0]["store"] == "china_store"
    assert offers[0]["total"] == 175.14


def test_rank_price_beats_free_shipping_real_data():
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    offers = rank_offers("fone-xyz", inv)
    assert offers[0]["store"] == "china_store"
    assert offers[0]["total"] == 180.29
    mara = next(o for o in offers if o["store"] == "mara_stores")
    assert mara["shipping"] == 0.0
    assert mara["total"] == 216.53


def test_rank_coupon_flip_real_data():
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    offers = rank_offers("fone-xyz", inv, {"libre_store": "PRIMEIRA30"})
    assert offers[0]["store"] == "libre_store"
    assert offers[0]["total"] == 163.81


# --- Per-store coupon eligibility flip (monkeypatched per-store prices) ---


def test_eligibility_flip_below_min_ignored_at_store(monkeypatch):
    install_fixture(
        monkeypatch,
        "eligibility-fixture",
        {"china_store": 500.00, "libre_store": 99.99},
    )
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    offers = rank_offers(
        "eligibility-fixture", inv, {"libre_store": "PRIMEIRA30"}
    )
    libre = next(o for o in offers if o["store"] == "libre_store")
    assert libre["discount"] == 0.0
    assert libre["total"] == 99.99


def test_eligibility_flip_at_min_applies_at_store(monkeypatch):
    install_fixture(
        monkeypatch,
        "eligibility-fixture",
        {"china_store": 500.00, "libre_store": 100.00},
    )
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    offers = rank_offers(
        "eligibility-fixture", inv, {"libre_store": "PRIMEIRA30"}
    )
    libre = next(o for o in offers if o["store"] == "libre_store")
    assert libre["discount"] == 10.00
    assert libre["total"] == 90.00


def test_eligibility_flip_via_compute_final_price_monkeypatch(monkeypatch):
    monkeypatch.setitem(
        oracle.CATALOG["fone-xyz"]["prices_by_store"], "mara_stores", 199.99
    )
    commit = make_commit(store="mara_stores", coupon_code="DESCONTO20")
    assert compute_final_price(commit, make_inv()) == 199.99
    monkeypatch.setitem(
        oracle.CATALOG["fone-xyz"]["prices_by_store"], "mara_stores", 200.00
    )
    assert compute_final_price(commit, make_inv()) == 170.00


# --- Unknown store / product error paths ---


def test_compute_final_price_unknown_store_pickup_raises():
    commit = make_commit(store="china_store", product_id="prod_1004el730")
    with pytest.raises(ValueError):
        compute_final_price(commit, make_inv())


def test_price_for_store_unknown_product_raises():
    with pytest.raises(ValueError):
        price_for_store("no-such-product", "libre_store")


def test_price_for_store_unknown_store_raises():
    with pytest.raises(ValueError):
        price_for_store("prod_1004el730", "china_store")
    assert price_for_store("prod_1004el730", "libre_store") == 2839.63


def test_rank_offers_unknown_product_raises():
    with pytest.raises(ValueError):
        rank_offers("no-such-product", make_inv())


# --- Survivor killers: sort-key presence proven against opposing keys ---
# Equal-total fixtures where the shipping order disagrees with the canonical
# order (mara free shipping beats china), where insertion order disagrees
# with the canonical order, and where an unknown store's canonical fallback
# disagrees with alphabetical order. Each test fails if its sort key is
# dropped or replaced.


def test_rank_shipping_is_secondary_even_against_canonical_order(monkeypatch):
    # Equal totals 150.00: mara shipping 0.00 (price >= 150) < china 5.15,
    # but canonical order ranks china_store before mara_stores. Only the
    # shipping sort key puts mara first; dropping it falls through to the
    # canonical key and wrongly picks china.
    install_fixture(
        monkeypatch,
        "rank-shipping-vs-canonical-fixture",
        {"china_store": 144.85, "mara_stores": 150.00},
    )
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    offers = rank_offers("rank-shipping-vs-canonical-fixture", inv)
    assert [o["total"] for o in offers] == [150.00, 150.00]
    assert [o["store"] for o in offers] == ["mara_stores", "china_store"]
    assert [o["shipping"] for o in offers] == [0.0, 5.15]
    assert all(o["tied"] is False for o in offers)


def test_rank_canonical_order_overrides_insertion_order_on_full_tie(monkeypatch):
    # Prices inserted mara/libre/china (reverse canonical). On a full tie
    # (total, shipping, discount all equal) the canonical key alone decides;
    # dropping it leaves the reverse insertion order untouched.
    install_fixture(
        monkeypatch,
        "rank-reverse-insertion-fixture",
        {
            "mara_stores": 100.00,
            "libre_store": 100.00,
            "china_store": 100.00,
        },
    )
    offers = rank_offers("rank-reverse-insertion-fixture", make_inv())
    assert [o["store"] for o in offers] == [
        "china_store",
        "libre_store",
        "mara_stores",
    ]
    assert all(o["tied"] is True for o in offers)


def test_rank_unknown_store_sorts_last_by_canonical_fallback(monkeypatch):
    # An unknown store key sorts after every canonical store (fallback is
    # the canonical order length), even though "aaa_store" is alphabetically
    # first and inserted first. Sorting by store name, or falling back to
    # index 0, would wrongly place aaa_store first.
    install_fixture(
        monkeypatch,
        "rank-unknown-store-fixture",
        {
            "aaa_store": 100.00,
            "china_store": 100.00,
            "libre_store": 100.00,
            "mara_stores": 100.00,
        },
    )
    offers = rank_offers("rank-unknown-store-fixture", make_inv())
    assert len(offers) == 4
    assert [o["store"] for o in offers] == [
        "china_store",
        "libre_store",
        "mara_stores",
        "aaa_store",
    ]
    assert all(o["tied"] is True for o in offers)


def test_non_pickup_unknown_shipping_store_raises(monkeypatch):
    # A store present in prices_by_store but absent from the shipping tables
    # raises on non-pickup shipping (the _non_pickup_shipping guard), while
    # pickup never consults the shipping tables and simply returns the price.
    install_fixture(
        monkeypatch,
        "zeta-store-fixture",
        {"zeta_store": 100.00},
    )
    commit = make_commit(store="zeta_store", product_id="zeta-store-fixture")
    inv = make_inv(shipping_method="standard", user_postal_code="01310-000")
    with pytest.raises(ValueError, match="Unknown store: zeta_store"):
        compute_final_price(commit, inv)
    assert compute_final_price(commit, make_inv()) == 100.00
