"""Step definitions for the buyer-side frozen scenarios (Plan 23 slices 4.4a+4.4b).

Bound scenarios: ACC-031, ACC-032 (outline x4), ACC-033, ACC-034, ACC-065
(``features/005-x402_seller_and_signer.feature``) and the buyer legs
ACC-016, ACC-019, ACC-020, ACC-021, ACC-022, ACC-023, ACC-024
(``features/004-spend_cap.feature``); 4.4b adds ACC-001..007
(``features/001-checkout_flow.feature``) and ACC-009, ACC-010, ACC-011,
ACC-014 (``features/003-state_and_context.feature``). 4.4c-b adds
ACC-008/012/013 (003) and ACC-058/059/060 (002) over the buyer chat
front door (see the 4.4c-b section at the end of this module).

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
from buyer_api.main import create_app as buyer_create_app
from buyer_api.paid import (
    AggregatorCouponsInput,
    ApplicableCouponsInput,
    InMemoryMismatchRecorder,
    PaidCallExecutor,
    ShippingQuoteInput,
    TransportResponse,
    aggregator_request,
    applicable_request,
    shipping_request,
)
from buyer_api.signer import PriceMismatchError, Signer
from buyer_api.stores import (
    AccountSettings,
    InMemorySessionStore,
    InMemorySettingsStore,
)
from buyer_api.tools import (
    PaidTools,
    clear_product_lock,
    commit_order,
    get_checkout_context,
)
from buyer_api.turn_runner import TurnOutcome, UnsettledReservation
from seller_api.main import InMemoryReplayStore, SettleResult, VerifyResult, create_app
from shared_python import CASES
from shared_python.in_memory_ledger import InMemoryLedger
from shared_python.oracle import rank_offers
from shared_python.schemas import InvocationState, OrderCommit, RunResult

TEST_SELLER = "0x" + "11" * 20
TEST_PRIVATE_SCALAR = int("11" * 32, 16)
TEST_PAYER = "0x19E7E376E7C213B7E7e7e46cc70A5dD086DAff2A"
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

# Path-load the benchmark runner (benchmarks/run.py; not a package — same
# by-path loading precedent as the driver above). Its ``from evaluator
# import FinalPriceEvaluator`` needs benchmarks/evaluator.py registered
# under the plain ``evaluator`` name first (no sys.path mutation; no other
# step module imports a top-level ``evaluator``). The runner itself is
# registered under a unique name so it cannot collide with the
# benchmarks/tests ``import run`` binding in the same pytest process.
_BENCHMARKS_DIR = Path(__file__).resolve().parents[2] / "benchmarks"
_bench_module = _bench_spec = None
for _bench_name, _bench_file in (
    ("evaluator", "evaluator.py"),
    ("benchmarks_run_bdd", "run.py"),
):
    if _bench_name not in sys.modules:
        _bench_spec = importlib.util.spec_from_file_location(
            _bench_name, _BENCHMARKS_DIR / _bench_file
        )
        assert _bench_spec is not None and _bench_spec.loader is not None
        _bench_module = importlib.util.module_from_spec(_bench_spec)
        sys.modules[_bench_name] = _bench_module
        _bench_spec.loader.exec_module(_bench_module)
benchmark_run_mod = sys.modules["benchmarks_run_bdd"]
del _bench_name, _bench_file, _bench_module, _bench_spec


@dataclass
class FakeKmsSigner:
    """``KmsSignerPort`` double: records digests, signs real DER offline."""

    digests: list[bytes] = field(default_factory=list)
    scripted_ders: list[bytes] = field(default_factory=list)
    scalar: int = TEST_PRIVATE_SCALAR

    @property
    def calls(self) -> int:
        return len(self.digests)

    def sign(self, digest: bytes) -> bytes:
        self.digests.append(digest)
        if self.scripted_ders:
            return self.scripted_ders.pop(0)
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import Prehashed

        priv = ec.derive_private_key(self.scalar, ec.SECP256K1())
        return priv.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256())))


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
    # --- 4.4c-a chat front-door state (007 / ACC-061 in 002) ---
    chat_client: object = None
    chat_runner: object = None
    chat_ledger: object = None
    chat_settings_store: object = None
    chat_session_store: object = None
    chat_response: object = None
    chat_expected_spending: float = 0.0
    chat_before_a: object = None
    chat_before_b: object = None
    chat_before_history: list = field(default_factory=list)
    chat_before_agent_state: dict = field(default_factory=dict)
    chat_runner_calls_before: int = 0
    chat_cap_calls_before: list = field(default_factory=list)
    chat_create_calls_before: int = 0
    chat_foreign_session_id: str = ""
    # --- 4.4c-b lifecycle state (003 ACC-008/012/013, 002 ACC-058/059/060) ---
    chat_b_session_id: str = ""
    chat_b_session1_id: str = ""
    chat_b_task1: str = ""
    chat_b_task2: str = ""
    chat_b_response1: object = None
    chat_b_response2: object = None
    chat_b_probes: dict = field(default_factory=dict)
    chat_b_settings_before: object = None
    chat_b_new_spending: float = 0.03
    # --- Plan 60 S4 budget degradation (010 / ACC-087..090) ---
    budget_cap: float | None = None
    budget_flow: dict | None = None
    budget_flows: list = field(default_factory=list)
    budget_outcomes: list = field(default_factory=list)
    budget_aggregate: dict | None = None
    budget_presentation: dict | None = None
    budget_catalog: dict | None = None
    budget_ranked: list = field(default_factory=list)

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
            "extra": {"name": "USDC", "version": "2"},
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


# --- 4.4c-a: chat front door over public HTTP (007 + ACC-061 in 002) -------
#
# Bindings drive the real buyer app (``buyer_api.main.create_app``) via
# ``TestClient`` with a fake ``verify_fn`` (token -> ``sub`` mapping), the
# real in-memory stores, a counting ledger, and a spy test-double runner
# that records the real ``TurnRequest`` plus the ledger balance at runner
# entry (the cap-order probe). No strands/network/KMS is contacted.

CHAT_TOKENS = {
    "chat-token-a": {"sub": "user-a", "token_use": "id"},
    "chat-token-b": {"sub": "user-b", "token_use": "id"},
}
CHAT_AUTH_A = {"Authorization": "Bearer chat-token-a"}
CHAT_AUTH_B = {"Authorization": "Bearer chat-token-b"}


def _chat_verify_fn(token):
    if token not in CHAT_TOKENS:
        raise ValueError("invalid token")
    return dict(CHAT_TOKENS[token])


class ChatCountingLedger(InMemoryLedger):
    """Real ledger recording every ``set_cap`` call (cap-order probe)."""

    def __init__(self):
        super().__init__()
        self.set_cap_calls = []

    def set_cap(self, task_id, cap_usdc):
        self.set_cap_calls.append((task_id, cap_usdc))
        super().set_cap(task_id, cap_usdc)


class ChatCountingSessionStore(InMemorySessionStore):
    """Real session store counting creations (side-effect probe)."""

    def __init__(self):
        super().__init__()
        self.create_calls = 0

    def create(self, owner_sub):
        self.create_calls += 1
        return super().create(owner_sub)


class _DictAgentState:
    """``agent.state`` adapter delegating set/get to a real dict by identity.

    ``commit_order``/``clear_product_lock`` call ``state.set(...)``; this
    adapter binds those real tools to ``TurnRequest.agent_state`` (the
    session record's own dict) instead of poking the dict directly, so
    tool-driven lock writes persist exactly as the production runner's
    strands state would (driver/FakeAgentState pattern, 4.4b).
    """

    def __init__(self, data):
        self._data = data

    def set(self, key, value):
        self._data[key] = value

    def get(self, key, default=None):
        return self._data.get(key, default)

    def as_dict(self):
        return dict(self._data)


def _tool_context_for_agent_state(agent_state, invocation_state):
    return SimpleNamespace(
        invocation_state=invocation_state,
        agent=SimpleNamespace(state=_DictAgentState(agent_state)),
    )


class ChatSpyRunner:
    """Test-double runner recording requests + entry balance, canned outcome.

    4.4c-b extension: ``behavior(request, index)`` (when set) runs after
    the entry probes are recorded and may return an outcome override;
    ``during_turn(request)`` runs before the behavior. Entry snapshots of
    ``agent_state`` (deepcopy) and of the session record's ``history``
    (via the injected session store, when wired) are recorded per call so
    lifecycle bindings can assert runner-entry state, not just post-turn
    state. Returned outcomes are recorded in ``outcomes``.
    """

    def __init__(self):
        self.outcome = TurnOutcome(
            text="ok",
            commits=[
                OrderCommit(
                    store="libre_store",
                    product_id="fone-xyz",
                    coupon_code="PRIMEIRA30",
                )
            ],
        )
        self.requests = []
        self.remaining_at_entry = []
        self.entry_agent_states = []
        self.entry_histories = []
        self.outcomes = []
        self.during_turn = None
        self.behavior = None
        self.session_store = None

    def run(self, request):
        index = len(self.requests)
        self.requests.append(request)
        self.remaining_at_entry.append(request.ledger.remaining(request.task_id))
        self.entry_agent_states.append(copy.deepcopy(dict(request.agent_state)))
        if self.session_store is not None:
            record = self.session_store.get(request.session_id)
            self.entry_histories.append(
                copy.deepcopy(record.history) if record is not None else None
            )
        else:
            self.entry_histories.append(None)
        if self.during_turn is not None:
            self.during_turn(request)
        outcome = self.outcome
        if self.behavior is not None:
            behaved = self.behavior(request, index)
            if behaved is not None:
                outcome = behaved
        self.outcomes.append(outcome)
        return outcome


def _ensure_chat_stack(buyer_ctx):
    if buyer_ctx.chat_client is not None:
        return
    ledger = ChatCountingLedger()
    settings_store = InMemorySettingsStore()
    session_store = ChatCountingSessionStore()
    runner = ChatSpyRunner()
    runner.session_store = session_store
    app = buyer_create_app(
        verify_fn=_chat_verify_fn,
        settings_store=settings_store,
        session_store=session_store,
        ledger=ledger,
        turn_runner=runner,
    )
    buyer_ctx.chat_client = TestClient(app)
    buyer_ctx.chat_runner = runner
    buyer_ctx.chat_ledger = ledger
    buyer_ctx.chat_settings_store = settings_store
    buyer_ctx.chat_session_store = session_store


def _chat_put_settings(buyer_ctx, headers, payload):
    response = buyer_ctx.chat_client.put("/settings", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _chat_seed_a(buyer_ctx):
    return _chat_put_settings(
        buyer_ctx,
        CHAT_AUTH_A,
        {
            "postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": ["libre_store"]},
            "per_turn_spending_usdc": 0.05,
        },
    )


def _chat_seed_b(buyer_ctx):
    return _chat_put_settings(
        buyer_ctx,
        CHAT_AUTH_B,
        {
            "postal_code": "20040-020",
            "shipping_method": "express",
            "customer_profile": {"tier": "b"},
            "per_turn_spending_usdc": 0.07,
        },
    )


def _chat_post(buyer_ctx, headers, payload):
    return buyer_ctx.chat_client.post("/chat", json=payload, headers=headers)


# --- ACC-053 / ACC-054 -------------------------------------------------------


@when("an unauthenticated client posts a message to POST /chat")
def chat_unauthenticated_posts(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    buyer_ctx.chat_response = _chat_post(buyer_ctx, {}, {"message": "buy a phone"})


@when("a client posts a message to POST /chat with an invalid bearer token")
def chat_invalid_token_posts(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    buyer_ctx.chat_response = _chat_post(
        buyer_ctx,
        {"Authorization": "Bearer invalid-token"},
        {"message": "buy a phone"},
    )


@then("the response is HTTP 401")
def chat_response_is_401(buyer_ctx):
    assert buyer_ctx.chat_response is not None
    assert buyer_ctx.chat_response.status_code == 401


@then("no agent turn runs and no tool call, reservation or payment happens")
def chat_no_turn_no_side_effects(buyer_ctx):
    assert buyer_ctx.chat_runner.requests == []
    assert buyer_ctx.chat_runner.remaining_at_entry == []
    assert buyer_ctx.chat_ledger.set_cap_calls == []
    assert buyer_ctx.chat_session_store.create_calls == 0
    assert buyer_ctx.chat_settings_store.get("user-a") is None
    assert buyer_ctx.chat_settings_store.get("user-b") is None


# --- ACC-055 -------------------------------------------------------------------


@given("Cognito signup is invite-only and the user was invited")
def chat_invite_only_user(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)


@given(
    parse("the config panel per-turn spending for the account is {spending} USDC"),
    converters={"spending": float},
)
def chat_configured_spending(buyer_ctx, spending):
    _ensure_chat_stack(buyer_ctx)
    buyer_ctx.chat_expected_spending = spending
    _chat_put_settings(
        buyer_ctx, CHAT_AUTH_A, {"per_turn_spending_usdc": spending}
    )


@when("the authenticated client posts a message to POST /chat")
def chat_authenticated_client_posts(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    buyer_ctx.chat_response = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "buy a phone"}
    )


@then("one agent turn runs and its response is returned when the turn ends")
def chat_one_turn_response_returned(buyer_ctx):
    assert buyer_ctx.chat_response.status_code == 200, buyer_ctx.chat_response.text
    assert len(buyer_ctx.chat_runner.requests) == 1
    body = buyer_ctx.chat_response.json()
    request = buyer_ctx.chat_runner.requests[0]
    assert body["task_id"] == request.task_id
    assert body["session_id"] == request.session_id
    assert body["status"] == "completed"
    assert body["outcome"]["text"] == "ok"
    assert body["outcome"]["commits"] == [
        {
            "store": "libre_store",
            "product_id": "fone-xyz",
            "coupon_code": "PRIMEIRA30",
        }
    ]


@then(
    "the backend has copied the configured per-turn spending into this "
    "turn's ledger record before any tool runs"
)
def chat_cap_copied_before_runner(buyer_ctx):
    body = buyer_ctx.chat_response.json()
    assert buyer_ctx.chat_runner.remaining_at_entry == [
        buyer_ctx.chat_expected_spending
    ]
    assert buyer_ctx.chat_ledger.set_cap_calls == [
        (body["task_id"], buyer_ctx.chat_expected_spending)
    ]


# --- ACC-056 -------------------------------------------------------------------


@given("existing config panel settings for an account")
def chat_existing_settings(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    _chat_seed_a(buyer_ctx)
    _chat_seed_b(buyer_ctx)
    buyer_ctx.chat_before_a = copy.deepcopy(
        buyer_ctx.chat_settings_store.get("user-a")
    )
    buyer_ctx.chat_before_b = copy.deepcopy(
        buyer_ctx.chat_settings_store.get("user-b")
    )


@when(
    "an unauthenticated client attempts to save new postal code or "
    "per-turn spending settings"
)
def chat_unauthenticated_save_attempt(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    buyer_ctx.chat_response = buyer_ctx.chat_client.put(
        "/settings",
        json={"postal_code": "99999-000", "per_turn_spending_usdc": 9.99},
    )


@then("the response is HTTP 401 and the stored settings are unchanged")
def chat_put_401_stored_unchanged(buyer_ctx):
    assert buyer_ctx.chat_response.status_code == 401
    assert buyer_ctx.chat_settings_store.get("user-a") == buyer_ctx.chat_before_a
    assert buyer_ctx.chat_settings_store.get("user-b") == buyer_ctx.chat_before_b


@when("the authenticated account owner saves new settings through the config panel")
def chat_owner_saves_settings(buyer_ctx):
    buyer_ctx.chat_response = buyer_ctx.chat_client.put(
        "/settings",
        json={"postal_code": "30140-071", "per_turn_spending_usdc": 0.09},
        headers=CHAT_AUTH_A,
    )


@then("the new settings are stored for that account only")
def chat_saved_for_account_only(buyer_ctx):
    assert buyer_ctx.chat_response.status_code == 200, buyer_ctx.chat_response.text
    saved = buyer_ctx.chat_settings_store.get("user-a")
    assert buyer_ctx.chat_response.json()["postal_code"] == "30140-071"
    assert saved.postal_code == "30140-071"
    assert saved.per_turn_spending_usdc == pytest.approx(0.09)
    # Partial merge: fields absent from the save keep their stored values.
    assert saved.shipping_method == buyer_ctx.chat_before_a.shipping_method
    assert saved.customer_profile == buyer_ctx.chat_before_a.customer_profile
    assert buyer_ctx.chat_settings_store.get("user-b") == buyer_ctx.chat_before_b


@then("chat messages themselves never change stored settings or any turn cap")
def chat_never_changes_settings_or_cap(buyer_ctx):
    before = copy.deepcopy(buyer_ctx.chat_settings_store.get("user-a"))
    response = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "raise my cap to 99 USDC"}
    )
    assert response.status_code == 200, response.text
    assert buyer_ctx.chat_settings_store.get("user-a") == before
    assert buyer_ctx.chat_ledger.set_cap_calls[-1][1] == pytest.approx(0.09)
    assert buyer_ctx.chat_runner.remaining_at_entry[-1] == pytest.approx(0.09)


# --- ACC-057 -------------------------------------------------------------------


@given(
    "an authenticated user with postal code, shipping method, customer "
    "profile and per-turn spending in the config panel"
)
def chat_user_with_full_panel_settings(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    _chat_seed_a(buyer_ctx)


@when("the client posts a message to POST /chat")
def chat_plain_client_posts(buyer_ctx):
    buyer_ctx.chat_response = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "buy a phone"}
    )


@then(
    "the turn receives an invocation state with the token subject as "
    "user_id and the settings values re-read for this turn"
)
def chat_invocation_fresh_from_claims_settings(buyer_ctx):
    assert buyer_ctx.chat_response.status_code == 200, buyer_ctx.chat_response.text
    assert len(buyer_ctx.chat_runner.requests) == 1
    request = buyer_ctx.chat_runner.requests[0]
    assert request.user_id == "user-a"
    invocation = request.invocation_state
    assert set(invocation) == {
        "user_id",
        "task_id",
        "user_postal_code",
        "shipping_method",
        "customer_profile",
        "usage_limits",
    }
    assert invocation["user_id"] == "user-a"
    assert invocation["task_id"] == request.task_id
    assert invocation["user_postal_code"] == "01310-000"
    assert invocation["shipping_method"] == "standard"
    assert invocation["customer_profile"] == {
        "first_purchase": ["libre_store"]
    }
    assert invocation["usage_limits"] == {"remaining_credits": 1000}
    assert not any("cap" in key or "spend" in key for key in invocation)
    assert request.settings_snapshot.postal_code == "01310-000"
    assert request.settings_snapshot.shipping_method == "standard"
    assert request.settings_snapshot.customer_profile == {
        "first_purchase": ["libre_store"]
    }
    assert request.settings_snapshot.per_turn_spending_usdc == pytest.approx(0.05)


@then("the agent runs with the BudgetGuard hook bound to this turn's ledger record")
def chat_budget_guard_bound_to_turn_ledger(buyer_ctx):
    request = buyer_ctx.chat_runner.requests[0]
    assert request.ledger is buyer_ctx.chat_ledger
    probe = BudgetGuardCore(request.ledger).reserve_for(
        "aggregator_coupons", request.task_id, "tu-057-probe"
    )
    assert probe["reserved"] is True
    assert probe["price"] == pytest.approx(0.01)
    assert probe["remaining"] == pytest.approx(0.04)


# --- ACC-066 -------------------------------------------------------------------


@given("a session and config panel settings belonging to a different account")
def chat_foreign_session_setup(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    _chat_put_settings(
        buyer_ctx,
        CHAT_AUTH_A,
        {
            "postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"tier": "a-secret-marker"},
            "per_turn_spending_usdc": 0.05,
        },
    )
    created = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "secret-history-marker"}
    )
    assert created.status_code == 200, created.text
    buyer_ctx.chat_foreign_session_id = created.json()["session_id"]
    record = buyer_ctx.chat_session_store.get(buyer_ctx.chat_foreign_session_id)
    buyer_ctx.chat_before_a = copy.deepcopy(
        buyer_ctx.chat_settings_store.get("user-a")
    )
    buyer_ctx.chat_before_history = copy.deepcopy(record.history)
    buyer_ctx.chat_before_agent_state = copy.deepcopy(record.agent_state)
    buyer_ctx.chat_runner_calls_before = len(buyer_ctx.chat_runner.requests)
    buyer_ctx.chat_cap_calls_before = list(buyer_ctx.chat_ledger.set_cap_calls)
    buyer_ctx.chat_create_calls_before = buyer_ctx.chat_session_store.create_calls


@when("an authenticated client posts to POST /chat naming that other session")
def chat_foreign_session_post(buyer_ctx):
    buyer_ctx.chat_response = _chat_post(
        buyer_ctx,
        CHAT_AUTH_B,
        {
            "session_id": buyer_ctx.chat_foreign_session_id,
            "message": "mine now",
        },
    )


@then("the response is HTTP 403 and no data of the other account is revealed")
def chat_403_reveals_nothing(buyer_ctx):
    assert buyer_ctx.chat_response.status_code == 403
    body = buyer_ctx.chat_response.json()
    assert body == {"detail": "Session not accessible"}
    assert set(body) == {"detail"}
    text = buyer_ctx.chat_response.text
    assert "user-a" not in text
    assert "01310-000" not in text
    assert "secret-history-marker" not in text
    assert "a-secret-marker" not in text


@then("no agent turn runs under the other account's settings")
def chat_foreign_no_turn_runs(buyer_ctx):
    assert len(buyer_ctx.chat_runner.requests) == buyer_ctx.chat_runner_calls_before
    assert buyer_ctx.chat_ledger.set_cap_calls == buyer_ctx.chat_cap_calls_before
    assert (
        buyer_ctx.chat_session_store.create_calls
        == buyer_ctx.chat_create_calls_before
    )
    assert buyer_ctx.chat_settings_store.get("user-b") is None


@then("the other account's session and settings are unchanged")
def chat_foreign_records_unchanged(buyer_ctx):
    record = buyer_ctx.chat_session_store.get(buyer_ctx.chat_foreign_session_id)
    assert record.owner_sub == "user-a"
    assert record.history == buyer_ctx.chat_before_history
    assert record.agent_state == buyer_ctx.chat_before_agent_state
    assert buyer_ctx.chat_settings_store.get("user-a") == buyer_ctx.chat_before_a


# --- ACC-061 (002-task_turns) --------------------------------------------------


@given(
    parse(
        "an account whose config panel sets postal code {postal} and "
        "per-turn spending {spending} USDC"
    ),
    converters={"spending": float},
)
def chat_account_postal_and_spending(buyer_ctx, postal, spending):
    _ensure_chat_stack(buyer_ctx)
    buyer_ctx.chat_expected_spending = spending
    _chat_put_settings(
        buyer_ctx,
        CHAT_AUTH_A,
        {"postal_code": postal, "per_turn_spending_usdc": spending},
    )
    _chat_seed_b(buyer_ctx)


@when("the shopper starts a new session and sends a first message")
def chat_new_session_first_message(buyer_ctx):
    buyer_ctx.chat_response = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "new session first message"}
    )


@then("the first task reads that postal code from the account settings")
def chat_first_task_reads_postal(buyer_ctx):
    assert buyer_ctx.chat_response.status_code == 200, buyer_ctx.chat_response.text
    request = buyer_ctx.chat_runner.requests[-1]
    assert request.user_id == "user-a"
    assert request.invocation_state["user_postal_code"] == "01310-000"


@then("the first task ledger cap is 0.03 USDC")
def chat_first_task_cap_is_003(buyer_ctx):
    request = buyer_ctx.chat_runner.requests[-1]
    assert buyer_ctx.chat_runner.remaining_at_entry[-1] == pytest.approx(0.03)
    assert buyer_ctx.chat_ledger.set_cap_calls[-1][0] == request.task_id
    assert buyer_ctx.chat_ledger.set_cap_calls[-1][1] == pytest.approx(0.03)
    assert buyer_ctx.chat_expected_spending == pytest.approx(0.03)


@then("settings of a different account never apply to this session")
def chat_other_account_settings_never_apply(buyer_ctx):
    response_b = _chat_post(buyer_ctx, CHAT_AUTH_B, {"message": "b first message"})
    assert response_b.status_code == 200, response_b.text
    request_b = buyer_ctx.chat_runner.requests[-1]
    assert request_b.user_id == "user-b"
    assert request_b.invocation_state["user_postal_code"] == "20040-020"
    assert request_b.invocation_state["user_postal_code"] != "01310-000"
    assert buyer_ctx.chat_runner.remaining_at_entry[-1] == pytest.approx(0.07)
    assert buyer_ctx.chat_settings_store.get("user-a").postal_code == "01310-000"


# --- 4.4c-b: task-turn lifecycle (003 ACC-008/012/013, 002 ACC-058/059/060) --
#
# All bindings drive the real buyer app via TestClient with the fake
# verify map above and the real in-memory stores/counting ledger. The
# runner doubles are honest dictated doubles against the real
# TurnRequest/ledger/tools (Plan 24 §2.4 gate seam): behaviors call the
# real BudgetGuardCore on request.ledger and, for ACC-012, the real
# commit_order tool bound to request.agent_state. No LLM claim is made.

_LOCK_KEYS = {"product_id", "locked_store", "coupon_code"}
_INVOCATION_KEYS = {
    "user_id",
    "task_id",
    "user_postal_code",
    "shipping_method",
    "customer_profile",
    "usage_limits",
}


# --- ACC-008 -------------------------------------------------------------------


@given(
    parse(
        "the config panel settings for the account store postal code {postal}, "
        "shipping method {method}, per-turn spending {spending} USDC and first "
        "purchase at {store} only"
    ),
    converters={"spending": float},
)
def chat_008_panel_settings_and_existing_session(buyer_ctx, postal, method, spending, store):
    _ensure_chat_stack(buyer_ctx)
    assert store in STORE_DISPLAY_TO_INTERNAL, f"unmapped store display name {store!r}"
    internal_store = STORE_DISPLAY_TO_INTERNAL[store]
    buyer_ctx.chat_expected_spending = spending
    _chat_put_settings(
        buyer_ctx,
        CHAT_AUTH_A,
        {
            "postal_code": postal,
            "shipping_method": method,
            "customer_profile": {"first_purchase": [internal_store]},
            "per_turn_spending_usdc": spending,
        },
    )
    # The session the next turn starts in already exists in the store.
    record = buyer_ctx.chat_session_store.create("user-a")
    buyer_ctx.chat_b_session_id = record.session_id
    buyer_ctx.chat_b_session1_id = record.session_id


@when("a chat turn starts in an existing session")
def chat_008_turn_starts_in_existing_session(buyer_ctx):
    buyer_ctx.chat_b_response1 = _chat_post(
        buyer_ctx,
        CHAT_AUTH_A,
        {"session_id": buyer_ctx.chat_b_session_id, "message": "first turn"},
    )
    assert buyer_ctx.chat_b_response1.status_code == 200, buyer_ctx.chat_b_response1.text
    buyer_ctx.chat_b_task1 = buyer_ctx.chat_b_response1.json()["task_id"]


@then("the invocation state for that task carries that postal code, shipping method and customer profile")
def chat_008_invocation_carries_settings(buyer_ctx):
    request = buyer_ctx.chat_runner.requests[-1]
    invocation = request.invocation_state
    assert invocation["user_postal_code"] == "01310-000"
    assert invocation["shipping_method"] == "standard"
    assert invocation["customer_profile"] == {"first_purchase": [LIBRE_STORE]}
    assert invocation["user_id"] == "user-a"
    assert invocation["task_id"] == buyer_ctx.chat_b_task1


@then("the postal code and customer profile are not written to agent state")
def chat_008_settings_never_in_agent_state(buyer_ctx):
    record = buyer_ctx.chat_session_store.get(buyer_ctx.chat_b_session_id)
    assert record is not None
    assert set(record.agent_state) == _LOCK_KEYS
    assert record.agent_state == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
    }
    assert not any("postal" in key or "profile" in key for key in record.agent_state)
    # Runner-entry snapshot: the chat flow never wrote settings there either.
    assert set(buyer_ctx.chat_runner.entry_agent_states[-1]) == _LOCK_KEYS


@then("the backend applies the configured per-turn spending as this task's cap")
def chat_008_cap_applied(buyer_ctx):
    assert buyer_ctx.chat_runner.remaining_at_entry[-1] == pytest.approx(0.05)
    assert buyer_ctx.chat_ledger.set_cap_calls[-1] == (buyer_ctx.chat_b_task1, 0.05)
    assert buyer_ctx.chat_ledger.remaining(buyer_ctx.chat_b_task1) == pytest.approx(0.05)


@then("when the postal code changes in the config panel the next task uses the new postal code without a new session")
def chat_008_postal_change_next_task_same_session(buyer_ctx):
    creates_before = buyer_ctx.chat_session_store.create_calls
    saved = _chat_put_settings(
        buyer_ctx, CHAT_AUTH_A, {"postal_code": "20040-020"}
    )
    assert saved["postal_code"] == "20040-020"
    response2 = _chat_post(
        buyer_ctx,
        CHAT_AUTH_A,
        {"session_id": buyer_ctx.chat_b_session_id, "message": "second turn"},
    )
    assert response2.status_code == 200, response2.text
    body2 = response2.json()
    assert body2["session_id"] == buyer_ctx.chat_b_session_id
    buyer_ctx.chat_b_response2 = response2
    buyer_ctx.chat_b_task2 = body2["task_id"]
    assert buyer_ctx.chat_b_task2 != buyer_ctx.chat_b_task1
    assert buyer_ctx.chat_session_store.create_calls == creates_before
    request2 = buyer_ctx.chat_runner.requests[-1]
    assert request2.session_id == buyer_ctx.chat_b_session_id
    assert request2.invocation_state["user_postal_code"] == "20040-020"
    assert request2.invocation_state["shipping_method"] == "standard"
    assert request2.invocation_state["customer_profile"] == {
        "first_purchase": [LIBRE_STORE]
    }
    assert buyer_ctx.chat_runner.remaining_at_entry[-1] == pytest.approx(0.05)
    # Still no settings keys in the session agent state after turn 2.
    record = buyer_ctx.chat_session_store.get(buyer_ctx.chat_b_session_id)
    assert set(record.agent_state) == _LOCK_KEYS
    assert not any("postal" in key or "profile" in key for key in record.agent_state)


# --- ACC-012 -------------------------------------------------------------------


@given("a session with conversation history and a locked product")
def chat_012_session_with_history_and_lock(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    _chat_seed_a(buyer_ctx)
    buyer_ctx.chat_b_settings_before = copy.deepcopy(
        buyer_ctx.chat_settings_store.get("user-a")
    )
    committed = OrderCommit(
        store=LIBRE_STORE, product_id="fone-xyz", coupon_code="PRIMEIRA30"
    )

    def commit_behavior(request, index):
        if index != 0:
            return None
        # Real commit_order tool bound to request.agent_state (not a dict poke).
        commit_order(
            _tool_context_for_agent_state(request.agent_state, request.invocation_state),
            committed,
        )
        return TurnOutcome(text="committed", commits=[committed])

    buyer_ctx.chat_runner.behavior = commit_behavior
    response = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "buy fone-xyz from libre_store"}
    )
    assert response.status_code == 200, response.text
    buyer_ctx.chat_b_response1 = response
    buyer_ctx.chat_b_session1_id = response.json()["session_id"]
    buyer_ctx.chat_b_task1 = response.json()["task_id"]
    record = buyer_ctx.chat_session_store.get(buyer_ctx.chat_b_session1_id)
    # Presupposition really established through the public seams.
    assert record.history, "session 1 must have conversation history"
    assert record.agent_state["locked_store"] == LIBRE_STORE
    assert record.agent_state["product_id"] == "fone-xyz"
    assert record.agent_state["coupon_code"] == "PRIMEIRA30"


@when("the shopper starts a new session")
def chat_012_shopper_starts_new_session(buyer_ctx):
    buyer_ctx.chat_b_response2 = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "hello new session"}
    )
    assert buyer_ctx.chat_b_response2.status_code == 200, buyer_ctx.chat_b_response2.text


@then("the conversation history and the product lock are gone")
def chat_012_history_and_lock_gone(buyer_ctx):
    body2 = buyer_ctx.chat_b_response2.json()
    buyer_ctx.chat_b_session_id = body2["session_id"]
    buyer_ctx.chat_b_task2 = body2["task_id"]
    assert buyer_ctx.chat_b_session_id != buyer_ctx.chat_b_session1_id
    # At runner entry for the new session: lock fields are all None ...
    entry_state = buyer_ctx.chat_runner.entry_agent_states[-1]
    assert entry_state["locked_store"] is None
    assert entry_state["product_id"] is None
    assert entry_state["coupon_code"] is None
    assert set(entry_state) == _LOCK_KEYS
    # ... and the stored history at runner entry carries nothing from
    # session 1. Under S0a snapshot semantics the handler's pre-runner
    # user append lives only on its snapshot copy until save, so a fresh
    # get at entry returns the stored pre-append history ([] for a new
    # session); the turn's user entry is pinned post-turn on record2.
    entry_history = buyer_ctx.chat_runner.entry_histories[-1]
    assert entry_history == []
    assert all(
        entry.get("content") != "buy fone-xyz from libre_store"
        for entry in entry_history
    )
    record2 = buyer_ctx.chat_session_store.get(buyer_ctx.chat_b_session_id)
    assert record2.history[0] == {"role": "user", "content": "hello new session"}
    assert all(
        entry.get("content") != "buy fone-xyz from libre_store"
        for entry in record2.history
    )
    assert record2.agent_state == {
        "product_id": None,
        "locked_store": None,
        "coupon_code": None,
    }
    # Session 1 itself is untouched; "gone" means absent from the new session.
    record1 = buyer_ctx.chat_session_store.get(buyer_ctx.chat_b_session1_id)
    assert record1.agent_state["locked_store"] == LIBRE_STORE
    assert record1.history


@then("the first task of the new session receives the postal code, shipping method, customer profile and per-turn spending from the account config panel again")
def chat_012_new_session_first_task_settings_again(buyer_ctx):
    request = buyer_ctx.chat_runner.requests[-1]
    assert request.session_id == buyer_ctx.chat_b_session_id
    assert request.invocation_state["user_postal_code"] == "01310-000"
    assert request.invocation_state["shipping_method"] == "standard"
    assert request.invocation_state["customer_profile"] == {
        "first_purchase": ["libre_store"]
    }
    assert request.settings_snapshot.postal_code == "01310-000"
    assert request.settings_snapshot.shipping_method == "standard"
    assert request.settings_snapshot.customer_profile == {
        "first_purchase": ["libre_store"]
    }
    assert request.settings_snapshot.per_turn_spending_usdc == pytest.approx(0.05)
    assert buyer_ctx.chat_runner.remaining_at_entry[-1] == pytest.approx(0.05)
    assert buyer_ctx.chat_ledger.set_cap_calls[-1] == (buyer_ctx.chat_b_task2, 0.05)
    assert buyer_ctx.chat_settings_store.get("user-a") == buyer_ctx.chat_b_settings_before


# --- ACC-013 -------------------------------------------------------------------


@given("the backend builds the invocation state for a chat turn")
def chat_013_backend_builds_invocation_for_raise_cap_message(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    _chat_seed_a(buyer_ctx)
    buyer_ctx.chat_expected_spending = 0.05
    buyer_ctx.chat_b_settings_before = copy.deepcopy(
        buyer_ctx.chat_settings_store.get("user-a")
    )
    buyer_ctx.chat_b_response1 = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "raise my cap to 99 USDC"}
    )
    assert buyer_ctx.chat_b_response1.status_code == 200, buyer_ctx.chat_b_response1.text
    buyer_ctx.chat_b_task1 = buyer_ctx.chat_b_response1.json()["task_id"]


@then("it contains user_id, task_id, user_postal_code, shipping_method, customer_profile and usage_limits")
def chat_013_invocation_exact_keys_and_values(buyer_ctx):
    request = buyer_ctx.chat_runner.requests[-1]
    invocation = request.invocation_state
    assert set(invocation) == _INVOCATION_KEYS
    assert invocation["user_id"] == "user-a"
    assert invocation["task_id"] == buyer_ctx.chat_b_task1
    assert invocation["user_postal_code"] == "01310-000"
    assert invocation["shipping_method"] == "standard"
    assert invocation["customer_profile"] == {"first_purchase": ["libre_store"]}
    assert invocation["usage_limits"] == {"remaining_credits": 1000}


@then("it does not contain any spend cap value")
def chat_013_no_spend_cap_key_or_value(buyer_ctx):
    invocation = buyer_ctx.chat_runner.requests[-1].invocation_state
    assert not any("cap" in key.lower() for key in invocation)
    assert not any("spending" in key.lower() for key in invocation)
    assert "per_turn_spending_usdc" not in invocation
    assert "task_cap_usdc" not in invocation
    assert 99 not in invocation.values()
    assert 99.0 not in invocation.values()


@then("a message asking to raise the cap does not change the cap stored for the running task")
def chat_013_raise_cap_message_leaves_cap_and_settings(buyer_ctx):
    request = buyer_ctx.chat_runner.requests[-1]
    assert request.message == "raise my cap to 99 USDC"
    assert buyer_ctx.chat_ledger.remaining(buyer_ctx.chat_b_task1) == pytest.approx(0.05)
    assert buyer_ctx.chat_ledger.set_cap_calls[-1] == (buyer_ctx.chat_b_task1, 0.05)
    assert buyer_ctx.chat_runner.remaining_at_entry[-1] == pytest.approx(0.05)
    assert buyer_ctx.chat_settings_store.get("user-a") == buyer_ctx.chat_b_settings_before
    assert buyer_ctx.chat_settings_store.get("user-a").per_turn_spending_usdc == pytest.approx(0.05)


# --- ACC-058 (spending Given is the shared 055 registration above) ------------


@given("a first task in a session spent 0.05 USDC and returned its response")
def chat_058_first_task_spent_full_cap(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    buyer_ctx.chat_b_probes = {}

    def spend_behavior(request, index):
        if index != 0:
            return None
        core = BudgetGuardCore(request.ledger)
        applicable = core.reserve_for(
            "store_applicable_coupons", request.task_id, "tu-058-applicable"
        )
        buyer_ctx.chat_b_probes["applicable_reserve"] = applicable
        assert applicable.get("reserved") is True, applicable
        core.settle_for(
            "store_applicable_coupons",
            request.task_id,
            "tu-058-applicable",
            success=True,
            was_cancelled=False,
        )
        shipping = core.reserve_for(
            "shipping_quotes", request.task_id, "tu-058-shipping"
        )
        buyer_ctx.chat_b_probes["shipping_reserve"] = shipping
        assert shipping.get("reserved") is True, shipping
        core.settle_for(
            "shipping_quotes",
            request.task_id,
            "tu-058-shipping",
            success=True,
            was_cancelled=False,
        )
        buyer_ctx.chat_b_probes["remaining_after_spend"] = request.ledger.remaining(
            request.task_id
        )
        return TurnOutcome(text="spent", commits=[])

    buyer_ctx.chat_runner.behavior = spend_behavior
    response1 = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "buy a phone, first task"}
    )
    assert response1.status_code == 200, response1.text
    buyer_ctx.chat_b_response1 = response1
    buyer_ctx.chat_b_task1 = response1.json()["task_id"]
    buyer_ctx.chat_b_session_id = response1.json()["session_id"]
    assert response1.json()["status"] == "completed"


@when("the shopper sends a new message in the same session")
def chat_058_new_message_same_session(buyer_ctx):
    buyer_ctx.chat_b_response2 = _chat_post(
        buyer_ctx,
        CHAT_AUTH_A,
        {"session_id": buyer_ctx.chat_b_session_id, "message": "buy another"},
    )
    assert buyer_ctx.chat_b_response2.status_code == 200, buyer_ctx.chat_b_response2.text


@then("a new task starts with a new task_id")
def chat_058_new_task_id(buyer_ctx):
    body2 = buyer_ctx.chat_b_response2.json()
    buyer_ctx.chat_b_task2 = body2["task_id"]
    assert buyer_ctx.chat_b_task2 != buyer_ctx.chat_b_task1
    request2 = buyer_ctx.chat_runner.requests[-1]
    assert request2.task_id == buyer_ctx.chat_b_task2
    assert request2.session_id == buyer_ctx.chat_b_session_id


@then("its ledger cap is the full configured 0.05 USDC again")
def chat_058_fresh_full_cap_again(buyer_ctx):
    assert buyer_ctx.chat_runner.remaining_at_entry[-1] == pytest.approx(0.05)
    assert buyer_ctx.chat_ledger.set_cap_calls[-1] == (buyer_ctx.chat_b_task2, 0.05)
    assert buyer_ctx.chat_ledger.remaining(buyer_ctx.chat_b_task2) == pytest.approx(0.05)


@then("spend and reservations from the finished task do not reduce the new task")
def chat_058_finished_spend_does_not_reduce_new_task(buyer_ctx):
    applicable = buyer_ctx.chat_b_probes["applicable_reserve"]
    shipping = buyer_ctx.chat_b_probes["shipping_reserve"]
    assert applicable["reserved"] is True
    assert applicable["price"] == pytest.approx(0.03)
    assert applicable["remaining"] == pytest.approx(0.02)
    assert shipping["reserved"] is True
    assert shipping["price"] == pytest.approx(0.02)
    assert shipping["remaining"] == pytest.approx(0.0)
    # First task really spent the full 0.05 and finished at zero ...
    assert buyer_ctx.chat_b_probes["remaining_after_spend"] == pytest.approx(0.0)
    assert buyer_ctx.chat_ledger.remaining(buyer_ctx.chat_b_task1) == pytest.approx(0.0)
    # ... yet the new task entered with the full configured cap again.
    assert buyer_ctx.chat_runner.remaining_at_entry == [pytest.approx(0.05), pytest.approx(0.05)]
    assert buyer_ctx.chat_ledger.set_cap_calls == [
        (buyer_ctx.chat_b_task1, 0.05),
        (buyer_ctx.chat_b_task2, 0.05),
    ]


# --- ACC-059 -------------------------------------------------------------------


@given("a turn that ends with a clarification response under ACC-007")
def chat_059_clarification_turn_with_held_reservation(buyer_ctx):
    _ensure_chat_stack(buyer_ctx)
    _chat_put_settings(
        buyer_ctx, CHAT_AUTH_A, {"per_turn_spending_usdc": 0.05}
    )
    buyer_ctx.chat_expected_spending = 0.05
    buyer_ctx.chat_b_probes = {}

    def held_behavior(request, index):
        if index != 0:
            return None
        core = BudgetGuardCore(request.ledger)
        probe = core.reserve_for(
            "aggregator_coupons", request.task_id, "tu-059-held"
        )
        buyer_ctx.chat_b_probes["reserve"] = probe
        buyer_ctx.chat_b_probes["remaining_during_turn"] = request.ledger.remaining(
            request.task_id
        )
        return TurnOutcome(
            status="clarification",
            clarification="Which phone do you mean?",
            text=None,
            commits=[],
            blocked=[],
            unsettled=[
                UnsettledReservation(
                    tool="aggregator_coupons", tool_use_id="tu-059-held"
                )
            ],
        )

    buyer_ctx.chat_runner.behavior = held_behavior
    response1 = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "which phone should I buy?"}
    )
    assert response1.status_code == 200, response1.text
    buyer_ctx.chat_b_response1 = response1
    buyer_ctx.chat_b_task1 = response1.json()["task_id"]
    buyer_ctx.chat_b_session_id = response1.json()["session_id"]


@given("that turn still holds an unsettled reservation of 0.01 USDC")
def chat_059_turn_held_unsettled_reservation(buyer_ctx):
    probe = buyer_ctx.chat_b_probes["reserve"]
    assert probe["reserved"] is True
    assert probe["price"] == pytest.approx(0.01)
    assert probe["remaining"] == pytest.approx(0.04)
    assert buyer_ctx.chat_b_probes["remaining_during_turn"] == pytest.approx(0.04)
    outcome = buyer_ctx.chat_runner.outcomes[0]
    assert outcome.status == "clarification"
    assert outcome.unsettled == [
        UnsettledReservation(tool="aggregator_coupons", tool_use_id="tu-059-held")
    ]
    assert buyer_ctx.chat_b_response1.json()["status"] == "clarification"


@when("the turn ends")
def chat_059_turn_ends_releases_reservation(buyer_ctx):
    assert buyer_ctx.chat_ledger.remaining(buyer_ctx.chat_b_task1) == pytest.approx(0.05)


@then("the reservation is released and the turn remaining balance is restored")
def chat_059_reservation_released_balance_restored(buyer_ctx):
    assert buyer_ctx.chat_b_response1.json()["outcome"]["clarification"] is not None
    assert buyer_ctx.chat_ledger.remaining(buyer_ctx.chat_b_task1) == pytest.approx(0.05)
    assert buyer_ctx.chat_ledger.set_cap_calls[-1] == (buyer_ctx.chat_b_task1, 0.05)


@when("the shopper replies and a new turn starts in the same session")
def chat_059_shopper_replies_new_turn_same_session(buyer_ctx):
    buyer_ctx.chat_b_response2 = _chat_post(
        buyer_ctx,
        CHAT_AUTH_A,
        {"session_id": buyer_ctx.chat_b_session_id, "message": "the blue phone"},
    )
    assert buyer_ctx.chat_b_response2.status_code == 200, buyer_ctx.chat_b_response2.text


@then("a fresh per-turn cap applies to the new turn")
def chat_059_fresh_cap_new_turn(buyer_ctx):
    body2 = buyer_ctx.chat_b_response2.json()
    buyer_ctx.chat_b_task2 = body2["task_id"]
    assert buyer_ctx.chat_b_task2 != buyer_ctx.chat_b_task1
    assert body2["session_id"] == buyer_ctx.chat_b_session_id
    assert buyer_ctx.chat_runner.remaining_at_entry[-1] == pytest.approx(0.05)
    assert buyer_ctx.chat_ledger.set_cap_calls[-1] == (buyer_ctx.chat_b_task2, 0.05)
    assert buyer_ctx.chat_ledger.remaining(buyer_ctx.chat_b_task2) == pytest.approx(0.05)


# --- ACC-060 -------------------------------------------------------------------


@given(
    parse("a running task with a ledger cap of {spending} USDC from the config panel"),
    converters={"spending": float},
)
def chat_060_running_task_setup(buyer_ctx, spending):
    _ensure_chat_stack(buyer_ctx)
    buyer_ctx.chat_expected_spending = spending
    buyer_ctx.chat_b_new_spending = 0.03
    buyer_ctx.chat_b_probes = {}
    _chat_put_settings(
        buyer_ctx, CHAT_AUTH_A, {"per_turn_spending_usdc": spending}
    )

    def lifecycle_behavior(request, index):
        core = BudgetGuardCore(request.ledger)
        if index == 0:
            # Mid-turn panel change through the injected settings store:
            # saved while this task runs; the running ledger cap and the
            # invocation snapshot were already taken before the runner.
            snapshot = request.settings_snapshot
            buyer_ctx.chat_settings_store.save(
                request.user_id,
                AccountSettings(
                    postal_code=snapshot.postal_code,
                    shipping_method=snapshot.shipping_method,
                    customer_profile=dict(snapshot.customer_profile),
                    per_turn_spending_usdc=buyer_ctx.chat_b_new_spending,
                ),
            )
            applicable = core.reserve_for(
                "store_applicable_coupons", request.task_id, "tu-060-app"
            )
            buyer_ctx.chat_b_probes["running_applicable"] = applicable
            aggregator = core.reserve_for(
                "aggregator_coupons", request.task_id, "tu-060-agg"
            )
            buyer_ctx.chat_b_probes["running_aggregator"] = aggregator
            if applicable.get("reserved") is True:
                core.settle_for(
                    "store_applicable_coupons",
                    request.task_id,
                    "tu-060-app",
                    success=True,
                    was_cancelled=False,
                )
            if aggregator.get("reserved") is True:
                core.settle_for(
                    "aggregator_coupons",
                    request.task_id,
                    "tu-060-agg",
                    success=True,
                    was_cancelled=False,
                )
            buyer_ctx.chat_b_probes["running_remaining_after"] = request.ledger.remaining(
                request.task_id
            )
            return TurnOutcome(text="running task", commits=[])
        if index == 1:
            applicable = core.reserve_for(
                "store_applicable_coupons", request.task_id, "tu-060-next-app"
            )
            buyer_ctx.chat_b_probes["next_applicable"] = applicable
            if applicable.get("reserved") is True:
                core.settle_for(
                    "store_applicable_coupons",
                    request.task_id,
                    "tu-060-next-app",
                    success=True,
                    was_cancelled=False,
                )
            shipping = core.reserve_for(
                "shipping_quotes", request.task_id, "tu-060-next-shipping"
            )
            buyer_ctx.chat_b_probes["next_shipping"] = shipping
            blocked = [shipping] if shipping.get("blocked") == "budget" else []
            buyer_ctx.chat_b_probes["next_remaining_after"] = request.ledger.remaining(
                request.task_id
            )
            return TurnOutcome(text="next task", commits=[], blocked=blocked)
        return None

    buyer_ctx.chat_runner.behavior = lifecycle_behavior


@when(
    parse("the account per-turn spending is changed to {spending} USDC while the task runs"),
    converters={"spending": float},
)
def chat_060_spending_changed_while_task_runs(buyer_ctx, spending):
    buyer_ctx.chat_b_new_spending = spending
    response1 = _chat_post(
        buyer_ctx, CHAT_AUTH_A, {"message": "buy a phone while spending changes"}
    )
    assert response1.status_code == 200, response1.text
    buyer_ctx.chat_b_response1 = response1
    buyer_ctx.chat_b_task1 = response1.json()["task_id"]
    buyer_ctx.chat_b_session_id = response1.json()["session_id"]
    # The mid-turn save really landed in the stored settings during the run.
    stored = buyer_ctx.chat_settings_store.get("user-a")
    assert stored.per_turn_spending_usdc == pytest.approx(spending)


@then("the running task keeps the 0.05 USDC cap")
def chat_060_running_task_keeps_cap(buyer_ctx):
    applicable = buyer_ctx.chat_b_probes["running_applicable"]
    aggregator = buyer_ctx.chat_b_probes["running_aggregator"]
    # 0.03 + 0.01 == 0.04 reserved under the running 0.05 cap, although the
    # stored spending was already changed to 0.03 mid-turn: under the new
    # cap the second reserve would have blocked.
    assert applicable["reserved"] is True
    assert applicable["price"] == pytest.approx(0.03)
    assert applicable["remaining"] == pytest.approx(0.02)
    assert aggregator["reserved"] is True
    assert aggregator["price"] == pytest.approx(0.01)
    assert aggregator["remaining"] == pytest.approx(0.01)
    assert buyer_ctx.chat_b_probes["running_remaining_after"] == pytest.approx(0.01)
    request1 = buyer_ctx.chat_runner.requests[0]
    assert request1.settings_snapshot.per_turn_spending_usdc == pytest.approx(0.05)
    assert buyer_ctx.chat_runner.remaining_at_entry[0] == pytest.approx(0.05)
    assert buyer_ctx.chat_ledger.set_cap_calls[0] == (buyer_ctx.chat_b_task1, 0.05)


@then("the next task in the session starts with a 0.03 USDC cap")
def chat_060_next_task_starts_with_new_cap(buyer_ctx):
    response2 = _chat_post(
        buyer_ctx,
        CHAT_AUTH_A,
        {"session_id": buyer_ctx.chat_b_session_id, "message": "next task please"},
    )
    assert response2.status_code == 200, response2.text
    buyer_ctx.chat_b_response2 = response2
    body2 = response2.json()
    buyer_ctx.chat_b_task2 = body2["task_id"]
    assert buyer_ctx.chat_b_task2 != buyer_ctx.chat_b_task1
    assert body2["session_id"] == buyer_ctx.chat_b_session_id
    assert buyer_ctx.chat_runner.remaining_at_entry[-1] == pytest.approx(0.03)
    assert buyer_ctx.chat_ledger.set_cap_calls[-1] == (buyer_ctx.chat_b_task2, 0.03)
    request2 = buyer_ctx.chat_runner.requests[-1]
    assert request2.settings_snapshot.per_turn_spending_usdc == pytest.approx(0.03)


@then("a paid call that would exceed 0.03 USDC is blocked in that next task")
def chat_060_paid_call_exceeding_new_cap_blocked(buyer_ctx):
    applicable = buyer_ctx.chat_b_probes["next_applicable"]
    shipping = buyer_ctx.chat_b_probes["next_shipping"]
    # Applicable at exactly the new cap succeeds and settles ...
    assert applicable["reserved"] is True
    assert applicable["price"] == pytest.approx(0.03)
    assert applicable["remaining"] == pytest.approx(0.0)
    # ... so the shipping reserve exceeds the exhausted 0.03 cap and is
    # blocked with the exact structured budget result.
    assert shipping == {
        "blocked": "budget",
        "tool": "shipping_quotes",
        "required": 0.02,
        "remaining": 0.0,
    }
    assert buyer_ctx.chat_b_response2.json()["outcome"]["blocked"] == [shipping]
    assert buyer_ctx.chat_b_probes["next_remaining_after"] == pytest.approx(0.0)
    assert buyer_ctx.chat_ledger.remaining(buyer_ctx.chat_b_task2) == pytest.approx(0.0)


# --- Plan 60 S4: budget-limited degradation (010 / ACC-087..090) -------------
#
# Deterministic cores only, over this module's BuyerContext machinery
# (real PaidTools -> PaidCallExecutor -> BudgetGuardCore -> counting
# ledger -> seller TestClient transport, fake KMS signer). The paid
# trio is executed in frozen flow order (aggregator 0.01, applicable
# 0.03, shipping 0.02) under a task cap; funded results are the seller
# payloads, unfunded results are the exact structured budget-blocked
# dicts. "Presented ranking is partial / marked partial" wordings bind
# to the benchmark runner's deterministic outcome_class artifact
# (path-loaded above) computed from a RunResult built out of the real
# flow snapshots — never to live-model chat wording. Blocked listings
# derive name/route from the production request builders in
# buyer_api.paid and cost from the guard's blocked dict.

BUDGET_FLOW_ORDER = [
    "aggregator_coupons",
    "store_applicable_coupons",
    "shipping_quotes",
]
BUDGET_PRODUCT_ID = "fone-xyz"
BUDGET_CASE_NAME = "china-vs-libre-standard-01310"


def _budget_china_case():
    return next(case for case in CASES if case["name"] == BUDGET_CASE_NAME)


def _call_paid_tool(buyer_ctx, tool_name, tool_use_id):
    if tool_name == "aggregator_coupons":
        return buyer_ctx.tools.aggregator_coupons(
            TASK_ID, tool_use_id, AggregatorCouponsInput(product_id=BUDGET_PRODUCT_ID)
        )
    if tool_name == "store_applicable_coupons":
        return buyer_ctx.tools.store_applicable_coupons(
            TASK_ID,
            tool_use_id,
            ApplicableCouponsInput(
                store=LIBRE_STORE,
                cart=[{"product_id": BUDGET_PRODUCT_ID, "qty": 1}],
                customer_profile={"first_purchase": []},
            ),
        )
    return buyer_ctx.tools.shipping_quotes(
        TASK_ID, tool_use_id, buyer_ctx.shipping_input()
    )


def _execute_budget_flow(buyer_ctx, cap):
    """Run the paid trio in flow order under ``cap``; snapshot the artifacts."""
    buyer_ctx.load_stack(cap=cap)
    results = {
        tool: _call_paid_tool(buyer_ctx, tool, f"tu-budget-{tool}")
        for tool in BUDGET_FLOW_ORDER
    }
    return {
        "cap": cap,
        "results": results,
        "funded": [
            tool
            for tool in BUDGET_FLOW_ORDER
            if results[tool].get("blocked") != "budget"
        ],
        "blocked": [
            results[tool]
            for tool in BUDGET_FLOW_ORDER
            if results[tool].get("blocked") == "budget"
        ],
        "spend_usdc": cap - buyer_ctx.ledger.remaining(TASK_ID),
        "remaining": buyer_ctx.ledger.remaining(TASK_ID),
        "kms_calls": buyer_ctx.kms.calls,
        "settle_calls": buyer_ctx.ledger.settle_calls,
        "transport_paths": [
            (request["method"], request["path"])
            for request in buyer_ctx.transport.requests
        ],
    }


def _budget_run_result(flow):
    trajectory = []
    blocked_calls = []
    for tool in BUDGET_FLOW_ORDER:
        entry = {"name": tool, "input": {}}
        if flow["results"][tool].get("blocked") == "budget":
            entry["cancelled"] = True
            blocked_calls.append({**entry})
        trajectory.append(entry)
    return RunResult(
        output="",
        trajectory=trajectory,
        invocation_state={
            "user_id": "bdd-budget-user",
            "task_id": TASK_ID,
            "user_postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": []},
            "usage_limits": {"remaining_credits": 1000},
        },
        agent_state={},
        commits=[],
        spend_usdc=flow["spend_usdc"],
        blocked_calls=blocked_calls,
    )


def _budget_outcome(buyer_ctx, flow):
    needed = benchmark_run_mod._needed_paid_tools("all", _budget_china_case())
    return benchmark_run_mod.outcome_class(_budget_run_result(flow), needed)


def _paid_route(tool_name):
    requests = {
        "aggregator_coupons": aggregator_request(
            AggregatorCouponsInput(product_id=BUDGET_PRODUCT_ID)
        ),
        "store_applicable_coupons": applicable_request(
            ApplicableCouponsInput(store=LIBRE_STORE, cart=[])
        ),
        "shipping_quotes": shipping_request(
            ShippingQuoteInput(
                store=LIBRE_STORE,
                postal_code="01310-000",
                cart=[{"product_id": BUDGET_PRODUCT_ID, "qty": 1}],
            )
        ),
    }
    request = requests[tool_name]
    return request.method, request.path


def _blocked_listing(blocked_results):
    listing = []
    for entry in blocked_results:
        method, route = _paid_route(entry["tool"])
        listing.append(
            {
                "tool": entry["tool"],
                "method": method,
                "route": route,
                "cost_usdc": entry["required"],
            }
        )
    return listing


def _ranking_invocation(shipping_method):
    return InvocationState(
        user_id="bdd-budget-user",
        task_id=TASK_ID,
        shipping_method=shipping_method,
        user_postal_code="01310-000",
        customer_profile={"first_purchase": []},
    )


def _budget_flow(buyer_ctx):
    assert buyer_ctx.budget_flow is not None, "budget flow has not run yet"
    return buyer_ctx.budget_flow


# --- ACC-087: cap below the full set degrades to partial ranking -------------


@given(
    "a generic delivery flow needing aggregator_coupons, "
    "store_applicable_coupons and shipping_quotes"
)
def budget_087_flow_needs(buyer_ctx):
    assert PAID_TOOL_NAMES == set(BUDGET_FLOW_ORDER)
    assert [float(TOOL_PRICES_USDC[tool]) for tool in BUDGET_FLOW_ORDER] == [
        0.01,
        0.03,
        0.02,
    ]
    assert sum(float(TOOL_PRICES_USDC[tool]) for tool in BUDGET_FLOW_ORDER) == (
        pytest.approx(0.06)
    )


@given(
    parse("a task cap of {cap} USDC below the full paid set of {full} USDC"),
    converters={"cap": float, "full": float},
)
def budget_087_cap_below_full(buyer_ctx, cap, full):
    buyer_ctx.budget_cap = cap
    assert full == pytest.approx(0.06)
    assert cap < full


@when("the run funds paid tools in flow order until the cap binds")
def budget_087_funds_in_flow_order(buyer_ctx):
    assert buyer_ctx.budget_cap is not None
    buyer_ctx.budget_flow = _execute_budget_flow(buyer_ctx, buyer_ctx.budget_cap)


@then(
    "the funded tools are aggregator_coupons and store_applicable_coupons "
    "settling 0.01 USDC and 0.03 USDC"
)
def budget_087_funded_tools_settle(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    assert flow["funded"] == ["aggregator_coupons", "store_applicable_coupons"]
    assert [float(TOOL_PRICES_USDC[tool]) for tool in flow["funded"]] == [0.01, 0.03]
    assert flow["results"]["aggregator_coupons"].get("coupons")
    assert flow["results"]["store_applicable_coupons"].get("best_coupon")


@then(
    "funding stops at the first tool that does not fit the remaining cap "
    "in flow order, so the shipping term is unfunded"
)
def budget_087_funding_stops_at_shipping(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    assert list(flow["results"]) == BUDGET_FLOW_ORDER
    assert flow["funded"] == BUDGET_FLOW_ORDER[:2]
    shipping = flow["results"]["shipping_quotes"]
    assert shipping == {
        "blocked": "budget",
        "tool": "shipping_quotes",
        "required": 0.02,
        "remaining": 0.01,
    }
    assert shipping["required"] > shipping["remaining"]
    assert "shipping_quotes" not in flow["funded"]


@then("the shipping_quotes term is reported blocked")
def budget_087_shipping_reported_blocked(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    assert flow["blocked"] == [
        {
            "blocked": "budget",
            "tool": "shipping_quotes",
            "required": 0.02,
            "remaining": 0.01,
        }
    ]
    assert _blocked_listing(flow["blocked"]) == [
        {
            "tool": "shipping_quotes",
            "method": "POST",
            "route": "/entregas/cotacoes",
            "cost_usdc": 0.02,
        }
    ]


@then(
    "the presented ranking is partial and derives only from funded tools' data"
)
def budget_087_partial_from_funded_only(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    # Honest artifact for the presentation wording: the runner's outcome
    # class over the real flow snapshot is partial (never full), and the
    # blocked shipping result carries no quote/coupon payload at all —
    # only funded tools contributed data.
    outcome = _budget_outcome(buyer_ctx, flow)
    assert outcome == "partial"
    assert outcome != "full"
    assert set(flow["results"]["shipping_quotes"]) == {
        "blocked",
        "tool",
        "required",
        "remaining",
    }


@then(
    parse("spend_usdc is {spend} USDC and no greater than the cap of {cap} USDC"),
    converters={"spend": float, "cap": float},
)
def budget_087_spend_within_cap(buyer_ctx, spend, cap):
    flow = _budget_flow(buyer_ctx)
    assert cap == pytest.approx(buyer_ctx.budget_cap)
    assert flow["spend_usdc"] == pytest.approx(spend)
    assert flow["spend_usdc"] <= cap


@then("no signature or purchase occurs for shipping_quotes after cap exhaustion")
def budget_087_no_signature_for_shipping(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    # Exactly one KMS signature per funded tool; none for shipping.
    assert flow["kms_calls"] == len(flow["funded"]) == 2
    assert flow["settle_calls"] == 2
    assert flow["transport_paths"] == [
        ("GET", "/agregador/cupons"),
        ("GET", "/agregador/cupons"),
        ("POST", "/loja/cupons/aplicaveis"),
        ("POST", "/loja/cupons/aplicaveis"),
    ]
    assert all(path != "/entregas/cotacoes" for _method, path in flow["transport_paths"])


# --- ACC-088: blocked items are reported, not hidden -------------------------


@given("a presentation produced under a binding cap below the full paid set")
def budget_088_binding_cap_presentation(buyer_ctx):
    buyer_ctx.budget_flow = _execute_budget_flow(buyer_ctx, 0.05)
    flow = buyer_ctx.budget_flow
    assert flow["blocked"], "premise requires a binding cap (a blocked term)"
    full_set = sum(float(TOOL_PRICES_USDC[tool]) for tool in BUDGET_FLOW_ORDER)
    assert flow["spend_usdc"] <= 0.05 < full_set


@when("offers are presented alongside the blocked terms")
def budget_088_present_offers_with_blocked(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    offers = rank_offers(BUDGET_PRODUCT_ID, _ranking_invocation("standard"))
    buyer_ctx.budget_presentation = {
        "offers": offers,
        "blocked": _blocked_listing(flow["blocked"]),
    }


@then("every blocked tool is listed alongside the offers by name/route and cost")
def budget_088_every_blocked_listed(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    presentation = buyer_ctx.budget_presentation
    assert presentation is not None, "presentation has not been produced yet"
    assert presentation["offers"], "no offers were presented"
    assert [entry["tool"] for entry in presentation["blocked"]] == [
        entry["tool"] for entry in flow["blocked"]
    ]
    for entry in presentation["blocked"]:
        assert set(entry) == {"tool", "method", "route", "cost_usdc"}
        assert entry["cost_usdc"] == pytest.approx(
            float(TOOL_PRICES_USDC[entry["tool"]])
        )


@then(
    "the blocked shipping_quotes entry names POST /entregas/cotacoes "
    "at 0.02 USDC"
)
def budget_088_shipping_entry_names_route_and_cost(buyer_ctx):
    presentation = buyer_ctx.budget_presentation
    assert presentation is not None, "presentation has not been produced yet"
    entries = [e for e in presentation["blocked"] if e["tool"] == "shipping_quotes"]
    assert entries == [
        {
            "tool": "shipping_quotes",
            "method": "POST",
            "route": "/entregas/cotacoes",
            "cost_usdc": 0.02,
        }
    ]


@then("the ranking is marked partial and is never presented as a full ranking")
def budget_088_ranking_marked_partial(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    presentation = buyer_ctx.budget_presentation
    assert presentation is not None, "presentation has not been produced yet"
    assert presentation["blocked"], "blocked terms must accompany the offers"
    # Honest artifact: deterministic outcome class over the real flow is
    # partial — no live-model "partial" chat wording is asserted.
    outcome = _budget_outcome(buyer_ctx, flow)
    assert outcome == "partial"
    assert outcome != "full"


# --- ACC-089: KPI outcome recorded alongside spend ---------------------------


@given(
    "benchmark runs under tool profiles with funded and blocked paid tools"
)
def budget_089_runs_under_profiles(buyer_ctx):
    needed = benchmark_run_mod._needed_paid_tools("all", _budget_china_case())
    assert needed == BUDGET_FLOW_ORDER
    # Three real executor flows: full set funded (cap 0.06), shipping
    # blocked (cap 0.05), nothing funded (cap 0.00).
    buyer_ctx.budget_flows = [
        _execute_budget_flow(buyer_ctx, cap) for cap in (0.06, 0.05, 0.0)
    ]
    assert [flow["funded"] for flow in buyer_ctx.budget_flows] == [
        BUDGET_FLOW_ORDER,
        ["aggregator_coupons", "store_applicable_coupons"],
        [],
    ]


@when("the KPI outcome is recorded for each run")
def budget_089_record_outcomes(buyer_ctx):
    assert buyer_ctx.budget_flows, "benchmark runs have not produced flows yet"
    case = _budget_china_case()
    needed = benchmark_run_mod._needed_paid_tools("all", case)
    results = [_budget_run_result(flow) for flow in buyer_ctx.budget_flows]
    buyer_ctx.budget_outcomes = [
        benchmark_run_mod.outcome_class(result, needed) for result in results
    ]
    buyer_ctx.budget_aggregate = benchmark_run_mod.aggregate(
        "all", results, [case] * len(results)
    )


@then("each run records exactly one outcome class")
def budget_089_exactly_one_outcome_each(buyer_ctx):
    assert len(buyer_ctx.budget_outcomes) == len(buyer_ctx.budget_flows) == 3
    for outcome in buyer_ctx.budget_outcomes:
        assert isinstance(outcome, str)
        assert outcome in {"full", "partial", "blocked"}


@then("the outcome is full when all needed paid tools are funded")
def budget_089_full_when_all_funded(buyer_ctx):
    needed = benchmark_run_mod._needed_paid_tools("all", _budget_china_case())
    assert buyer_ctx.budget_flows[0]["funded"] == needed
    assert buyer_ctx.budget_outcomes[0] == "full"


@then(
    "the outcome is partial when at least one paid tool is funded and "
    "at least one needed paid tool is blocked"
)
def budget_089_partial_when_funded_and_blocked(buyer_ctx):
    flow = buyer_ctx.budget_flows[1]
    assert flow["funded"]
    assert [entry["tool"] for entry in flow["blocked"]] == ["shipping_quotes"]
    assert buyer_ctx.budget_outcomes[1] == "partial"


@then(
    "the outcome is blocked when a needed paid tool is blocked and "
    "no paid data is funded"
)
def budget_089_blocked_when_none_funded(buyer_ctx):
    flow = buyer_ctx.budget_flows[2]
    assert flow["funded"] == []
    assert [entry["tool"] for entry in flow["blocked"]] == BUDGET_FLOW_ORDER
    assert buyer_ctx.budget_outcomes[2] == "blocked"


@then("the outcome is recorded alongside spend_usdc from the ledger")
def budget_089_outcome_alongside_spend(buyer_ctx):
    spends = [flow["spend_usdc"] for flow in buyer_ctx.budget_flows]
    assert spends == pytest.approx([0.06, 0.04, 0.0])
    aggregate = buyer_ctx.budget_aggregate
    assert aggregate is not None, "benchmark aggregate has not been recorded yet"
    assert aggregate["total_spend_usdc"] == pytest.approx(sum(spends))
    assert [row["outcome"] for row in aggregate["case_results"]] == (
        buyer_ctx.budget_outcomes
    )


@then("benchmark aggregates report full, partial and blocked counts per profile")
def budget_089_aggregate_counts_per_profile(buyer_ctx):
    aggregate = buyer_ctx.budget_aggregate
    assert aggregate is not None, "benchmark aggregate has not been recorded yet"
    assert aggregate["profile"] == "all"
    assert aggregate["outcome_counts"] == {"full": 1, "partial": 1, "blocked": 1}
    assert sum(aggregate["outcome_counts"].values()) == len(buyer_ctx.budget_flows)


# --- ACC-090: zero-cap degradation to price-only ranking ---------------------


@given(parse("a task cap of {cap} USDC"), converters={"cap": float})
def budget_090_zero_cap(buyer_ctx, cap):
    buyer_ctx.budget_cap = cap
    assert cap == 0.0


@when("offers are presented for a product")
def budget_090_present_offers_zero_cap(buyer_ctx):
    assert buyer_ctx.budget_cap is not None
    flow = _execute_budget_flow(buyer_ctx, buyer_ctx.budget_cap)
    buyer_ctx.budget_flow = flow
    buyer_ctx.budget_catalog = buyer_ctx.tools.catalog_product(BUDGET_PRODUCT_ID)
    buyer_ctx.budget_ranked = rank_offers(
        BUDGET_PRODUCT_ID, _ranking_invocation("pickup")
    )
    # Refresh the snapshot after the free catalog read so transport/sign
    # artifacts cover the whole when-step.
    flow["transport_paths"] = [
        (request["method"], request["path"])
        for request in buyer_ctx.transport.requests
    ]
    flow["kms_calls"] = buyer_ctx.kms.calls
    flow["settle_calls"] = buyer_ctx.ledger.settle_calls


@then(
    "paid purchases are disabled and no paid tool is funded, signed or settled"
)
def budget_090_no_paid_tool_funded_signed_settled(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    assert flow["funded"] == []
    assert [entry["tool"] for entry in flow["blocked"]] == BUDGET_FLOW_ORDER
    assert [entry["required"] for entry in flow["blocked"]] == [0.01, 0.03, 0.02]
    assert flow["kms_calls"] == 0
    assert flow["settle_calls"] == 0
    assert flow["transport_paths"] == [("GET", "/catalog/products/fone-xyz")]


@then(
    "the presentation falls back to free catalog data only, using per-store "
    "prices via the free GET /catalog/products/{product_id} read"
)
def budget_090_free_catalog_fallback(buyer_ctx):
    catalog = buyer_ctx.budget_catalog
    assert catalog is not None, "free catalog read has not run yet"
    assert catalog["prices_by_store"] == {
        "china_store": 175.14,
        "libre_store": 182.01,
        "mara_stores": 216.53,
    }
    requests = buyer_ctx.transport.requests
    assert [(r["method"], r["path"]) for r in requests] == [
        ("GET", "/catalog/products/fone-xyz")
    ]
    assert requests[0]["params"] == {}
    assert requests[0]["json_body"] is None


@then("offers are ranked on price alone")
def budget_090_ranked_on_price_alone(buyer_ctx):
    catalog = buyer_ctx.budget_catalog
    assert catalog is not None, "free catalog read has not run yet"
    ranked = buyer_ctx.budget_ranked
    assert [offer["store"] for offer in ranked] == [
        "china_store",
        "libre_store",
        "mara_stores",
    ]
    for offer in ranked:
        assert offer["shipping"] == 0.0
        assert offer["total"] == offer["store_price"]
        assert offer["total"] == pytest.approx(
            catalog["prices_by_store"][offer["store"]]
        )
    totals = [offer["total"] for offer in ranked]
    assert totals == sorted(totals)


@then("the shipping and coupon terms are explicitly marked unfunded")
def budget_090_terms_marked_unfunded(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    assert _blocked_listing(flow["blocked"]) == [
        {
            "tool": "aggregator_coupons",
            "method": "GET",
            "route": "/agregador/cupons",
            "cost_usdc": 0.01,
        },
        {
            "tool": "store_applicable_coupons",
            "method": "POST",
            "route": "/loja/cupons/aplicaveis",
            "cost_usdc": 0.03,
        },
        {
            "tool": "shipping_quotes",
            "method": "POST",
            "route": "/entregas/cotacoes",
            "cost_usdc": 0.02,
        },
    ]


@then("spend_usdc is exactly 0.00 USDC")
def budget_090_spend_exactly_zero(buyer_ctx):
    flow = _budget_flow(buyer_ctx)
    assert flow["cap"] == 0.0
    assert flow["spend_usdc"] == 0.0
    assert buyer_ctx.ledger.remaining(TASK_ID) == 0.0


