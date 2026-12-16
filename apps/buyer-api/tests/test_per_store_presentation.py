"""Per-store presentation reads (Plan 60 S3): free catalog_product + prompt pins.

``PaidTools.catalog_product`` is a free read over the executor's transport
whose model-facing wrapper is registered as a tool: it must return exact
per-store prices from the real seller stack while never reserving/signing/
settling/spending, and must fail honestly (structured dicts, never raise,
never fabricate a price) on 404, timeout, and missing transport. The
SYSTEM_PROMPT pins guard the Plan 60 presentation contract: tool-result
prices MAY be reported, ties present all offers, blocked tools are listed
with the ranking marked partial, and the commit firewall (no
prices/shipping in commit_offer) is unchanged.
"""

from types import SimpleNamespace

import pytest
from conftest import TASK_ID, make_stack

from buyer_api.paid import SellerTimeoutError
from buyer_api.tools import PaidTools
from shared_python.prompts import SYSTEM_PROMPT

FONE_XYZ_PRICES = {
    "china_store": 175.14,
    "libre_store": 182.01,
    "mara_stores": 216.53,
}


def _prompt_text() -> str:
    return " ".join(SYSTEM_PROMPT.split())


class _TimeoutTransport:
    """Scripted transport whose every request times out."""

    def __init__(self) -> None:
        self.requests = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.requests.append(
            {"method": method, "path": path, "headers": dict(headers or {})}
        )
        raise SellerTimeoutError("timed out")


class _RecordingExecutor:
    """Executor double without a transport; records any execute attempt."""

    def __init__(self) -> None:
        self.execute_calls = []

    def execute(self, *args, **kwargs):
        self.execute_calls.append((args, kwargs))
        return {"sentinel": True}


def _spy_on_execute(stack):
    calls = []
    original = stack.executor.execute

    def spy(*args, **kwargs):
        calls.append((args, kwargs))
        return original(*args, **kwargs)

    stack.executor.execute = spy
    return calls


# ---------------------------------------------------------------------------
# catalog_product happy path vs the real seller stack (free, no spend)
# ---------------------------------------------------------------------------
def test_catalog_product_happy_path_exact_prices_no_spend(stack):
    execute_calls = _spy_on_execute(stack)
    remaining_before = stack.ledger.remaining(TASK_ID)

    result = stack.tools.catalog_product("fone-xyz")

    assert result == {
        "product_id": "fone-xyz",
        "name": "Fone XYZ",
        "brand": "XYZ",
        "prices_by_store": FONE_XYZ_PRICES,
        "weight_kg": 0.3,
        "category": "electronics",
    }
    # Exactly one free GET, no proof headers, no x402 round-trip.
    assert len(stack.transport.requests) == 1
    (request,) = stack.transport.requests
    assert request["method"] == "GET"
    assert request["path"] == "/catalog/products/fone-xyz"
    assert request["headers"] == {}
    # Never reserve/sign/settle/spend.
    assert execute_calls == []
    assert stack.kms.calls == 0
    assert stack.fake_facilitator.verify_calls == []
    assert stack.fake_facilitator.settle_calls == []
    assert stack.recorder.count == 0
    assert stack.ledger.remaining(TASK_ID) == remaining_before == pytest.approx(1.00)


def test_catalog_product_unknown_product_is_honest_404(stack):
    result = stack.tools.catalog_product("no-such-product")

    assert result == {
        "error": "unexpected_status_404",
        "product_id": "no-such-product",
        "status": 404,
    }
    assert len(stack.transport.requests) == 1
    assert stack.transport.requests[0]["method"] == "GET"
    assert stack.transport.requests[0]["path"] == "/catalog/products/no-such-product"
    assert stack.kms.calls == 0
    assert stack.fake_facilitator.verify_calls == []
    assert stack.fake_facilitator.settle_calls == []
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_catalog_product_timeout_is_honest_blocked():
    timeout_transport = _TimeoutTransport()
    stack = make_stack(transport=timeout_transport)

    result = stack.tools.catalog_product("fone-xyz")

    assert result == {
        "blocked": "timeout",
        "tool": "product_catalog",
        "product_id": "fone-xyz",
    }
    assert timeout_transport.requests == [
        {"method": "GET", "path": "/catalog/products/fone-xyz", "headers": {}}
    ]
    assert stack.kms.calls == 0
    assert stack.ledger.remaining(TASK_ID) == pytest.approx(1.00)


def test_catalog_product_missing_transport_is_honest_error():
    executor = _RecordingExecutor()
    result = PaidTools(executor).catalog_product("fone-xyz")

    assert result == {"error": "catalog_unavailable", "product_id": "fone-xyz"}
    assert executor.execute_calls == []


def test_catalog_product_none_transport_is_honest_error():
    executor = SimpleNamespace(transport=None)
    result = PaidTools(executor).catalog_product("fone-xyz")

    assert result == {"error": "catalog_unavailable", "product_id": "fone-xyz"}


def test_catalog_product_is_a_model_tool(stack):
    tools = stack.tools.model_tools()

    assert set(tools) == {
        "aggregator_coupons",
        "store_applicable_coupons",
        "shipping_quotes",
        "product_catalog",
    }
    assert tools["product_catalog"].tool_spec["name"] == "product_catalog"


# ---------------------------------------------------------------------------
# SYSTEM_PROMPT pins (Plan 60 §3.2/§3.4 + degradation honesty)
# ---------------------------------------------------------------------------
def test_prompt_allows_reporting_tool_result_prices_in_presentation():
    text = _prompt_text()
    assert (
        "You MAY report per-store BRL prices and totals obtained from tool results"
        in text
    )
    assert "(paid applicable/shipping results and free catalog data)" in text
    assert "Do NOT report prices to the user" not in text


def test_prompt_ranking_formula():
    text = _prompt_text()
    assert (
        "Rank offers by total (store price - discount + shipping), "
        "then lowest shipping, then highest discount." in text
    )


def test_prompt_tie_presents_all_tied_offers():
    text = _prompt_text()
    assert (
        "present ALL tied offers flagged as tied; "
        "do NOT force a single winner in presentation" in text
    )
    assert "canonical order applies only to commit selection" in text


def test_prompt_blocked_tools_listed_and_partial_never_full():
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


def test_prompt_totals_table_winner_rule_and_trap_before_portuguese():
    header = "Loja | Preço | Cupom | Desconto R$ | Subtotal | Frete | TOTAL"
    winner = (
        "Vencedor = MENOR TOTAL (preço − desconto + frete). "
        "Maior desconto % ou frete grátis NUNCA decidem sozinhos."
    )
    assert header in SYSTEM_PROMPT
    assert winner in SYSTEM_PROMPT
    assert "728,87" in SYSTEM_PROMPT and "853,44" in SYSTEM_PROMPT
    assert "store X has 25% off" in SYSTEM_PROMPT
    assert "store Y has free shipping" in SYSTEM_PROMPT
    assert "never restated" in SYSTEM_PROMPT
    assert '"economia" (savings)' in SYSTEM_PROMPT
    pt = "- Always answer the user in Portuguese, never in English."
    assert SYSTEM_PROMPT.count(pt) == 1
    assert SYSTEM_PROMPT.index(header) < SYSTEM_PROMPT.index(pt)
    assert SYSTEM_PROMPT.index(winner) < SYSTEM_PROMPT.index(pt)
    worked = "Worked best-offer example"
    assert SYSTEM_PROMPT.index(header) < SYSTEM_PROMPT.index(worked)
    assert SYSTEM_PROMPT.index(winner) < SYSTEM_PROMPT.index(worked)
    assert SYSTEM_PROMPT.index("728,87") < SYSTEM_PROMPT.index(worked)
    assert SYSTEM_PROMPT.index("853,44") < SYSTEM_PROMPT.index(worked)
    assert SYSTEM_PROMPT.index(worked) < SYSTEM_PROMPT.index(pt)
    non_empty = [e for e in SYSTEM_PROMPT.splitlines() if e.strip()]
    assert non_empty[-1] == pt
