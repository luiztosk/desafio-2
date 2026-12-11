"""Unit tests for shared schemas (Plan 16 Phase 4.1 slice).

Pins ACC-044 (valid OrderCommit shapes), ACC-045 (OrderCommit rejects
price/shipping/postal extras) and ACC-047 (RunResult requires all fields).
"""

import pytest
from pydantic import ValidationError

from shared_python.schemas import OrderCommit, RunResult

# --- ACC-044: OrderCommit accepts only store/product_id/optional coupon ---


def test_acc044_commit_without_coupon_is_valid_and_coupon_is_null():
    commit = OrderCommit(store="libre_store", product_id="fone-xyz")
    assert commit.store == "libre_store"
    assert commit.product_id == "fone-xyz"
    assert commit.coupon_code is None


def test_acc044_commit_with_coupon_keeps_it():
    commit = OrderCommit(store="libre_store", product_id="fone-xyz", coupon_code="PRIMEIRA30")
    assert commit.coupon_code == "PRIMEIRA30"


def test_acc044_commit_with_explicit_null_coupon_is_valid():
    commit = OrderCommit(store="mara_stores", product_id="fone-abc", coupon_code=None)
    assert commit.coupon_code is None


# --- ACC-045: OrderCommit rejects extraneous price/shipping/postal fields ---


@pytest.mark.parametrize(
    "extra_field",
    ["final_price", "shipping_cost", "shipping_method", "postal_code", "price"],
)
def test_acc045_commit_rejects_price_shipping_and_postal_extras(extra_field):
    payload = {"store": "libre_store", "product_id": "fone-xyz", extra_field: 123}
    with pytest.raises(ValidationError):
        OrderCommit(**payload)


# --- ACC-047: RunResult requires every field ---


def valid_run_result_payload():
    return {
        "output": "done",
        "trajectory": [],
        "invocation_state": {},
        "agent_state": {},
        "commits": [],
        "spend_usdc": 0.04,
        "blocked_calls": [],
    }


def test_run_result_accepts_all_fields():
    result = RunResult(**valid_run_result_payload())
    assert result.spend_usdc == 0.04
    assert result.commits == []


@pytest.mark.parametrize(
    "missing_field",
    ["output", "trajectory", "invocation_state", "agent_state", "commits", "spend_usdc", "blocked_calls"],
)
def test_acc047_run_result_requires_every_field(missing_field):
    payload = valid_run_result_payload()
    del payload[missing_field]
    with pytest.raises(ValidationError):
        RunResult(**payload)
