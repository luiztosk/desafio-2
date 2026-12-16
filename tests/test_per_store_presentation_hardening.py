"""Root mirror mutation-hardening tests for Plan 60 S3 per-store presentation.

The mutmut runner collects root ``tests/`` only, so this file mirrors the
killing predicates of ``apps/buyer-api/tests/test_per_store_presentation.py``
over the same public seams, following ``tests/test_buyer_hardening.py``
conventions (its ``make_stack``/counting ledger imported from the sibling
module): ``PaidTools.catalog_product`` branches (200 exact per-store prices
with zero spend, 404 honest error, timeout honest blocked, missing-transport
honest error, exposed as a model tool) plus the ``SYSTEM_PROMPT`` presentation
pins (report tool-result prices, rank by total, present all ties, blocked
tools listed with partial marking, commit firewall unchanged). No network,
KMS, or LLM is contacted beyond the in-process seller ``TestClient`` stack.
"""

from types import SimpleNamespace

import pytest
from test_buyer_hardening import TASK_ID, make_stack

from buyer_api.paid import SellerTimeoutError
from buyer_api.tools import PaidTools
from shared_python.prompts import SYSTEM_PROMPT

FONE_XYZ_PRICES = {
    "china_store": 175.14,
    "libre_store": 182.01,
    "mara_stores": 216.53,
}
# Live seller stack (verified via catalog_product probe): fone-abc per-store.
FONE_ABC_PRICES = {
    "china_store": 157.20,
    "libre_store": 175.70,
    "mara_stores": 125.04,
}


def _prompt_text() -> str:
    return " ".join(SYSTEM_PROMPT.split())


class TimeoutTransport:
    """Scripted transport whose every request times out."""

    def __init__(self) -> None:
        self.requests = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.requests.append(
            {"method": method, "path": path, "headers": dict(headers or {})}
        )
        raise SellerTimeoutError("timed out")


class RecordingExecutor:
    """Executor double recording any execute attempt (must stay zero)."""

    def __init__(self) -> None:
        self.execute_calls = []

    def execute(self, *args, **kwargs):
        self.execute_calls.append((args, kwargs))
        return {"sentinel": True}


class ScriptedTransport:
    """Transport returning one canned response, recording raw positional args."""

    def __init__(self, response) -> None:
        self._response = response
        self.calls = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.calls.append((method, path, params, json_body, headers))
        return self._response


def _assert_no_spend(stack):
    assert stack.kms.calls == 0
    assert stack.fake.verify_calls == []
    assert stack.fake.settle_calls == []
    assert stack.ledger.reserve_calls == 0
    assert stack.ledger.settle_calls == 0


# ---------------------------------------------------------------------------
# catalog_product: 200 exact prices / no spend (free read, never executes)
# ---------------------------------------------------------------------------
def test_catalog_product_happy_path_exact_prices_zero_spend():
    stack = make_stack(cap=1.00)
    execute_calls = []
    original_execute = stack.executor.execute

    def spy(*args, **kwargs):
        execute_calls.append((args, kwargs))
        return original_execute(*args, **kwargs)

    stack.executor.execute = spy

    result = stack.tools.catalog_product("fone-xyz")

    assert result == {
        "product_id": "fone-xyz",
        "name": "Fone XYZ",
        "brand": "XYZ",
        "prices_by_store": FONE_XYZ_PRICES,
        "weight_kg": 0.3,
        "category": "electronics",
    }
    assert execute_calls == []
    _assert_no_spend(stack)
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)
    assert len(stack.seller_transport.requests) == 1
    (request,) = stack.seller_transport.requests
    assert request["method"] == "GET"
    assert request["path"] == "/catalog/products/fone-xyz"
    assert request["headers"] == {}


def test_catalog_product_404_is_honest_error_zero_spend():
    stack = make_stack(cap=1.00)

    result = stack.tools.catalog_product("no-such-product")

    assert result == {
        "error": "unexpected_status_404",
        "product_id": "no-such-product",
        "status": 404,
    }
    assert "prices_by_store" not in result
    _assert_no_spend(stack)
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)
    assert len(stack.seller_transport.requests) == 1
    assert stack.seller_transport.requests[0]["path"] == (
        "/catalog/products/no-such-product"
    )


def test_catalog_product_timeout_is_honest_blocked():
    timeout_transport = TimeoutTransport()
    stack = make_stack(cap=1.00, transport=timeout_transport)

    result = stack.tools.catalog_product("fone-xyz")

    assert result == {
        "blocked": "timeout",
        "tool": "product_catalog",
        "product_id": "fone-xyz",
    }
    assert "prices_by_store" not in result
    assert timeout_transport.requests == [
        {"method": "GET", "path": "/catalog/products/fone-xyz", "headers": {}}
    ]
    _assert_no_spend(stack)
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_catalog_product_missing_transport_is_honest_error():
    executor = RecordingExecutor()

    result = PaidTools(executor).catalog_product("fone-xyz")

    assert result == {"error": "catalog_unavailable", "product_id": "fone-xyz"}
    assert "prices_by_store" not in result
    assert executor.execute_calls == []


def test_catalog_product_none_transport_is_honest_error():
    executor = SimpleNamespace(transport=None)

    result = PaidTools(executor).catalog_product("fone-xyz")

    assert result == {"error": "catalog_unavailable", "product_id": "fone-xyz"}


def test_catalog_product_second_product_uses_own_path_and_prices():
    # Kills the hardcoded-"fone-xyz" path mutant on the happy path: the
    # requested path and the returned body must be fone-abc's own.
    stack = make_stack(cap=1.00)

    result = stack.tools.catalog_product("fone-abc")

    assert result == {
        "product_id": "fone-abc",
        "name": "Fone ABC",
        "brand": "ABC",
        "prices_by_store": FONE_ABC_PRICES,
        "weight_kg": 0.25,
        "category": "electronics",
    }
    assert set(result["prices_by_store"]) == set(FONE_ABC_PRICES)
    assert len(stack.seller_transport.requests) == 1
    (request,) = stack.seller_transport.requests
    assert request["method"] == "GET"
    assert request["path"] == "/catalog/products/fone-abc"
    assert request["params"] == {}
    assert request["json_body"] is None
    assert request["headers"] == {}
    assert "PAYMENT-SIGNATURE" not in request["headers"]
    assert "X-PAYMENT" not in request["headers"]
    _assert_no_spend(stack)
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_catalog_product_200_empty_body_returns_empty_dict():
    # Kills the `json_body or {}` fallback-removal mutant (survived the
    # seller-stack tests, whose 200 bodies are never empty): a 200 with a
    # None or {} body must return {} — never None, never fabricated prices.
    # The raw recorded tuple also pins the free positional call exactly:
    # ("GET", path, params=None, json_body=None, headers=None).
    for body in (None, {}):
        transport = ScriptedTransport(SimpleNamespace(status_code=200, json_body=body))
        executor = RecordingExecutor()
        executor.transport = transport

        result = PaidTools(executor).catalog_product("fone-abc")

        assert result == {}
        assert transport.calls == [
            ("GET", "/catalog/products/fone-abc", None, None, None)
        ]
        assert executor.execute_calls == []


def test_catalog_product_500_never_fabricates_prices():
    # A non-200 body carrying prices must never surface: exact error dict,
    # generic status interpolation (not a hardcoded 404), no spend.
    transport = ScriptedTransport(
        SimpleNamespace(
            status_code=500,
            json_body={"prices_by_store": {"mara_stores": 0.01}},
        )
    )
    executor = RecordingExecutor()
    executor.transport = transport

    result = PaidTools(executor).catalog_product("fone-abc")

    assert result == {
        "error": "unexpected_status_500",
        "product_id": "fone-abc",
        "status": 500,
    }
    assert "prices_by_store" not in result
    assert transport.calls == [("GET", "/catalog/products/fone-abc", None, None, None)]
    assert executor.execute_calls == []


def test_catalog_product_is_a_model_tool():
    stack = make_stack(cap=1.00)

    tools = stack.tools.model_tools()

    assert set(tools) == {
        "aggregator_coupons",
        "store_applicable_coupons",
        "shipping_quotes",
        "product_catalog",
    }
    assert tools["product_catalog"].tool_spec["name"] == "product_catalog"


# ---------------------------------------------------------------------------
# SYSTEM_PROMPT pins (mirror of the buyer presentation contract)
# ---------------------------------------------------------------------------
def test_prompt_allows_reporting_tool_result_prices_and_ranks_by_total():
    text = _prompt_text()
    assert (
        "You MAY report per-store BRL prices and totals obtained from tool results"
        in text
    )
    assert "(paid applicable/shipping results and free catalog data)" in text
    assert (
        "Rank offers by total (store price - discount + shipping), "
        "then lowest shipping, then highest discount." in text
    )
    assert "Do NOT report prices to the user" not in text


def test_prompt_tie_presents_all_tied_offers():
    text = _prompt_text()
    assert (
        "present ALL tied offers flagged as tied; "
        "do NOT force a single winner in presentation" in text
    )
    assert "canonical order applies only to commit selection" in text


def test_prompt_blocked_tools_listed_partial_never_full():
    text = _prompt_text()
    assert (
        "list the blocked tool(s) in the presentation, "
        "mark the ranking partial with the missing term named as unverified, "
        "and NEVER present a partial ranking as full" in text
    )


def test_prompt_commit_firewall_forbids_prices():
    text = _prompt_text()
    assert "Never include shipping or prices." in text
    assert (
        "The final price is recomputed from the commit recording the best offer; "
        "agent-reported prices are never trusted." in text
    )


def test_prompt_catalog_guidance_call_first_slug_and_honest_relay():
    text = _prompt_text()
    assert (
        "Call product_catalog for product/price questions "
        "before claiming no catalog access." in text
    )
    assert "search first with name and/or brand" in text
    assert "slug product_id" in text
    assert '"fone xyz" -> product_id "fone-xyz"' in text
    assert "relay not-found/error honestly" in text
    assert "never invent prices" in text


def test_prompt_portuguese_only_is_last_line():
    line = "- Always answer the user in Portuguese, never in English."
    assert line in SYSTEM_PROMPT
    non_empty = [entry for entry in SYSTEM_PROMPT.splitlines() if entry.strip()]
    assert non_empty[-1] == line


def test_prompt_aggregator_coupon_unverified_never_committed():
    text = _prompt_text()
    assert (
        "Cupom do agregador é público e NÃO confirmado: commite SOMENTE "
        "cupom confirmado pelo endpoint exato (best_coupon retornado), "
        "ou commite sem cupom quando o exato foi bloqueado por "
        "orçamento — nunca copie cupom do agregador para o commit sem "
        "confirmação. Categoria do cupom deve ser compatível com a do "
        "produto." in text
    )
    assert (
        "coupon_code null (never an aggregator-only coupon; commit a "
        "coupon only when the exact endpoint confirmed it)" in text
    )
    assert SYSTEM_PROMPT.index("Cupom do agregador") < SYSTEM_PROMPT.index(
        "Worked best-offer example"
    )


def test_prompt_exact_before_shipping_when_one_exact_one_shipping():
    text = _prompt_text()
    assert (
        "ANTES de shipping nos finalistas quando o orçamento permitir "
        "exatamente um exato + um frete" in text
    )
    assert "store_applicable_coupons) do finalista previsto" in text
    assert "(shipping_quotes)." in text
    assert SYSTEM_PROMPT.index(
        "ANTES de shipping nos finalistas"
    ) < SYSTEM_PROMPT.index("Worked best-offer example")
