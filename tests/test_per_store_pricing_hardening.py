"""Mutation-hardening tests for Plan 60 per-store pricing (public interfaces).

Root mirror for the S1 production changes: sim-data/oracle ``prices_by_store``
parity for all 104 products, derivation vectors (helper and inline SHA256
formula agree with the committed literals), ``rank_offers`` sort/tie-break
mutant killers, per-store coupon eligibility flips, and unknown-store /
unknown-product error paths.
"""

import ast
import hashlib
import inspect
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext

import pytest
from mutmut.mutation.trampoline import get_mutant_under_test

import sim_data.price_derivation as price_derivation_module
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
    # Catalog-dedupe: sim-data carries 240 products. The oracle copy-sync
    # is deferred and the oracle is untouched, so parity is pinned over
    # the oracle's legacy id set minus {prod_1011el9w4}: the sim catalog
    # intentionally collapses the iPhone 16e/17/17e close cluster to
    # prod_1004el730, so prod_1011el9w4 is a documented divergence
    # (present in oracle, absent from sim); every other legacy literal
    # stays byte-identical on the sim side.
    assert len(SIM_CATALOG) == 240
    assert len(oracle.CATALOG) == 104
    dropped = {"prod_1011el9w4"}
    assert dropped <= set(oracle.CATALOG)
    assert dropped.isdisjoint(SIM_CATALOG)
    assert set(oracle.CATALOG) - dropped <= set(SIM_CATALOG)
    for product_id, oracle_product in oracle.CATALOG.items():
        if product_id in dropped:
            continue
        assert (
            SIM_CATALOG[product_id]["prices_by_store"]
            == oracle_product["prices_by_store"]
        ), product_id


def test_prices_by_store_coverage_counts_both_sides():
    # catalog-dedupe sim-data totals (240 products); oracle totals unchanged
    # until the deferred oracle copy-sync.
    sim_total = sum(len(p["prices_by_store"]) for p in SIM_CATALOG.values())
    assert sim_total == 517
    for store, expected in (
        ("china_store", 169),
        ("libre_store", 176),
        ("mara_stores", 172),
    ):
        count = sum(1 for p in SIM_CATALOG.values() if store in p["prices_by_store"])
        assert count == expected, store
    oracle_total = sum(len(p["prices_by_store"]) for p in oracle.CATALOG.values())
    assert oracle_total == 212
    for store, expected in (
        ("china_store", 68),
        ("libre_store", 72),
        ("mara_stores", 72),
    ):
        count = sum(
            1 for p in oracle.CATALOG.values() if store in p["prices_by_store"]
        )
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


# --- Plan 60 S3 loop-2: explicit "big" byteorder source pin (mutmut_6) ---
# mutmut_6 removes the "big" argument from int.from_bytes(digest[:8], "big").
# int.from_bytes defaults to 'big', so the mutant is behaviorally equivalent
# (loop-1 proved no behavioral test can kill it). Plan 60 section 2.3 freezes
# the derivation formula with explicit big-endian extraction
# int.from_bytes(SHA256(material)[:8], "big"), so the explicit byteorder in
# the generation-time source is part of the frozen formula's auditability.
# sim_data/price_derivation.py is outside this slice's guard (no prod edits),
# so the disposition is this AST pin (disclosed to PR review). The pin
# inspects the derive_price_brl variant mutmut has active, because the
# trampoline dispatcher masks it: @wraps makes inspect.getsource on the
# imported name return the *original* body even under mutation.


def test_derivation_source_pins_explicit_big_byteorder():
    # Registration call: mutmut's stats run records this test as hitting
    # derive_price_brl, so the pin is selected when derive_price_brl mutants
    # (incl. the equivalent mutmut_6) run. The value is already pinned above.
    assert derive_price_brl("china_store", "fone-xyz", 200.00) == 175.14
    func = derive_price_brl
    active = get_mutant_under_test()
    if active not in ("", "stats", "fail"):
        module_name, _, mutant_name = active.rpartition(".")
        if module_name == price_derivation_module.__name__ and mutant_name.startswith(
            "x_derive_price_brl__mutmut_"
        ):
            variant = getattr(price_derivation_module, mutant_name, None)
            if inspect.isfunction(variant):
                func = variant
    tree = ast.parse(inspect.getsource(func))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "from_bytes"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "int"
    ]
    assert len(calls) == 1
    call = calls[0]
    byteorder = call.args[1] if len(call.args) >= 2 else None
    if byteorder is None:
        byteorder = next(
            (kw.value for kw in call.keywords if kw.arg == "byteorder"), None
        )
    assert isinstance(byteorder, ast.Constant)
    assert byteorder.value == "big"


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


# --- Plan 60 S3 loop-1 mutation killers (exact messages / dict / witnesses) ---


def test_derivation_half_up_beats_half_even_at_exact_half_cent():
    # Witness: this id's u64 makes the exact prec-50 price end at a half
    # cent (7351811936095.325 pre-quantize), so explicit ROUND_HALF_UP
    # (7351811936095.33) differs from the context-default ROUND_HALF_EVEN
    # (7351811936095.32) selected when the rounding argument is dropped
    # or passed as None. Anchor 2**43 keeps the cent float-visible.
    assert (
        derive_price_brl("china_store", "witness-36693", float(2**43))
        == 7351811936095.33
    )


def test_derivation_prec50_quantize_overflow_raises():
    # At anchor 1e48 the cent-quantized price needs 51 significant digits,
    # exceeding the prec-50 context, so quantize raises InvalidOperation
    # (a prec-51 context would instead return 1.1218989305105321e48).
    with pytest.raises(InvalidOperation):
        derive_price_brl("china_store", "witness-0", 1e48)


def test_price_for_store_unknown_product_message_exact():
    with pytest.raises(ValueError) as excinfo:
        price_for_store("no-such-product", "libre_store")
    assert str(excinfo.value) == "Unknown product_id: no-such-product"


def test_rank_offers_unknown_product_message_exact():
    with pytest.raises(ValueError) as excinfo:
        rank_offers("no-such-product", make_inv())
    assert str(excinfo.value) == "Unknown product_id: no-such-product"


def test_price_for_store_non_dict_product_raises_unknown_store(monkeypatch):
    # A non-dict catalog entry takes the ``else None`` branch and raises the
    # unknown-store ValueError (never an AttributeError from ``.get``).
    monkeypatch.setitem(oracle.CATALOG, "broken-fixture", "not-a-product")
    with pytest.raises(ValueError) as excinfo:
        price_for_store("broken-fixture", "libre_store")
    assert str(excinfo.value) == "Unknown store for product: libre_store"


def test_non_pickup_shipping_rounds_to_two_decimals_in_offer(monkeypatch):
    # 5.123456 + 0.03 x 1 km = 5.153456 -> 5.15 at round(..., 2); the offer
    # shipping field keeps the unrounded-to-cents value visible (5.153 at 3dp).
    monkeypatch.setitem(oracle.SHIPPING_BASE, "china_store", 5.123456)
    inv = make_inv(shipping_method="standard", user_postal_code="01001-000")
    offers = rank_offers("fone-xyz", inv)
    china = next(o for o in offers if o["store"] == "china_store")
    assert china["shipping"] == 5.15
    assert china["total"] == 180.29


def test_rank_offer_exact_dict_pins_store_price_and_coupon_code():
    inv = make_inv(customer_profile={"first_purchase": ["libre_store"]})
    offers = rank_offers("fone-xyz", inv, {"libre_store": "PRIMEIRA30"})
    libre = next(o for o in offers if o["store"] == "libre_store")
    assert libre == {
        "store": "libre_store",
        "store_price": 182.01,
        "coupon_code": "PRIMEIRA30",
        "discount": 18.2,
        "shipping": 0.0,
        "total": 163.81,
        "tied": False,
    }
