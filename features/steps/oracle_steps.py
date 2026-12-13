"""Step definitions for features/006-oracle_commit_and_evaluation.feature.

Plan 16 pilot slice, sub-slice 4.1b (owned by gauntlet_hardender).
Bound scenarios: ACC-035, ACC-036, ACC-037, ACC-038, ACC-039, ACC-040,
ACC-041, ACC-042, ACC-043, ACC-044, ACC-045, ACC-047, ACC-062. Every assertion goes through
the public oracle/schemas interfaces (``compute_final_price``,
``OrderCommit``, ``RunResult``); background steps only pin the frozen
catalog/shipping premises stated in the feature file itself.

Note: pytest-bdd's default step parser is exact-string matching, so every
parameterized step name must be wrapped in ``parsers.parse(...)`` for its
``{placeholder}`` arguments to match feature step text.
"""

from dataclasses import dataclass, field

import pytest
from pydantic import ValidationError
from pytest_bdd import given, then, when
from pytest_bdd.parsers import parse

from shared_python import oracle
from shared_python.oracle import compute_final_price, coupon_applies, rank_offers
from shared_python.schemas import InvocationState, OrderCommit, RunResult


@dataclass
class OracleContext:
    commit: OrderCommit | None = None
    shipping_method: str | None = None
    user_postal_code: str | None = None
    customer_profile: dict = field(default_factory=dict)
    final_price: float | None = None
    oracle_error: Exception | None = None
    ranked_offers: list | None = None
    tie_fixture_id: str | None = None
    built_commit: OrderCommit | None = None
    commit_artifacts: list = field(default_factory=list)
    validation_outcomes: dict = field(default_factory=dict)
    run_result_payload: dict | None = None


@pytest.fixture
def oracle_ctx():
    return OracleContext()


# --- Background premises (frozen in the feature file) ---


@given(
    parse(
        "the catalog prices are fone-xyz china_store {xyz_china} BRL, "
        "libre_store {xyz_libre} BRL, mara_stores {xyz_mara} BRL and "
        "fone-abc china_store {abc_china} BRL, libre_store {abc_libre} BRL, "
        "mara_stores {abc_mara} BRL"
    ),
    converters={
        "xyz_china": float,
        "xyz_libre": float,
        "xyz_mara": float,
        "abc_china": float,
        "abc_libre": float,
        "abc_mara": float,
    },
)
def catalog_prices(oracle_ctx, xyz_china, xyz_libre, xyz_mara, abc_china, abc_libre, abc_mara):
    assert oracle.CATALOG["fone-xyz"]["prices_by_store"] == {
        "china_store": xyz_china,
        "libre_store": xyz_libre,
        "mara_stores": xyz_mara,
    }
    assert oracle.CATALOG["fone-abc"]["prices_by_store"] == {
        "china_store": abc_china,
        "libre_store": abc_libre,
        "mara_stores": abc_mara,
    }


@given(
    "shipping is base plus per-km times postal code distance: china_store base 5.00 per km 0.03, "
    "libre_store base 8.00 per km 0.05, mara_stores base 0.00 per km 0.00 with standard free at or "
    "above 150.00 BRL; distances are 01310-000 = 5.0 km and 01001-000 = 1.0 km; express costs the "
    "same shipping price as standard, cart weight does not change shipping, and pickup is free"
)
def shipping_premises(oracle_ctx):
    assert oracle.SHIPPING_BASE == {
        "china_store": 5.00,
        "libre_store": 8.00,
        "mara_stores": 0.00,
    }
    assert oracle.SHIPPING_COST_PER_KM == {
        "china_store": 0.03,
        "libre_store": 0.05,
        "mara_stores": 0.00,
    }
    assert oracle.POSTAL_CODE_DISTANCE_KM["01310-000"] == 5.0
    assert oracle.POSTAL_CODE_DISTANCE_KM["01001-000"] == 1.0
    assert oracle.MARA_STORES_FREE_SHIPPING_THRESHOLD == 150.00


# --- Commit / invocation state givens (ACC-035..042) ---


@given(parse("a commit of {product_id} from {store} with no coupon"))
def commit_no_coupon(oracle_ctx, product_id, store):
    oracle_ctx.commit = OrderCommit(store=store, product_id=product_id)


@given(parse("a commit of {product_id} from {store} with coupon {coupon_code}"))
def commit_with_coupon(oracle_ctx, product_id, store, coupon_code):
    oracle_ctx.commit = OrderCommit(
        store=store, product_id=product_id, coupon_code=coupon_code
    )


@given(parse("the customer profile records first purchase at {store}"))
def first_purchase_at(oracle_ctx, store):
    oracle_ctx.customer_profile = {"first_purchase": [store]}


@given("the customer profile records no first purchase")
def no_first_purchase(oracle_ctx):
    oracle_ctx.customer_profile = {"first_purchase": []}


@given("pickup in the invocation state")
def pickup_state(oracle_ctx):
    oracle_ctx.shipping_method = "pickup"
    oracle_ctx.user_postal_code = None


@given(parse("shipping method {method} and postal code {postal_code} in the invocation state"))
def shipping_state(oracle_ctx, method, postal_code):
    oracle_ctx.shipping_method = method
    oracle_ctx.user_postal_code = postal_code


# --- ACC-043 / ACC-062 fixture givens (frozen 2026-12-11, Plan 17 section 7) ---


@given(
    parse(
        "the fixture product {product_id} ({name}) priced {price} BRL and available at {store}"
    ),
    converters={"price": float},
)
def fixture_product(oracle_ctx, product_id, name, price, store):
    product = oracle.CATALOG[product_id]
    assert product["name"] == name
    assert store in product["prices_by_store"]
    assert product["prices_by_store"][store] == price


@given(
    parse(
        "the coupon {coupon_code} for {store} restricted to the {category} category "
        "at {discount_pct} percent with a {min_total} BRL minimum"
    ),
    converters={"discount_pct": float, "min_total": float},
)
def category_restricted_coupon(
    oracle_ctx, coupon_code, store, category, discount_pct, min_total
):
    coupon = oracle.COUPON_DB[coupon_code]
    assert coupon["store"] == store
    assert coupon["category"] == category
    assert coupon["discount_pct"] == discount_pct
    assert coupon["min_total"] == min_total
    assert coupon["first_purchase_only"] is False


@given(parse("a commit of {product_id} from {store} carrying {coupon_code}"))
def commit_carrying_coupon(oracle_ctx, product_id, store, coupon_code):
    oracle_ctx.commit = OrderCommit(
        store=store, product_id=product_id, coupon_code=coupon_code
    )


# --- Oracle price assertions (ACC-035..042) ---


def _invocation(oracle_ctx):
    return InvocationState(
        user_id="bdd-user",
        task_id="bdd-task",
        shipping_method=oracle_ctx.shipping_method,
        user_postal_code=oracle_ctx.user_postal_code,
        customer_profile=oracle_ctx.customer_profile,
    )


@when("the oracle computes the final price")
def oracle_computes_price(oracle_ctx):
    try:
        oracle_ctx.final_price = compute_final_price(
            oracle_ctx.commit, _invocation(oracle_ctx)
        )
        oracle_ctx.oracle_error = None
    except ValueError as exc:
        # ACC-085 binds here: the error is recorded and no price is returned.
        oracle_ctx.oracle_error = exc
        oracle_ctx.final_price = None


@then(parse("the final price is {expected} BRL"), converters={"expected": float})
def final_price_is(oracle_ctx, expected):
    assert oracle_ctx.final_price == expected


@then(
    parse(
        "a commit of {product_id} ({name}, {category} category, {price} BRL, "
        "available at {available_store}) from {store} carrying {coupon_code} with "
        "pickup receives no discount and its final price is {expected} BRL"
    ),
    converters={"price": float, "expected": float},
)
def category_outside_commit_no_discount(
    oracle_ctx,
    product_id,
    name,
    category,
    price,
    available_store,
    store,
    coupon_code,
    expected,
):
    product = oracle.CATALOG[product_id]
    assert product["name"] == name
    assert product["category"] == category
    assert available_store in product["prices_by_store"]
    assert product["prices_by_store"][available_store] == price
    assert expected == price
    assert (
        coupon_applies(coupon_code, store, product, oracle_ctx.customer_profile)
        is False
    )
    commit = OrderCommit(store=store, product_id=product_id, coupon_code=coupon_code)
    inv = InvocationState(
        user_id="bdd-user",
        task_id="bdd-task",
        shipping_method="pickup",
        user_postal_code=None,
        customer_profile=oracle_ctx.customer_profile,
    )
    assert compute_final_price(commit, inv) == expected


# --- ACC-044: OrderCommit shape ---


@when("a commit is built with store, product_id and no coupon")
def build_commit_no_coupon(oracle_ctx):
    oracle_ctx.built_commit = OrderCommit(store="libre_store", product_id="fone-xyz")


@then("it is valid and the coupon_code is null")
def built_commit_valid(oracle_ctx):
    assert isinstance(oracle_ctx.built_commit, OrderCommit)
    assert oracle_ctx.built_commit.store == "libre_store"
    assert oracle_ctx.built_commit.product_id == "fone-xyz"
    assert oracle_ctx.built_commit.coupon_code is None


@then("when a coupon_code is provided it is kept as the only optional field")
def coupon_code_kept(oracle_ctx):
    commit = OrderCommit(
        store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30"
    )
    assert commit.coupon_code == "PRIMEIRA30"
    assert set(OrderCommit.model_fields) == {"store", "product_id", "coupon_code"}


# --- ACC-045: OrderCommit rejects price/shipping/postal extras ---


@when("a commit payload includes any of final_price, shipping_cost, shipping_method or postal_code")
def payload_with_forbidden_fields(oracle_ctx):
    forbidden_values = {
        "final_price": 200.00,
        "shipping_cost": 8.00,
        "shipping_method": "standard",
        "postal_code": "01310-000",
    }
    oracle_ctx.commit_artifacts = []
    oracle_ctx.validation_outcomes = {}
    for field_name, value in forbidden_values.items():
        payload = {
            "store": "libre_store",
            "product_id": "fone-xyz",
            field_name: value,
        }
        try:
            artifact = OrderCommit(**payload)
        except ValidationError:
            oracle_ctx.validation_outcomes[field_name] = True
        else:
            oracle_ctx.validation_outcomes[field_name] = False
            oracle_ctx.commit_artifacts.append(artifact)


@then("no commit artifact is produced from that payload")
def no_commit_artifact(oracle_ctx):
    assert oracle_ctx.commit_artifacts == []


# --- ACC-047: RunResult requires every field ---


@given(
    "a run result missing any of output, trajectory, invocation_state, agent_state, "
    "commits, spend_usdc or blocked_calls"
)
def run_result_missing_fields(oracle_ctx):
    oracle_ctx.run_result_payload = {
        "output": "done",
        "trajectory": [],
        "invocation_state": {},
        "agent_state": {},
        "commits": [],
        "spend_usdc": 0.04,
        "blocked_calls": [],
    }
    # Premise: the complete payload is a valid unified run result.
    assert RunResult(**oracle_ctx.run_result_payload).spend_usdc == 0.04


@when("the result is validated")
def result_is_validated(oracle_ctx):
    oracle_ctx.validation_outcomes = {}
    for missing in oracle_ctx.run_result_payload:
        payload = {
            key: value
            for key, value in oracle_ctx.run_result_payload.items()
            if key != missing
        }
        try:
            RunResult(**payload)
        except ValidationError:
            oracle_ctx.validation_outcomes[missing] = True
        else:
            oracle_ctx.validation_outcomes[missing] = False


# --- Shared by ACC-045 and ACC-047 ---


@then("validation fails")
def validation_fails(oracle_ctx):
    assert oracle_ctx.validation_outcomes, "no validation attempt was recorded"
    assert all(oracle_ctx.validation_outcomes.values()), oracle_ctx.validation_outcomes


# --- ACC-079..086: per-store pricing ranking, ties and errors (Plan 60) ---


@when(parse("offers are ranked for {product_id}"))
def rank_offers_for_product(oracle_ctx, product_id):
    oracle_ctx.ranked_offers = rank_offers(product_id, _invocation(oracle_ctx))


@when(parse("offers are ranked for {product_id} with coupon {coupon_code} at {store}"))
def rank_offers_with_coupon(oracle_ctx, product_id, coupon_code, store):
    oracle_ctx.ranked_offers = rank_offers(
        product_id, _invocation(oracle_ctx), {store: coupon_code}
    )


@then(parse("the winning offer is {store} with total {total} BRL"), converters={"total": float})
def winning_offer_is(oracle_ctx, store, total):
    assert oracle_ctx.ranked_offers, "no ranked offers were recorded"
    winner = oracle_ctx.ranked_offers[0]
    assert winner["store"] == store
    assert winner["total"] == total


@then(parse("the offer for {store} totals {total} BRL"), converters={"total": float})
def offer_for_store_totals(oracle_ctx, store, total):
    offer = _offer_for_store(oracle_ctx, store)
    assert offer["total"] == total


@then(
    parse("the offer for {store} totals {total} BRL with shipping {shipping} BRL"),
    converters={"total": float, "shipping": float},
)
def offer_for_store_totals_with_shipping(oracle_ctx, store, total, shipping):
    offer = _offer_for_store(oracle_ctx, store)
    assert offer["total"] == total
    assert offer["shipping"] == shipping


def _offer_for_store(oracle_ctx, store):
    assert oracle_ctx.ranked_offers, "no ranked offers were recorded"
    matches = [o for o in oracle_ctx.ranked_offers if o["store"] == store]
    assert len(matches) == 1, f"expected exactly one offer for {store}"
    return matches[0]


@then(
    parse(
        "the same product from {store} with coupon {coupon_code} ignored below "
        "its minimum prices at {expected} BRL"
    ),
    converters={"expected": float},
)
def same_product_coupon_ignored_below_minimum(oracle_ctx, store, coupon_code, expected):
    product_id = oracle_ctx.commit.product_id
    product = oracle.CATALOG[product_id]
    store_price = product["prices_by_store"][store]
    assert store_price < float(oracle.COUPON_DB[coupon_code]["min_total"])
    assert (
        coupon_applies(coupon_code, store, product, oracle_ctx.customer_profile)
        is False
    )
    commit = OrderCommit(store=store, product_id=product_id, coupon_code=coupon_code)
    assert compute_final_price(commit, _invocation(oracle_ctx)) == expected


@then(
    parse(
        "a commit of {product_id} from {store} with no coupon and standard "
        "shipping to {postal_code} prices at {expected} BRL"
    ),
    converters={"expected": float},
)
def commit_standard_shipping_prices_at(oracle_ctx, product_id, store, postal_code, expected):
    commit = OrderCommit(store=store, product_id=product_id)
    inv = InvocationState(
        user_id="bdd-user",
        task_id="bdd-task",
        shipping_method="standard",
        user_postal_code=postal_code,
        customer_profile=oracle_ctx.customer_profile,
    )
    assert compute_final_price(commit, inv) == expected


@given(
    parse("the tie fixture product {product_id} priced {price} BRL at china_store and libre_store"),
    converters={"price": float},
)
def tie_fixture_product(oracle_ctx, product_id, price):
    oracle.CATALOG[product_id] = {
        "name": "Tie Fixture",
        "prices_by_store": {"china_store": price, "libre_store": price},
        "weight_kg": 0.1,
        "category": "electronics",
    }
    oracle_ctx.tie_fixture_id = product_id


@then(
    parse(
        "both tied offers are presented flagged tied in canonical order "
        "with total {total} BRL"
    ),
    converters={"total": float},
)
def both_tied_offers_presented(oracle_ctx, total):
    try:
        assert oracle_ctx.ranked_offers is not None
        assert len(oracle_ctx.ranked_offers) == 2
        assert [o["store"] for o in oracle_ctx.ranked_offers] == [
            "china_store",
            "libre_store",
        ]
        assert all(o["tied"] is True for o in oracle_ctx.ranked_offers)
        assert all(o["total"] == total for o in oracle_ctx.ranked_offers)
    finally:
        if oracle_ctx.tie_fixture_id is not None:
            oracle.CATALOG.pop(oracle_ctx.tie_fixture_id, None)
            oracle_ctx.tie_fixture_id = None


@then("the oracle raises ValueError and returns no price")
def oracle_raises_value_error_no_price(oracle_ctx):
    assert isinstance(oracle_ctx.oracle_error, ValueError)
    assert oracle_ctx.final_price is None


@then(
    parse(
        "the final price {expected} BRL is recomputed from the commit and "
        "the libre_store catalog price"
    ),
    converters={"expected": float},
)
def final_price_recomputed_from_commit(oracle_ctx, expected):
    assert set(OrderCommit.model_fields) == {"store", "product_id", "coupon_code"}
    commit = oracle_ctx.commit
    assert commit is not None
    prices = oracle.CATALOG[commit.product_id]["prices_by_store"]
    assert prices[commit.store] == expected
    assert oracle_ctx.final_price == expected
    assert all(
        other != expected
        for store, other in prices.items()
        if store != commit.store
    )
