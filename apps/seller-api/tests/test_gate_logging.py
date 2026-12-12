"""Plan 47 §5: seller gate logging legs L1-L7 + zero-record negatives N1-N3.

Every facilitator failure exit emits exactly one WARNING record on
logger ``seller_api.main`` with the pinned message template and uniform
``extra`` schema, while the wire response stays the identical bare 402.
No-proof, replay, and success legs emit nothing. Proof sentinels (and
the proof hash) must never appear in any record; scripted reason /
message / exception sentinels must appear verbatim.
"""

import hashlib
import logging

import pytest
from conftest import TEST_SELLER, FakeFacilitator, build_client, mismatched_requirements
from x402.http import decode_payment_required_header

SHIPPING = "/entregas/cotacoes"
APPLICABLE = "/loja/cupons/aplicaveis"
AGGREGATOR = "/agregador/cupons"
SHIPPING_BODY = {"store": "libre_store", "postal_code": "01310-000", "cart": []}
APPLICABLE_BODY = {
    "store": "libre_store",
    "cart": [],
    "customer_profile": {"first_purchase": []},
}

PROOF_SENTINEL = "sentinel-proof-do-not-log-47"
PROOF_HASH = hashlib.sha256(PROOF_SENTINEL.encode("utf-8")).hexdigest()
INVALID_REASON = "sentinel_invalid_reason_47"
INVALID_MESSAGE = "sentinel-invalid-message-47"
ERROR_REASON = "sentinel_error_reason_47"
ERROR_MESSAGE = "sentinel-error-message-47"
VERIFY_EXC_MESSAGE = "sentinel-exc-message-verify-47"
SETTLE_EXC_MESSAGE = "sentinel-exc-message-settle-47"

REASON_FIELDS = (
    "invalid_reason",
    "invalid_message",
    "error_reason",
    "error_message",
)


def _gate_records(caplog):
    return [r for r in caplog.records if r.name == "seller_api.main"]


def _single_record(caplog):
    records = _gate_records(caplog)
    assert len(records) == 1
    record = records[0]
    assert record.name == "seller_api.main"
    assert record.levelno == logging.WARNING
    assert record.exc_info is None
    return record


def _assert_no_gate_records(caplog):
    assert _gate_records(caplog) == []


def _assert_uniform_fields_none(record, *fields):
    for field in fields:
        assert hasattr(record, field)
        assert getattr(record, field) is None


def _assert_no_exc_keys(record):
    assert not hasattr(record, "exc_type")
    assert not hasattr(record, "exc_message")


def _assert_proof_never_logged(caplog, records):
    assert PROOF_SENTINEL not in caplog.text
    assert PROOF_HASH not in caplog.text
    for record in records:
        assert PROOF_SENTINEL not in record.getMessage()
        assert PROOF_HASH not in record.getMessage()
        for value in record.__dict__.values():
            assert PROOF_SENTINEL not in str(value)
            assert PROOF_HASH not in str(value)


def _assert_wire_402(response, amount, wire_sentinels=()):
    assert response.status_code == 402
    body = response.json()
    assert body["error"] == "Payment required"
    assert len(body["accepts"]) == 1
    assert body["accepts"][0]["amount"] == amount
    assert body["extensions"] == {"seller": TEST_SELLER, "network": "eip155:84532"}
    decoded = decode_payment_required_header(response.headers["payment-required"])
    assert decoded.model_dump(mode="json") == body
    assert "coupons" not in body
    assert "best_coupon" not in body
    assert "options" not in body
    for sentinel in (PROOF_SENTINEL, *wire_sentinels):
        assert sentinel not in response.text
        for header_value in response.headers.values():
            assert sentinel not in header_value


def _post_shipping(client, proof=PROOF_SENTINEL):
    return client.post(SHIPPING, json=SHIPPING_BODY, headers={"X-PAYMENT": proof})


def _run_shipping_gate(caplog, fake):
    client, fake, _store = build_client(fake)
    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = _post_shipping(client)
    return response, fake


def _run_shipping_leg(caplog, fake, *, wire_sentinels=()):
    response, fake = _run_shipping_gate(caplog, fake)
    _assert_wire_402(response, "20000", wire_sentinels)
    record = _single_record(caplog)
    return record, fake


def _assert_verify_only_calls(fake):
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []


def _assert_scripted_invalid_reasons(record, gate_event):
    assert record.gate_event == gate_event
    assert record.invalid_reason == INVALID_REASON
    assert record.invalid_message == INVALID_MESSAGE


def _scripted_mismatch_fake(*, verify_valid):
    return FakeFacilitator(
        verify_valid=verify_valid,
        verify_requirements=mismatched_requirements(amount="9999"),
        invalid_reason=INVALID_REASON,
        invalid_message=INVALID_MESSAGE,
    )


def _run_shipping_rejected_none(
    caplog, fake, *, expected_message, gate_event, settle_calls
):
    record, fake = _run_shipping_leg(caplog, fake)
    assert record.getMessage() == expected_message
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == gate_event
    _assert_uniform_fields_none(record, *REASON_FIELDS)
    _assert_no_exc_keys(record)
    _assert_proof_never_logged(caplog, [record])
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == settle_calls
    return record


# ---------------------------------------------------------------------------
# L1: facilitator.verify raises -> verify_exception
# ---------------------------------------------------------------------------
def test_l1_verify_exception_logs_exc_fields(caplog):
    fake = FakeFacilitator(verify_exc=RuntimeError(VERIFY_EXC_MESSAGE))
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = _post_shipping(client)

    _assert_wire_402(
        response, "20000", (VERIFY_EXC_MESSAGE, INVALID_REASON, ERROR_REASON)
    )
    record = _single_record(caplog)
    assert record.getMessage() == (
        "payment gate verify exception route_name=shipping_quotes "
        "gate_event=verify_exception exc_type=RuntimeError "
        f"exc_message={VERIFY_EXC_MESSAGE}"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "verify_exception"
    assert record.exc_type == "RuntimeError"
    assert record.exc_message == VERIFY_EXC_MESSAGE
    _assert_uniform_fields_none(record, *REASON_FIELDS)
    _assert_proof_never_logged(caplog, [record])
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []


# ---------------------------------------------------------------------------
# L2: facilitator.verify returns None -> verify_no_result
# ---------------------------------------------------------------------------
def test_l2_verify_no_result_logs_event_only(caplog):
    _run_shipping_rejected_none(
        caplog,
        FakeFacilitator(verify_none_result=True),
        expected_message=(
            "payment gate verify rejected route_name=shipping_quotes "
            "gate_event=verify_no_result invalid_reason=None invalid_message=None"
        ),
        gate_event="verify_no_result",
        settle_calls=0,
    )


# ---------------------------------------------------------------------------
# L3: verify verdict invalid -> verify_invalid (all three routes)
# ---------------------------------------------------------------------------
L3_ROUTE_ROWS = [
    ("GET", AGGREGATOR, "aggregator_coupons", "10000", None),
    ("POST", APPLICABLE, "store_applicable_coupons", "30000", APPLICABLE_BODY),
    ("POST", SHIPPING, "shipping_quotes", "20000", SHIPPING_BODY),
]


@pytest.mark.parametrize(
    ("method", "path", "route_name", "amount", "body"), L3_ROUTE_ROWS
)
def test_l3_verify_invalid_logs_reasons_all_routes(
    caplog, method, path, route_name, amount, body
):
    fake = FakeFacilitator(
        verify_valid=False,
        invalid_reason=INVALID_REASON,
        invalid_message=INVALID_MESSAGE,
    )
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        if method == "GET":
            response = client.get(path, headers={"X-PAYMENT": PROOF_SENTINEL})
        else:
            response = client.post(
                path, json=body, headers={"X-PAYMENT": PROOF_SENTINEL}
            )

    _assert_wire_402(response, amount, (INVALID_REASON, INVALID_MESSAGE))
    record = _single_record(caplog)
    assert record.getMessage() == (
        f"payment gate verify rejected route_name={route_name} "
        "gate_event=verify_invalid "
        f"invalid_reason={INVALID_REASON} invalid_message={INVALID_MESSAGE}"
    )
    assert record.route_name == route_name
    assert record.gate_event == "verify_invalid"
    assert record.invalid_reason == INVALID_REASON
    assert record.invalid_message == INVALID_MESSAGE
    _assert_uniform_fields_none(record, "error_reason", "error_message")
    _assert_no_exc_keys(record)
    _assert_proof_never_logged(caplog, [record])
    assert len(fake.verify_calls) == 1
    assert fake.settle_calls == []


def test_l3_invalid_verdict_precedes_requirements_mismatch(caplog):
    # L3 before L4: an invalid verdict with mismatched requirements is
    # verify_invalid, matching the pre-decomposition `or` order (§3.1).
    record, fake = _run_shipping_leg(
        caplog,
        _scripted_mismatch_fake(verify_valid=False),
        wire_sentinels=(INVALID_REASON, INVALID_MESSAGE),
    )
    _assert_scripted_invalid_reasons(record, "verify_invalid")
    _assert_proof_never_logged(caplog, [record])
    _assert_verify_only_calls(fake)


# ---------------------------------------------------------------------------
# L4: valid verdict, requirements mismatch -> verify_requirements_mismatch
# ---------------------------------------------------------------------------
def test_l4_requirements_mismatch_logs_none_reasons_when_unset(caplog):
    _run_shipping_rejected_none(
        caplog,
        FakeFacilitator(
            verify_valid=True,
            verify_requirements=mismatched_requirements(amount="9999"),
        ),
        expected_message=(
            "payment gate verify rejected route_name=shipping_quotes "
            "gate_event=verify_requirements_mismatch "
            "invalid_reason=None invalid_message=None"
        ),
        gate_event="verify_requirements_mismatch",
        settle_calls=0,
    )


def test_l4_requirements_mismatch_logs_scripted_reasons_verbatim(caplog):
    record, fake = _run_shipping_leg(
        caplog,
        _scripted_mismatch_fake(verify_valid=True),
        wire_sentinels=(INVALID_REASON, INVALID_MESSAGE),
    )
    _assert_scripted_invalid_reasons(record, "verify_requirements_mismatch")
    assert record.getMessage() == (
        "payment gate verify rejected route_name=shipping_quotes "
        "gate_event=verify_requirements_mismatch "
        f"invalid_reason={INVALID_REASON} invalid_message={INVALID_MESSAGE}"
    )
    assert record.route_name == "shipping_quotes"
    _assert_uniform_fields_none(record, "error_reason", "error_message")
    _assert_no_exc_keys(record)
    _assert_proof_never_logged(caplog, [record])
    _assert_verify_only_calls(fake)


# ---------------------------------------------------------------------------
# L5: facilitator.settle raises -> settle_exception
# ---------------------------------------------------------------------------
def test_l5_settle_exception_logs_exc_fields(caplog):
    fake = FakeFacilitator(settle_exc=RuntimeError(SETTLE_EXC_MESSAGE))
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = _post_shipping(client)

    _assert_wire_402(
        response, "20000", (SETTLE_EXC_MESSAGE, ERROR_REASON, INVALID_REASON)
    )
    record = _single_record(caplog)
    assert record.getMessage() == (
        "payment gate settle exception route_name=shipping_quotes "
        "gate_event=settle_exception exc_type=RuntimeError "
        f"exc_message={SETTLE_EXC_MESSAGE}"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "settle_exception"
    assert record.exc_type == "RuntimeError"
    assert record.exc_message == SETTLE_EXC_MESSAGE
    _assert_uniform_fields_none(record, *REASON_FIELDS)
    _assert_proof_never_logged(caplog, [record])
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == 1


# ---------------------------------------------------------------------------
# L6: facilitator.settle returns None -> settle_no_result
# ---------------------------------------------------------------------------
def test_l6_settle_no_result_logs_event_only(caplog):
    _run_shipping_rejected_none(
        caplog,
        FakeFacilitator(settle_none_result=True),
        expected_message=(
            "payment gate settle rejected route_name=shipping_quotes "
            "gate_event=settle_no_result error_reason=None error_message=None"
        ),
        gate_event="settle_no_result",
        settle_calls=1,
    )


# ---------------------------------------------------------------------------
# L7: settle verdict failed -> settle_failed
# ---------------------------------------------------------------------------
def test_l7_settle_failed_logs_error_reasons(caplog):
    fake = FakeFacilitator(
        settle_success=False,
        error_reason=ERROR_REASON,
        error_message=ERROR_MESSAGE,
    )
    client, fake, _store = build_client(fake)

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = _post_shipping(client)

    _assert_wire_402(response, "20000", (ERROR_REASON, ERROR_MESSAGE))
    record = _single_record(caplog)
    assert record.getMessage() == (
        "payment gate settle rejected route_name=shipping_quotes "
        "gate_event=settle_failed "
        f"error_reason={ERROR_REASON} error_message={ERROR_MESSAGE}"
    )
    assert record.route_name == "shipping_quotes"
    assert record.gate_event == "settle_failed"
    assert record.error_reason == ERROR_REASON
    assert record.error_message == ERROR_MESSAGE
    _assert_uniform_fields_none(record, "invalid_reason", "invalid_message")
    _assert_no_exc_keys(record)
    _assert_proof_never_logged(caplog, [record])
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == 1


# ---------------------------------------------------------------------------
# N1-N3: no-proof / replay / success legs emit zero records
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-PAYMENT": ""},
        {"X-PAYMENT": "   "},
        {"PAYMENT-SIGNATURE": ""},
    ],
)
def test_n1_no_proof_logs_nothing(caplog, headers):
    client, fake, _store = build_client()

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = client.post(SHIPPING, json=SHIPPING_BODY, headers=headers)

    _assert_wire_402(response, "20000")
    _assert_no_gate_records(caplog)
    assert fake.verify_calls == []
    assert fake.settle_calls == []


def test_n2_replay_logs_nothing_across_both_requests(caplog):
    client, fake, _store = build_client()

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        first = _post_shipping(client)
        second = _post_shipping(client)

    assert first.status_code == 200
    _assert_wire_402(second, "20000")
    _assert_no_gate_records(caplog)
    assert PROOF_SENTINEL not in caplog.text
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == 1


def test_n3_successful_payment_logs_nothing(caplog):
    client, fake, _store = build_client()

    with caplog.at_level(logging.WARNING, logger="seller_api.main"):
        response = _post_shipping(client)

    assert response.status_code == 200
    assert response.json()["options"]
    _assert_no_gate_records(caplog)
    assert PROOF_SENTINEL not in caplog.text
    assert len(fake.verify_calls) == 1
    assert len(fake.settle_calls) == 1
