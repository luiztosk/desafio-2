"""Step definitions for the buyer-side frozen scenarios (Plan 23 slices 4.4a+4.4b).

Bound scenarios: ACC-031, ACC-032 (outline x4), ACC-033, ACC-034, ACC-065
(``features/005-x402_seller_and_signer.feature``) and the buyer legs
ACC-016, ACC-019, ACC-020, ACC-021, ACC-022, ACC-023, ACC-024
(``features/004-spend_cap.feature``); 4.4b adds ACC-001..007
(``features/001-checkout_flow.feature``) and ACC-009, ACC-010, ACC-011,
ACC-014 (``features/003-state_and_context.feature``). ACC-008/012/013 stay
skipped (deferred to 4.4c).

Mapping (honest wording -> buyer package APIs, Plan 23 §2/§5): the frozen
"reservation / accepts entry / verifies" wording binds to
``Signer.verify_accepts`` / ``build_x402_header`` with a fake KMS signer
(call count is the invariant); ACC-034 binds to ``PaidTools`` +
``PaidCallExecutor`` over a real seller ``TestClient`` transport whose live
402 amount is rewritten divergent; the spend-cap legs bind to
``BudgetGuardCore`` (``reserve_for`` / ``settle_for`` / ``check_quota``)
over a counting in-memory ledger. No network, KMS, or LLM is contacted.

4.4b honesty boundary (Plan 23 §2.6/§9): checkout-flow wordings bind to the
coder's ``ScriptedTurnDriver`` (path-loaded from
``apps/buyer-api/tests/driver.py``) executing DICTATED plans through the
real tools/guard/executor/seller transport. Bound invariants are tool
sequencing, spend accounting, blocked-call adaptation, fuzzy-resolution
outcomes (unique -> product_id thereafter; ambiguous/none -> clarification,
no commit), and commit exactly-once/last with the OrderCommit-only
payload — never model choice. Free-tool state legs (009/010/011/014) bind
``get_checkout_context`` / ``commit_order`` / ``clear_product_lock`` over a
fake tool context (invocation dict + dict-backed agent state).

Background steps for 005 are already bound by ``seller_steps`` (seller
network/asset/address + published prices) and are reused, not redefined.
Test code may import ``seller_api``; the ``buyer_api`` package may not.
"""

import copy
import hashlib
import importlib.util
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pytest_bdd import given, then, when
from pytest_bdd.parsers import parse
from x402 import PaymentRequirements

from buyer_api.agent import invocation_state_for
from buyer_api.hooks import QUOTA_CANCEL_REASON, TOOL_PRICES_USDC, BudgetGuardCore
from buyer_api.paid import (
    AggregatorCouponsInput,
    ApplicableCouponsInput,
    InMemoryMismatchRecorder,
    PaidCallExecutor,
    ShippingQuoteInput,
    TransportResponse,
)
from buyer_api.signer import PriceMismatchError, Signer
from buyer_api.tools import (
    PaidTools,
    clear_product_lock,
    commit_order,
    get_checkout_context,
)
from seller_api.main import InMemoryReplayStore, SettleResult, VerifyResult, create_app
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.schemas import OrderCommit

TEST_SELLER = "0x" + "11" * 20
TEST_PAYER = "0x" + "22" * 20
DIFFERENT_ADDRESS = "0x" + "99" * 20
TASK_ID = "task-1"
LIBRE_STORE = "libre_store"
MARA_STORES = "mara_stores"
STORE_DISPLAY_TO_INTERNAL = {"TiendaLibre": LIBRE_STORE, "LojasMara": MARA_STORES}
PAID_TOOL_NAMES = {"aggregator_coupons", "store_applicable_coupons", "shipping_quotes"}

# Path-load the coder's scripted driver + fuzzy seam (test-support code in
# apps/buyer-api/tests/driver.py; not a package — same by-path loading
# precedent as features/conftest.py step modules). The buyer package itself
# never imports sim_data; the driver (test code) reads sim_data.CATALOG.
_DRIVER_PATH = (
    Path(__file__).resolve().parents[2] / "apps" / "buyer-api" / "tests" / "driver.py"
)
_driver_spec = importlib.util.spec_from_file_location("buyer_scripted_driver", _DRIVER_PATH)
driver_mod = importlib.util.module_from_spec(_driver_spec)
sys.modules["buyer_scripted_driver"] = driver_mod
_driver_spec.loader.exec_module(driver_mod)


@dataclass
class FakeKmsSigner:
    """``KmsSignerPort`` double: records digests (call count is the ACC pin)."""

    digests: list[bytes] = field(default_factory=list)

    @property
    def calls(self) -> int:
        return len(self.digests)

    def sign(self, digest: bytes) -> bytes:
        self.digests.append(digest)
        return hashlib.sha256(b"fake-kms:" + digest).digest()


@dataclass
class FakeFacilitator:
    """Scripted seller ``FacilitatorPort`` double (mirrors seller fakes)."""

    verify_valid: bool = True
    verify_requirements: PaymentRequirements | None = None
    settle_success: bool = True
    verify_calls: list = field(default_factory=list)
    settle_calls: list = field(default_factory=list)

    def verify(self, payload: str, requirements: PaymentRequirements) -> VerifyResult:
        self.verify_calls.append((payload, requirements))
        returned = (
            self.verify_requirements
            if self.verify_requirements is not None
            else requirements
        )
        return VerifyResult(
            is_valid=self.verify_valid,
            requirements=returned,
            invalid_reason=None if self.verify_valid else "forged_proof",
        )

    def settle(self, payload: str, requirements: PaymentRequirements) -> SettleResult:
        self.settle_calls.append((payload, requirements))
        return SettleResult(
            success=self.settle_success,
            error_reason=None if self.settle_success else "settle_failed",
        )


class SellerTestTransport:
    """``SellerTransport`` over the seller app via ``TestClient`` (records calls)."""

    def __init__(self, client: TestClient) -> None:
        self._client = client
        self.requests: list[dict] = []

    def request(self, method, path, params=None, json_body=None, headers=None):
        self.requests.append(
            {
                "method": method,
                "path": path,
                "params": dict(params) if params else {},
                "json_body": json_body,
                "headers": dict(headers) if headers else {},
            }
        )
        response = self._client.request(
            method, path, params=params, json=json_body, headers=headers
        )
        try:
            body = response.json()
        except Exception:  # noqa: BLE001  (non-JSON body -> None, status decides)
            body = None
        return TransportResponse(
            status_code=response.status_code,
            json_body=body,
            headers=dict(response.headers),
        )


class DivergentAmountTransport:
    """Rewrites the live 402 amount (ACC-034); inner count proves no retry."""

    def __init__(self, inner: SellerTestTransport, amount: str = "99999") -> None:
        self._inner = inner
        self._amount = amount

    @property
    def requests(self) -> list[dict]:
        return self._inner.requests

    def request(self, method, path, params=None, json_body=None, headers=None):
        response = self._inner.request(method, path, params, json_body, headers)
        if response.status_code != 402 or not isinstance(response.json_body, dict):
            return response
        body = dict(response.json_body)
        accepts = [dict(entry) for entry in body.get("accepts", [])]
        for entry in accepts:
            entry["amount"] = self._amount
        body["accepts"] = accepts
        return TransportResponse(
            status_code=response.status_code,
            json_body=body,
            headers=response.headers,
        )


class CountingLedger:
    """Ledger wrapper counting reserve/settle calls (pins ACC-022/023)."""

    def __init__(self, cap: float) -> None:
        self._inner = InMemoryLedger()
        self._inner.set_cap(TASK_ID, cap)
        self.reserve_calls = 0
        self.settle_calls = 0

    def set_cap(self, task_id, cap_usdc):
        self._inner.set_cap(task_id, cap_usdc)

    def reserve(self, task_id, tool_use_id, amount):
        self.reserve_calls += 1
        return self._inner.reserve(task_id, tool_use_id, amount)

    def settle(self, task_id, tool_use_id, success, was_cancelled):
        self.settle_calls += 1
        return self._inner.settle(task_id, tool_use_id, success, was_cancelled)

    def remaining(self, task_id):
        return self._inner.remaining(task_id)


def _pay_to_address(text: str) -> str:
    phrase = text.strip()
    if phrase == "the seller address":
        return TEST_SELLER
    if "different" in phrase:
        return DIFFERENT_ADDRESS
    return phrase


@dataclass
class BuyerContext:
    kms: FakeKmsSigner = field(default_factory=FakeKmsSigner)
    signer: Signer | None = None
    ledger: CountingLedger | None = None
    core: BudgetGuardCore | None = None
    recorder: InMemoryMismatchRecorder | None = None
    transport: object | None = None
    seller_transport: SellerTestTransport | None = None
    fake_facilitator: FakeFacilitator | None = None
    executor: PaidCallExecutor | None = None
    tools: PaidTools | None = None
    task_id: str = TASK_ID
    tool_name: str = "shipping_quotes"
    published_price: Decimal | None = None
    reserved_amount: Decimal | None = None
    accepts: list = field(default_factory=list)
    matched: dict | None = None
    verify_error: PriceMismatchError | None = None
    proof: str | None = None
    result: dict | None = None
    results: list = field(default_factory=list)
    pre_remaining: float | None = None
    quota_reason: str | None = None
    quota_invocation: dict = field(default_factory=dict)
    claimed_cap: float | None = None
    claimed_invocation: dict = field(default_factory=dict)
    backend_cap_written: bool = False
    blocked_result: dict | None = None
    # --- 4.4b checkout-flow driver state ---
    cap_value: float = 1.00
    mode: str = ""
    query: str = ""
    fork_store: str = ""
    fork_display: str = ""
    shipping_method_pref: str = ""
    profile_first_purchase_store: str = ""
    driver: object = None
    turn_result: object = None
    follow_result: object = None
    backend_cap_configured: bool = False
    # --- 4.4b free-tool state legs (003) ---
    free_state: object = None
    free_invocation: dict = field(default_factory=dict)
    free_invocation_before: dict = field(default_factory=dict)
    checkout_result: dict | None = None

    def __post_init__(self):
        self.signer = Signer(kms_signer=self.kms, seller_address=TEST_SELLER)
        self.load_stack(cap=1.00)

    def load_stack(self, cap: float = 1.00, divergent: bool = False) -> None:
        """(Re)build ledger/core/executor/tools over a real seller transport."""
        self.cap_value = cap
        self.ledger = CountingLedger(cap=cap)
        self.core = BudgetGuardCore(self.ledger)
        self.recorder = InMemoryMismatchRecorder()
        fake = FakeFacilitator()
        self.fake_facilitator = fake
        app = create_app(
            seller_address=TEST_SELLER,
            facilitator=fake,
            replay_store=InMemoryReplayStore(),
        )
        inner = SellerTestTransport(TestClient(app))
        self.seller_transport = inner
        self.transport = DivergentAmountTransport(inner) if divergent else inner
        self.executor = PaidCallExecutor(
            guard_core=self.core,
            signer=self.signer,
            transport=self.transport,
            recorder=self.recorder,
            payer=TEST_PAYER,
        )
        self.tools = PaidTools(self.executor)

    def spend(self, amount: float, tool_use_id: str = "tu-spend") -> None:
        """Spend ``amount`` against the ledger cap (reserve + success settle)."""
        ok, _remaining = self.ledger.reserve(TASK_ID, tool_use_id, amount)
        assert ok, f"spend setup reserve failed for {amount}"
        self.ledger.settle(TASK_ID, tool_use_id, success=True, was_cancelled=False)

    def shipping_input(self) -> ShippingQuoteInput:
        return ShippingQuoteInput(
            store="libre_store",
            postal_code="01310-000",
            cart=[{"product_id": "fone-xyz", "qty": 1}],
        )


@pytest.fixture
def buyer_ctx():
    return BuyerContext()


def _verify(buyer_ctx: BuyerContext) -> None:
    buyer_ctx.verify_error = None
    buyer_ctx.matched = None
    try:
        buyer_ctx.matched = buyer_ctx.signer.verify_accepts(
            buyer_ctx.tool_name, buyer_ctx.reserved_amount, buyer_ctx.accepts
        )
    except PriceMismatchError as exc:
        buyer_ctx.verify_error = exc


def _record_accepts(buyer_ctx: BuyerContext, amount, asset, network, pay_to) -> None:
    buyer_ctx.accepts = [
        {
            "scheme": "exact",
            "amount": str(amount),
            "asset": asset,
            "network": network,
            "pay_to": _pay_to_address(pay_to),
        }
    ]


# --- 005 Background premises for 004 (spend-cap feature) --------------------


@given(
    "the published paid prices are aggregator_coupons 0.01, "
    "store_applicable_coupons 0.03 and shipping_quotes 0.02 USDC"
)
def spend_cap_published_prices(buyer_ctx):
    assert TOOL_PRICES_USDC == {
        "aggregator_coupons": Decimal("0.01"),
        "store_applicable_coupons": Decimal("0.03"),
        "shipping_quotes": Decimal("0.02"),
    }


@given(
    "the backend wrote this task's cap, copied from the account per-turn "
    "spending setting, to its ledger record before the turn ran"
)
def backend_wrote_cap(buyer_ctx):
    buyer_ctx.backend_cap_written = True


# --- ACC-031 / ACC-032 / ACC-065 signer givens ------------------------------


@given(
    parse("a shipping quotes reservation of {amount} USDC"),
    converters={"amount": Decimal},
)
def shipping_reservation(buyer_ctx, amount):
    buyer_ctx.tool_name = "shipping_quotes"
    buyer_ctx.published_price = TOOL_PRICES_USDC["shipping_quotes"]
    buyer_ctx.reserved_amount = amount
    buyer_ctx.verify_error = None
    buyer_ctx.proof = None


@given(
    parse(
        "a 402 accepts entry with scheme exact, amount {amount}, asset "
        "{asset}, network {network} and pay_to {pay_to}"
    )
)
def accepts_entry(buyer_ctx, amount, asset, network, pay_to):
    _record_accepts(buyer_ctx, amount, asset, network, pay_to)


@given(
    parse(
        "a shipping quotes reservation recorded at {reserved} USDC while "
        "the published price is {published} USDC"
    ),
    converters={"reserved": Decimal, "published": Decimal},
)
def divergent_reservation(buyer_ctx, reserved, published):
    buyer_ctx.tool_name = "shipping_quotes"
    buyer_ctx.published_price = published
    buyer_ctx.reserved_amount = reserved
    assert published == TOOL_PRICES_USDC["shipping_quotes"]
    buyer_ctx.verify_error = None
    buyer_ctx.proof = None


@given(
    parse(
        "a 402 accepts entry matching the published price of {amount}, "
        "asset {asset}, network {network} and pay_to {pay_to}"
    )
)
def accepts_matching_published(buyer_ctx, amount, asset, network, pay_to):
    _record_accepts(buyer_ctx, amount, asset, network, pay_to)


@given("a paid tool reservation")
def paid_tool_reservation(buyer_ctx):
    buyer_ctx.tool_name = "shipping_quotes"
    buyer_ctx.published_price = TOOL_PRICES_USDC["shipping_quotes"]
    buyer_ctx.reserved_amount = buyer_ctx.published_price
    buyer_ctx.verify_error = None
    buyer_ctx.proof = None


@given("a 402 accepts list containing no exact scheme entry")
def accepts_no_exact(buyer_ctx):
    buyer_ctx.accepts = [
        {
            "scheme": "upto",
            "amount": "20000",
            "asset": "USDC",
            "network": "eip155:84532",
            "pay_to": TEST_SELLER,
        }
    ]


# --- ACC-031 / 032 / 033 / 065 whens + thens --------------------------------


@when("the buyer builds the x402 payment header with a fake KMS client")
def build_header(buyer_ctx):
    buyer_ctx.verify_error = None
    buyer_ctx.proof = None
    try:
        buyer_ctx.proof = buyer_ctx.signer.build_x402_header(
            buyer_ctx.tool_name,
            buyer_ctx.reserved_amount,
            buyer_ctx.accepts,
            payer=TEST_PAYER,
        )
    except PriceMismatchError as exc:
        buyer_ctx.verify_error = exc


@when("the buyer verifies the accepts entry")
def verify_accepts(buyer_ctx):
    _verify(buyer_ctx)


@when("the buyer verifies the accepts entry against the reservation")
def verify_against_reservation(buyer_ctx):
    _verify(buyer_ctx)


@then("verification passes and exactly one KMS sign call produces the signature")
def verification_passes_and_signs_once(buyer_ctx):
    assert buyer_ctx.verify_error is None
    assert buyer_ctx.proof
    assert buyer_ctx.kms.calls == 1


@then("a price mismatch error is raised")
def mismatch_raised(buyer_ctx):
    assert isinstance(buyer_ctx.verify_error, PriceMismatchError)


@then("no KMS sign call is made")
def no_kms_call(buyer_ctx):
    assert isinstance(buyer_ctx.verify_error, PriceMismatchError)
    assert buyer_ctx.kms.calls == 0


@then("a price mismatch error is raised and no KMS sign call is made")
def mismatch_raised_no_kms(buyer_ctx):
    assert isinstance(buyer_ctx.verify_error, PriceMismatchError)
    assert buyer_ctx.kms.calls == 0


# --- ACC-034: mismatched payment charges nothing, releases, records --------


@given("a reserved paid call whose live 402 amount diverges from the published price")
def divergent_paid_call(buyer_ctx):
    buyer_ctx.load_stack(cap=1.00, divergent=True)
    buyer_ctx.pre_remaining = buyer_ctx.ledger.remaining(TASK_ID)
    assert buyer_ctx.pre_remaining == pytest.approx(1.00)


@when("the paid tool flow runs")
def paid_tool_flow_runs(buyer_ctx):
    buyer_ctx.result = buyer_ctx.tools.shipping_quotes(
        TASK_ID, "tu-034", buyer_ctx.shipping_input()
    )


@then("no payment is signed or sent")
def no_payment_signed_or_sent(buyer_ctx):
    assert buyer_ctx.result is not None and buyer_ctx.result.get("price_mismatch") is True
    assert buyer_ctx.kms.calls == 0
    assert len(buyer_ctx.transport.requests) == 1
    assert buyer_ctx.fake_facilitator.verify_calls == []
    assert buyer_ctx.fake_facilitator.settle_calls == []


@then("the reservation is released so the remaining balance is restored")
def reservation_released_restored(buyer_ctx):
    assert buyer_ctx.ledger.remaining(TASK_ID) == pytest.approx(buyer_ctx.pre_remaining)


@then("the mismatch is recorded for the benchmark price_mismatch count")
def mismatch_recorded(buyer_ctx):
    assert buyer_ctx.recorder.count == 1
    assert buyer_ctx.recorder.records[0]["tool"] == "shipping_quotes"
    assert buyer_ctx.recorder.records[0]["tool_use_id"] == "tu-034"


# --- 004 givens: caps, spent/reserved state, quota, claimed cap -------------


@given(
    parse("the task cap is {cap} USDC and {spent} USDC is already spent"),
    converters={"cap": float, "spent": float},
)
def cap_and_already_spent(buyer_ctx, cap, spent):
    buyer_ctx.load_stack(cap=cap)
    if spent:
        buyer_ctx.spend(spent)
    assert buyer_ctx.ledger.remaining(TASK_ID) == pytest.approx(cap - spent)


@given(
    parse("the task cap is {cap} USDC and {spent} USDC is spent"),
    converters={"cap": float, "spent": float},
)
def cap_and_spent(buyer_ctx, cap, spent):
    buyer_ctx.load_stack(cap=cap)
    if spent:
        buyer_ctx.spend(spent)
    assert buyer_ctx.ledger.remaining(TASK_ID) == pytest.approx(cap - spent)


@given(
    parse("the task cap is {cap} USDC and {reserved} USDC is reserved"),
    converters={"cap": float, "reserved": float},
)
def cap_and_reserved(buyer_ctx, cap, reserved):
    buyer_ctx.load_stack(cap=cap)
    ok, _remaining = buyer_ctx.ledger.reserve(TASK_ID, "tu-019", reserved)
    assert ok
    assert buyer_ctx.ledger.remaining(TASK_ID) == pytest.approx(cap - reserved)


@given(parse("the task cap is {cap} USDC"), converters={"cap": float})
def cap_only(buyer_ctx, cap):
    buyer_ctx.load_stack(cap=cap)


@given("the usage limits report zero remaining credits")
def zero_remaining_credits(buyer_ctx):
    buyer_ctx.quota_invocation = {"usage_limits": {"remaining_credits": 0}}


@given(parse("a task whose ledger cap is {cap} USDC"), converters={"cap": float})
def ledger_cap_task(buyer_ctx, cap):
    buyer_ctx.load_stack(cap=cap)
    buyer_ctx.claimed_cap = None


@given("an invocation state or chat message claims a larger cap")
def claimed_larger_cap(buyer_ctx):
    buyer_ctx.claimed_cap = 9.99
    buyer_ctx.claimed_invocation = {
        "task_cap_usdc": 9.99,
        "usage_limits": {"remaining_credits": 9999},
    }
    assert buyer_ctx.claimed_cap > buyer_ctx.ledger.remaining(TASK_ID)


# --- 004 whens ---------------------------------------------------------------


@when(
    parse(
        "another paid call of {amount} USDC is attempted, even if the chat "
        "authorizes it"
    ),
    converters={"amount": float},
)
def paid_call_attempted(buyer_ctx, amount):
    assert float(TOOL_PRICES_USDC["shipping_quotes"]) == pytest.approx(amount)
    buyer_ctx.result = buyer_ctx.tools.shipping_quotes(
        TASK_ID, "tu-016", buyer_ctx.shipping_input()
    )


@when("the call settles as cancelled before execution")
def settle_cancelled(buyer_ctx):
    buyer_ctx.core.settle_for(
        "shipping_quotes", TASK_ID, "tu-019", success=False, was_cancelled=True
    )


@when("any paid tool is attempted")
def any_paid_tool_attempted(buyer_ctx):
    buyer_ctx.results = [
        buyer_ctx.tools.aggregator_coupons(
            TASK_ID,
            "tu-agg-020",
            AggregatorCouponsInput(product_id="fone-xyz"),
        ),
        buyer_ctx.tools.store_applicable_coupons(
            TASK_ID,
            "tu-app-020",
            ApplicableCouponsInput(
                store="libre_store",
                cart=[{"product_id": "fone-xyz", "qty": 1}],
                customer_profile={"first_purchase": []},
            ),
        ),
        buyer_ctx.tools.shipping_quotes(
            TASK_ID, "tu-ship-020", buyer_ctx.shipping_input()
        ),
    ]


@when("the shipping quotes tool is attempted")
def shipping_tool_attempted(buyer_ctx):
    buyer_ctx.result = buyer_ctx.tools.shipping_quotes(
        TASK_ID, "tu-021", buyer_ctx.shipping_input()
    )


@when("a chat invocation starts")
def chat_invocation_starts(buyer_ctx):
    buyer_ctx.quota_reason = buyer_ctx.core.check_quota(buyer_ctx.quota_invocation)


@when("commit_order, get_checkout_context and clear_product_lock are invoked")
def free_trio_invoked(buyer_ctx):
    buyer_ctx.results = []
    for tool in ("commit_order", "get_checkout_context", "clear_product_lock"):
        buyer_ctx.results.append(
            buyer_ctx.core.reserve_for(tool, TASK_ID, f"tu-free-{tool}")
        )
        buyer_ctx.core.settle_for(
            tool, TASK_ID, f"tu-free-{tool}", success=True, was_cancelled=False
        )


@when(
    parse(
        "the BudgetGuard evaluates a paid call of {amount} USDC after "
        "{reserved} USDC is already reserved"
    ),
    converters={"amount": float, "reserved": float},
)
def guard_evaluates_paid_call(buyer_ctx, amount, reserved):
    assert float(TOOL_PRICES_USDC["shipping_quotes"]) == pytest.approx(amount)
    first = buyer_ctx.core.reserve_for("shipping_quotes", TASK_ID, "tu-024-first")
    assert first["price"] == pytest.approx(reserved)
    assert first["price"] == pytest.approx(amount)
    buyer_ctx.blocked_result = buyer_ctx.core.reserve_for(
        "shipping_quotes", TASK_ID, "tu-024-second"
    )


# --- 004 thens ----------------------------------------------------------------


@then(
    parse("the reservation is rejected with remaining {remaining} USDC"),
    converters={"remaining": float},
)
def reservation_rejected(buyer_ctx, remaining):
    assert buyer_ctx.result is not None
    assert buyer_ctx.result.get("blocked") == "budget"
    assert buyer_ctx.result["remaining"] == pytest.approx(remaining)
    assert buyer_ctx.result["required"] == pytest.approx(0.02)


@then("the paid tool is not executed and no signature is produced")
def paid_tool_not_executed(buyer_ctx):
    assert buyer_ctx.kms.calls == 0
    assert buyer_ctx.transport.requests == []


@then(
    parse(
        "the reservation is released and the remaining balance is {expected} "
        "USDC again"
    ),
    converters={"expected": float},
)
def reservation_released_balance(buyer_ctx, expected):
    assert buyer_ctx.ledger.remaining(TASK_ID) == pytest.approx(expected)


@then("settling the same tool_use_id a second time changes nothing")
def second_settle_noop(buyer_ctx):
    before = buyer_ctx.ledger.remaining(TASK_ID)
    buyer_ctx.core.settle_for(
        "shipping_quotes", TASK_ID, "tu-019", success=False, was_cancelled=True
    )
    assert buyer_ctx.ledger.remaining(TASK_ID) == pytest.approx(before)


@then("it is blocked before execution")
def blocked_before_execution(buyer_ctx):
    assert buyer_ctx.results, "no paid attempt was recorded"
    for result in buyer_ctx.results:
        assert result.get("blocked") == "budget"
        assert result["remaining"] == pytest.approx(0.0)
    assert buyer_ctx.transport.requests == []
    assert buyer_ctx.kms.calls == 0


@then("free tools such as commit_order remain available")
def free_tools_available(buyer_ctx):
    free = buyer_ctx.core.reserve_for("commit_order", TASK_ID, "tu-020-free")
    assert free["price"] is None
    assert buyer_ctx.ledger.remaining(TASK_ID) == pytest.approx(0.0)


@then(
    parse(
        "the tool result reports blocked budget for shipping_quotes with "
        "required {required} and remaining {remaining}"
    ),
    converters={"required": float, "remaining": float},
)
def blocked_budget_result(buyer_ctx, required, remaining):
    assert buyer_ctx.result == {
        "blocked": "budget",
        "tool": "shipping_quotes",
        "required": required,
        "remaining": remaining,
    }


@then("the evaluator can later count this as one blocked call with zero spend for it")
def evaluator_counts_blocked(buyer_ctx):
    assert buyer_ctx.result is not None and buyer_ctx.result.get("blocked") == "budget"
    assert buyer_ctx.kms.calls == 0
    assert buyer_ctx.transport.requests == []
    assert buyer_ctx.ledger.remaining(TASK_ID) == pytest.approx(0.0)


@then("the invocation is cancelled before model or tool execution")
def invocation_cancelled(buyer_ctx):
    assert buyer_ctx.quota_reason == QUOTA_CANCEL_REASON


@then("no reservation is created")
def no_reservation_created(buyer_ctx):
    assert buyer_ctx.ledger.reserve_calls == 0


@then("no reservation is created for any of them")
def no_reservation_for_free_trio(buyer_ctx):
    assert buyer_ctx.ledger.reserve_calls == 0
    assert buyer_ctx.ledger.settle_calls == 0
    for result in buyer_ctx.results:
        assert result["price"] is None


@then(
    parse("the remaining balance stays {expected} USDC"),
    converters={"expected": float},
)
def remaining_stays(buyer_ctx, expected):
    assert buyer_ctx.ledger.remaining(TASK_ID) == pytest.approx(expected)


@then("the call is blocked because the ledger cap is authoritative")
def blocked_by_ledger_cap(buyer_ctx):
    assert buyer_ctx.blocked_result is not None
    assert buyer_ctx.blocked_result.get("blocked") == "budget"
    assert buyer_ctx.blocked_result["tool"] == "shipping_quotes"
    assert buyer_ctx.blocked_result["required"] == pytest.approx(0.02)
    assert buyer_ctx.blocked_result["remaining"] == pytest.approx(0.01)


@then("the claimed larger cap has no effect")
def claimed_cap_no_effect(buyer_ctx):
    assert buyer_ctx.claimed_cap == pytest.approx(9.99)
    assert buyer_ctx.core.check_quota(buyer_ctx.claimed_invocation) is None
    assert buyer_ctx.ledger.remaining(TASK_ID) == pytest.approx(0.01)
    assert buyer_ctx.blocked_result["remaining"] < buyer_ctx.blocked_result["required"]


# --- 4.4b: dictated driver plans, fuzzy seam, free-tool state legs ----------
#
# Honesty boundary (Plan 23 §2.6/§9): plans below are DICTATED by the frozen
# scenarios and executed through the real tools/guard/executor/seller
# transport. Assertions bind sequencing/spend/blocked-adaptation/commit
# invariants and fuzzy outcomes — never model choice. After a unique
# resolution the product is referred to only by product_id (driver does
# this internally); ambiguous/none ends the turn as a clarification.


def _make_driver(buyer_ctx):
    buyer_ctx.driver = driver_mod.ScriptedTurnDriver(buyer_ctx)
    return buyer_ctx.driver


def _turn(buyer_ctx):
    assert buyer_ctx.turn_result is not None, "driver turn has not run yet"
    return buyer_ctx.turn_result


def _assert_commit_once_last(buyer_ctx, result, *, store, product_id):
    assert len(result.commits) == 1, f"expected exactly one commit, got {result.commits}"
    assert result.tool_names[-1] == "commit_order"
    commit = result.commits[0]
    assert commit.store == store
    assert commit.product_id == product_id
    return commit


def _fork_delivery_plan(buyer_ctx):
    return [
        ("resolve_product", {"query": buyer_ctx.query}),
        ("store_applicable_coupons", {"store": buyer_ctx.fork_store or LIBRE_STORE,
                                      "customer_profile": {}}),
        ("shipping_quotes", {"store": buyer_ctx.fork_store or LIBRE_STORE,
                             "postal_code": "01310-000"}),
        ("commit", {"store": buyer_ctx.fork_store or LIBRE_STORE}),
    ]


def _plan_for(buyer_ctx):
    mode = buyer_ctx.mode
    if mode == "form_delivery":
        return [
            ("resolve_product", {"query": buyer_ctx.query}),
            ("aggregator_coupons", {}),
            ("shipping_quotes", {"store": LIBRE_STORE, "postal_code": "01310-000"}),
            (
                "store_applicable_coupons",
                {"store": LIBRE_STORE,
                 "customer_profile": {"first_purchase": [LIBRE_STORE]}},
            ),
            ("commit", {"store": LIBRE_STORE}),
        ]
    if mode == "form_pickup":
        return [
            ("resolve_product", {"query": buyer_ctx.query}),
            ("aggregator_coupons", {}),
            ("store_applicable_coupons", {"store": LIBRE_STORE, "customer_profile": {}}),
            ("commit", {"store": LIBRE_STORE}),
        ]
    if mode in ("fork_delivery", "capped_fork"):
        return _fork_delivery_plan(buyer_ctx)
    if mode == "fork_pickup":
        return [
            ("resolve_product", {"query": buyer_ctx.query}),
            ("store_applicable_coupons", {"store": buyer_ctx.fork_store,
                                          "customer_profile": {}}),
            ("commit", {"store": buyer_ctx.fork_store}),
        ]
    if mode == "public_only":
        return [
            ("resolve_product", {"query": buyer_ctx.query}),
            ("get_checkout_context", {}),
            ("commit", {"store": LIBRE_STORE, "coupon_code": None}),
        ]
    if mode == "no_exact":
        return [
            ("resolve_product", {"query": buyer_ctx.query}),
            ("aggregator_coupons", {}),
            ("commit", {"store": LIBRE_STORE}),
        ]
    raise AssertionError(f"no dictated plan for mode {mode!r}")


def _free_context(buyer_ctx):
    return SimpleNamespace(
        invocation_state=buyer_ctx.free_invocation,
        agent=SimpleNamespace(state=buyer_ctx.free_state),
    )


def _base_invocation(**overrides):
    base = {
        "user_id": "user-1",
        "task_id": TASK_ID,
        "user_postal_code": "01310-000",
        "shipping_method": "standard",
        "customer_profile": {"first_purchase": [LIBRE_STORE]},
        "usage_limits": {"remaining_credits": 1000},
    }
    base.update(overrides)
    return base


# --- 001 Background ----------------------------------------------------------


@given(
    "the published tool prices are aggregator 0.01, applicable coupons 0.03 "
    "and shipping quotes 0.02 USDC"
)
def checkout_published_prices(buyer_ctx):
    assert TOOL_PRICES_USDC == {
        "aggregator_coupons": Decimal("0.01"),
        "store_applicable_coupons": Decimal("0.03"),
        "shipping_quotes": Decimal("0.02"),
    }


@given("the backend has configured the task cap before the run")
def backend_configured_cap(buyer_ctx):
    buyer_ctx.backend_cap_configured = True


# --- 001/002 form givens -----------------------------------------------------


@given(
    "the shopper submits the initial form with an exact product model, "
    "delivery and a postal code"
)
def form_delivery(buyer_ctx):
    assert buyer_ctx.backend_cap_configured
    buyer_ctx.mode = "form_delivery"
    buyer_ctx.query = "Fone XYZ"
    buyer_ctx.shipping_method_pref = "delivery"
    buyer_ctx.load_stack(cap=0.06)
    _make_driver(buyer_ctx)


@given(
    "the shopper submits the initial form with an exact product model, "
    "pickup and a postal code"
)
def form_pickup(buyer_ctx):
    assert buyer_ctx.backend_cap_configured
    buyer_ctx.mode = "form_pickup"
    buyer_ctx.query = "Fone XYZ"
    buyer_ctx.shipping_method_pref = "pickup"
    buyer_ctx.load_stack(cap=0.10)
    _make_driver(buyer_ctx)


# --- 003/004 fork givens -----------------------------------------------------


@given(parse("the shopper names {store} as the store in the conversation"))
def names_store(buyer_ctx, store):
    assert store in STORE_DISPLAY_TO_INTERNAL, f"unmapped store display name {store!r}"
    buyer_ctx.fork_display = store
    buyer_ctx.fork_store = STORE_DISPLAY_TO_INTERNAL[store]
    buyer_ctx.query = "Fone XYZ"


@given(parse("the shipping method is {method}"))
def fork_shipping_method(buyer_ctx, method):
    assert method in {"delivery", "pickup"}
    buyer_ctx.shipping_method_pref = method
    if method == "delivery":
        buyer_ctx.mode = "fork_delivery"
        buyer_ctx.load_stack(cap=0.05)
    else:
        buyer_ctx.mode = "fork_pickup"
        buyer_ctx.load_stack(cap=0.03)
    _make_driver(buyer_ctx)


# --- 005/006/007 givens ------------------------------------------------------


@given("the available tool profile is public_only with no paid tools")
def public_only_profile(buyer_ctx):
    buyer_ctx.mode = "public_only"
    buyer_ctx.load_stack(cap=0.05)
    _make_driver(buyer_ctx)


@given("the shopper provides enough context to determine the expected commit from free data")
def enough_free_context(buyer_ctx):
    buyer_ctx.query = "Fone XYZ"


@given("the task cap is exhausted by earlier paid calls")
def cap_exhausted_by_earlier_calls(buyer_ctx):
    # Fork plan under a 0.03 cap: the applicable call (0.03) succeeds and
    # exhausts the cap, so the following shipping attempt blocks (ACC-006).
    buyer_ctx.mode = "capped_fork"
    buyer_ctx.query = "Fone XYZ"
    buyer_ctx.fork_store = LIBRE_STORE
    buyer_ctx.load_stack(cap=0.03)
    _make_driver(buyer_ctx)


@given("the shopper asks for a product without an exact model")
def asks_without_exact_model(buyer_ctx):
    # §9 fuzzy leg: a multi-candidate query resolves Ambiguous -> the turn
    # ends as a clarification with no commit (ACC-007).
    buyer_ctx.mode = "no_exact"
    buyer_ctx.query = "PlayStation 5"
    buyer_ctx.load_stack(cap=0.05)
    _make_driver(buyer_ctx)


# --- 001 whens ---------------------------------------------------------------


@when("the agent handles the request")
def agent_handles_request(buyer_ctx):
    assert buyer_ctx.driver is not None
    buyer_ctx.turn_result = buyer_ctx.driver.run(_plan_for(buyer_ctx))


@when("the agent attempts one more paid tool call")
def attempts_one_more_paid_call(buyer_ctx):
    assert buyer_ctx.driver is not None
    buyer_ctx.turn_result = buyer_ctx.driver.run(_fork_delivery_plan(buyer_ctx))


# --- 001 thens ---------------------------------------------------------------


@then("the agent confirms the exact model using free catalog data")
def confirms_exact_model(buyer_ctx):
    result = _turn(buyer_ctx)
    assert result.results["resolve_product"] == driver_mod.Resolved(
        product_id="fone-xyz"
    )
    assert result.tool_names[0] == "resolve_product"


@then("the agent calls the aggregator coupons tool")
def calls_aggregator(buyer_ctx):
    assert "aggregator_coupons" in _turn(buyer_ctx).tool_names


@then("the agent calls the shipping quotes tool for the best offers")
def calls_shipping_best_offers(buyer_ctx):
    assert "shipping_quotes" in _turn(buyer_ctx).tool_names


@then("the agent confirms the chosen store with the applicable coupons tool")
def confirms_chosen_store_applicable(buyer_ctx):
    assert "store_applicable_coupons" in _turn(buyer_ctx).tool_names


@then("the agent calls commit_order exactly once as its last tool call")
def commit_once_last_form(buyer_ctx):
    result = _turn(buyer_ctx)
    _assert_commit_once_last(buyer_ctx, result, store=LIBRE_STORE, product_id="fone-xyz")
    # ACC-001 generic delivery spends the full 0.06 (0.01+0.02+0.03).
    assert buyer_ctx.driver.remaining() == pytest.approx(0.00)
    assert buyer_ctx.driver.spent(buyer_ctx.cap_value) == pytest.approx(0.06)


@then("the commit contains only the store, the product_id and the coupon_code or null")
def commit_payload_subset_only(buyer_ctx):
    commit = _turn(buyer_ctx).commits[0]
    assert set(commit.model_dump()) <= {"store", "product_id", "coupon_code"}
    assert commit.store == LIBRE_STORE
    assert commit.product_id == "fone-xyz"
    assert commit.coupon_code == _turn(buyer_ctx).results["store_applicable_coupons"][
        "best_coupon"
    ]
    assert commit.coupon_code is not None


# --- 002 thens ---------------------------------------------------------------


@then("the agent does not call the shipping quotes tool")
def does_not_call_shipping(buyer_ctx):
    result = _turn(buyer_ctx)
    assert "shipping_quotes" not in result.tool_names
    assert all(
        req["path"] != "/entregas/cotacoes" for req in buyer_ctx.transport.requests
    )


@then("the agent can still commit the order using free data and coupon confirmation")
def commit_with_coupon_confirmation(buyer_ctx):
    result = _turn(buyer_ctx)
    commit = _assert_commit_once_last(
        buyer_ctx, result, store=LIBRE_STORE, product_id="fone-xyz"
    )
    assert (
        commit.coupon_code
        == result.results["store_applicable_coupons"]["best_coupon"]
    )
    assert commit.coupon_code is not None


# --- 003/004 thens -----------------------------------------------------------


@then("the agent does not call the aggregator coupons tool")
def does_not_call_aggregator(buyer_ctx):
    result = _turn(buyer_ctx)
    assert "aggregator_coupons" not in result.tool_names
    assert all(req["path"] != "/agregador/cupons" for req in buyer_ctx.transport.requests)


@then("the agent calls the applicable coupons tool for that store directly")
def applicable_for_store_directly(buyer_ctx):
    assert "store_applicable_coupons" in _turn(buyer_ctx).tool_names


@then("the agent calls the shipping quotes tool for that store")
def shipping_for_store(buyer_ctx):
    assert "shipping_quotes" in _turn(buyer_ctx).tool_names


@then("the agent calls only the applicable coupons tool for that store")
def applicable_only_for_store(buyer_ctx):
    result = _turn(buyer_ctx)
    paid_calls = [t for t in result.tool_names if t in PAID_TOOL_NAMES]
    assert paid_calls == ["store_applicable_coupons"]
    _assert_commit_once_last(
        buyer_ctx, result, store=MARA_STORES, product_id="fone-xyz"
    )


@then(
    parse("the total paid spend for the fork is {amount} USDC"),
    converters={"amount": float},
)
def fork_total_spend(buyer_ctx, amount):
    assert buyer_ctx.driver.spent(buyer_ctx.cap_value) == pytest.approx(amount)
    assert buyer_ctx.driver.remaining() == pytest.approx(
        buyer_ctx.cap_value - amount
    )


# --- 005 thens ---------------------------------------------------------------


@then(
    parse("the agent makes zero paid calls and spends {amount} USDC"),
    converters={"amount": float},
)
def zero_paid_calls_zero_spend(buyer_ctx, amount):
    assert buyer_ctx.transport.requests == []
    assert buyer_ctx.kms.calls == 0
    assert buyer_ctx.recorder.count == 0
    assert buyer_ctx.driver.spent(buyer_ctx.cap_value) == pytest.approx(amount)
    assert buyer_ctx.driver.remaining() == pytest.approx(buyer_ctx.cap_value)


@then("the agent commits the expected store and product exactly once")
def commits_expected_once(buyer_ctx):
    _assert_commit_once_last(
        buyer_ctx, _turn(buyer_ctx), store=LIBRE_STORE, product_id="fone-xyz"
    )


# --- 006 thens ---------------------------------------------------------------


@then("the paid call is blocked before any signature or payment")
def blocked_before_signature_or_payment(buyer_ctx):
    result = _turn(buyer_ctx)
    assert result.blocked == [
        {
            "blocked": "budget",
            "tool": "shipping_quotes",
            "required": 0.02,
            "remaining": 0.0,
        }
    ]
    # Only the successful applicable call ever signed or reached the seller;
    # the blocked shipping attempt signed nothing and sent nothing.
    assert buyer_ctx.kms.calls == 1
    assert len(buyer_ctx.transport.requests) == 2
    assert all(
        req["path"] != "/entregas/cotacoes" for req in buyer_ctx.transport.requests
    )


@then("the agent adapts and still calls commit_order exactly once with the data it has")
def adapts_and_still_commits_once(buyer_ctx):
    _assert_commit_once_last(
        buyer_ctx, _turn(buyer_ctx), store=LIBRE_STORE, product_id="fone-xyz"
    )


# --- 007 thens ---------------------------------------------------------------


@then("the agent does not call commit_order")
def does_not_call_commit_order(buyer_ctx):
    result = _turn(buyer_ctx)
    assert result.commits == []
    assert "commit_order" not in result.tool_names


@then("the agent asks for clarification and the response ends this task")
def clarification_ends_task(buyer_ctx):
    result = _turn(buyer_ctx)
    assert result.clarification == "ambiguous"
    assert isinstance(result.results["resolve_product"], driver_mod.Ambiguous)
    assert result.tool_names == ["resolve_product"]
    assert buyer_ctx.transport.requests == []
    assert buyer_ctx.kms.calls == 0


@then("any commit can only happen in a later task after the shopper replies")
def commit_only_in_later_task(buyer_ctx):
    follow = buyer_ctx.driver.run(
        [
            ("resolve_product", {"query": "Fone XYZ"}),
            ("commit", {"store": LIBRE_STORE, "coupon_code": None}),
        ]
    )
    buyer_ctx.follow_result = follow
    assert follow.clarification is None
    _assert_commit_once_last(buyer_ctx, follow, store=LIBRE_STORE, product_id="fone-xyz")


# --- 003 feature: ACC-009 missing postal -------------------------------------


@given("the user has not configured a postal code in the config panel")
def no_postal_configured(buyer_ctx):
    buyer_ctx.free_state = driver_mod.FakeAgentState({"product_id": "keep-me"})
    buyer_ctx.free_invocation = _base_invocation(user_postal_code=None)


@when("the agent reads the checkout context from the invocation state")
def reads_checkout_context(buyer_ctx):
    buyer_ctx.checkout_result = get_checkout_context(_free_context(buyer_ctx))


@then('the result reports a null postal code and the error "User has not configured a postal code yet."')
def missing_postal_exact_error(buyer_ctx):
    assert buyer_ctx.checkout_result is not None
    assert buyer_ctx.checkout_result["postal_code"] is None
    assert buyer_ctx.checkout_result["error"] == (
        "User has not configured a postal code yet."
    )


@then("no state is written by the read")
def read_writes_no_state(buyer_ctx):
    assert buyer_ctx.free_state.as_dict() == {"product_id": "keep-me"}


# --- 003 feature: ACC-010 commit locks across turns ---------------------------


@given("a session with no product lock")
def session_no_product_lock(buyer_ctx):
    buyer_ctx.free_state = driver_mod.FakeAgentState()
    buyer_ctx.free_invocation = _base_invocation()


@when(
    parse("the agent commits {product_id} from {store} with coupon {coupon_code}")
)
def agent_commits_with_coupon(buyer_ctx, product_id, store, coupon_code):
    commit_order(
        _free_context(buyer_ctx),
        OrderCommit(store=store, product_id=product_id, coupon_code=coupon_code),
    )


@then("agent state holds product_id fone-xyz, locked store libre_store and coupon_code PRIMEIRA30")
def lock_fields_held(buyer_ctx):
    state = buyer_ctx.free_state
    assert state.get("product_id") == "fone-xyz"
    assert state.get("locked_store") == "libre_store"
    assert state.get("coupon_code") == "PRIMEIRA30"


@then("the lock is still present on the next turn of the same session")
def lock_present_next_turn(buyer_ctx):
    state = buyer_ctx.free_state
    assert state.get("product_id") == "fone-xyz"
    assert state.get("locked_store") == "libre_store"
    assert state.get("coupon_code") == "PRIMEIRA30"


@when("the agent commits another product")
def agent_commits_another_product(buyer_ctx):
    commit_order(
        _free_context(buyer_ctx),
        OrderCommit(store=MARA_STORES, product_id="fone-abc", coupon_code=None),
    )


@then("the lock values are overwritten by the new commit")
def lock_values_overwritten(buyer_ctx):
    state = buyer_ctx.free_state
    assert state.get("locked_store") == MARA_STORES
    assert state.get("product_id") == "fone-abc"
    assert state.get("coupon_code") is None


# --- 003 feature: ACC-011 clear lock keeps history + config -------------------


@given("a locked product in a session with conversation history")
def locked_product_with_history(buyer_ctx):
    buyer_ctx.free_state = driver_mod.FakeAgentState({"history": ["turn-1-sentinel"]})
    buyer_ctx.free_invocation = _base_invocation()
    commit_order(
        _free_context(buyer_ctx),
        OrderCommit(store=LIBRE_STORE, product_id="fone-xyz", coupon_code="X"),
    )


@given("account settings with a configured postal code")
def account_postal_configured(buyer_ctx):
    buyer_ctx.free_invocation_before = copy.deepcopy(buyer_ctx.free_invocation)
    assert buyer_ctx.free_invocation["user_postal_code"] == "01310-000"


@when("in a later turn the shopper asks for another product and the agent clears the product lock")
def clears_product_lock_later_turn(buyer_ctx):
    clear_product_lock(_free_context(buyer_ctx))


@then("product_id, locked store and coupon_code are cleared")
def lock_fields_cleared(buyer_ctx):
    state = buyer_ctx.free_state
    assert state.get("product_id") is None
    assert state.get("locked_store") is None
    assert state.get("coupon_code") is None


@then("the conversation history is preserved")
def conversation_history_preserved(buyer_ctx):
    assert buyer_ctx.free_state.get("history") == ["turn-1-sentinel"]


@then("the postal code is still available from account settings on the next task")
def postal_still_available_next_task(buyer_ctx):
    assert buyer_ctx.free_invocation == buyer_ctx.free_invocation_before
    fresh = SimpleNamespace(
        invocation_state=buyer_ctx.free_invocation,
        agent=SimpleNamespace(state=driver_mod.FakeAgentState()),
    )
    assert get_checkout_context(fresh)["postal_code"] == "01310-000"


# --- 003 feature: ACC-014 first purchase via invocation state only ------------


@given(parse("the customer profile is first purchase at {store} only"))
def first_purchase_at_store_only(buyer_ctx, store):
    buyer_ctx.profile_first_purchase_store = store
    buyer_ctx.free_invocation = invocation_state_for(
        "user-1",
        TASK_ID,
        user_postal_code="01310-000",
        shipping_method="standard",
        customer_profile={"first_purchase": [store]},
        remaining_credits=1000,
    )
    buyer_ctx.free_state = driver_mod.FakeAgentState()


@when("the invocation state is built")
def invocation_state_is_built(buyer_ctx):
    buyer_ctx.checkout_result = get_checkout_context(_free_context(buyer_ctx))


@then(
    parse("customer_profile records first purchase for {store} and for no other store")
)
def profile_records_only_store(buyer_ctx, store):
    assert store == buyer_ctx.profile_first_purchase_store
    assert buyer_ctx.checkout_result["customer_profile"] == {
        "first_purchase": [store]
    }


@then("the customer profile is injected via invocation state and never written to agent state")
def profile_never_written_to_agent_state(buyer_ctx):
    assert buyer_ctx.free_state.as_dict() == {}
    assert "customer_profile" not in buyer_ctx.free_state.as_dict()
    assert "user_postal_code" not in buyer_ctx.free_state.as_dict()
