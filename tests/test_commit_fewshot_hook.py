"""Plan 77 §16: few-shot commit transcript + shipping commit-reminder hook.

Prompt pins (few-shot present, PT law last), strands-free core pins for
the once-per-invocation reminder, and real-agent probes through
``build_agent`` with a capturing scripted model: a buy-intent script
(catalog -> applicable -> shipping -> commit_offer with the winner the
in-process stack returns) asserting the state trio and that the
reminder text is visible in the messages of the step that commits.
Scripted models prove plumbing/visibility only — live seq3/seq9 is the
coordinator's post-deploy witness for live model choice.
"""

import json
from types import SimpleNamespace

from strands.models.model import Model
from test_buyer_hardening import TASK_ID, CountingLedger, make_stack

from buyer_api.agent import build_agent, invocation_state_for
from buyer_api.hooks import COMMIT_REMINDER, BudgetGuardCore, create_budget_guard
from buyer_api.progress import PROGRESS_COPY
from buyer_api.tools import (
    PaidTools,
    clear_product_lock,
    commit_offer,
    get_checkout_context,
)
from shared_python.prompts import SYSTEM_PROMPT

PT_LINE = "- Always answer the user in Portuguese, never in English."


def _normalized() -> str:
    return " ".join(SYSTEM_PROMPT.split())


# --- prompt pins ------------------------------------------------------------


def test_fewshot_block_present_before_pt_and_pt_last():
    normalized = _normalized()
    for needle in [
        "Worked best-offer example (shape only — never copy its values; use your own tool results):",
        'User: "procuro a melhor oferta do fone-xyz na libre_store usando o cupom PRIMEIRA30"',
        'Assistant: product_catalog(product_id="fone-xyz", store="libre_store")',
        "libre_store price from the tool result.",
        'Assistant: store_applicable_coupons(store="libre_store", cart=[{"product_id": "fone-xyz", "qty": 1}]) -> best coupon PRIMEIRA30.',
        'Assistant: shipping_quotes(store="libre_store", postal_code="<CEP>", cart=[{"product_id": "fone-xyz", "qty": 1}]) -> shipping cost.',
        'Assistant: commit_offer(commit={"store": "libre_store", "product_id": "fone-xyz", "coupon_code": "PRIMEIRA30"}) BEFORE any text.',
        "Assistant: final summary sentence in Portuguese.",
    ]:
        assert needle in normalized, needle
    assert SYSTEM_PROMPT.count(PT_LINE) == 1
    non_empty = [line for line in SYSTEM_PROMPT.splitlines() if line.strip()]
    assert non_empty[-1] == PT_LINE


def test_fewshot_block_is_penultimate_and_at_most_twelve_lines():
    lines = SYSTEM_PROMPT.splitlines()
    start = next(i for i, line in enumerate(lines) if "Worked best-offer example" in line)
    pt_index = lines.index(PT_LINE)
    block = [line for line in lines[start:pt_index] if line.strip()]
    assert 0 < len(block) <= 12
    assert "Final step on offer-seeking turns" in "\n".join(lines[:start])
    assert "never call aggregator_coupons on that path" in _normalized()


def test_z_close_without_coupon_rule_pinned():
    normalized = _normalized()
    assert (
        "- Sem cupom confirmado (incl. quando ferramentas pagas estão "
        "indisponíveis/bloqueadas): feche com coupon_code null na loja de "
        "menor preço de catálogo. Nunca termine uma intenção de oferta só "
        "com a tabela: fechar sem cupom é obrigatório, omitir o fechamento "
        "é o erro."
    ) in normalized
    assert "Z-style (no paid tools)" in normalized
    assert '"coupon_code": null' in normalized
    assert (
        'commit_offer(commit={"store": "<menor preço>", "product_id": "fone-xyz", '
        '"coupon_code": null}) BEFORE any text.'
    ) in normalized


def _model_facing_surfaces() -> dict[str, str]:
    """Explicit model-facing strings for the offer-framing grep-zero pin."""

    class _State:
        def __init__(self):
            self.data = {}

        def set(self, key, value):
            self.data[key] = value

    ctx = SimpleNamespace(agent=SimpleNamespace(state=_State()))
    return_string = commit_offer(
        ctx,
        {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": "PRIMEIRA30"},
    )
    stack = make_stack()
    pickup_ctx = SimpleNamespace(
        invocation_state={"task_id": TASK_ID, "shipping_method": "pickup"},
        tool_use={"toolUseId": "tu-grepzero"},
    )
    pickup = stack.tools.model_tools()["shipping_quotes"](
        tool_context=pickup_ctx,
        store="libre_store",
        postal_code="01310-000",
        cart=[{"product_id": "fone-xyz", "qty": 1}],
    )
    wrappers = stack.tools.model_tools()
    surfaces = {
        "SYSTEM_PROMPT": SYSTEM_PROMPT,
        "get_checkout_context.__doc__": get_checkout_context.__doc__ or "",
        "commit_offer.__doc__": commit_offer.__doc__ or "",
        "clear_product_lock.__doc__": clear_product_lock.__doc__ or "",
        "commit_offer return": return_string,
        "pickup guidance": str(pickup.get("guidance", "")),
        "COMMIT_REMINDER": COMMIT_REMINDER,
    }
    for name, wrapper in wrappers.items():
        surfaces[f"{name} wrapper.__doc__"] = getattr(wrapper, "__doc__", "") or ""
    for tool_name, phases in PROGRESS_COPY.items():
        for phase, copy in phases.items():
            surfaces[f"PROGRESS_COPY[{tool_name}][{phase}]"] = copy
    assert isinstance(stack.tools, PaidTools)
    return surfaces


def test_model_facing_strings_have_no_purchase_framing():
    forbidden = [
        "shopping assistant",
        "buy intent",
        "buy-intent",
        "wants to buy",
        "Committed order",
        "contexto de compra",
        "quero comprar",
        "commit_" + "order",
        "intenção de compra",
    ]
    for surface_name, text in _model_facing_surfaces().items():
        lowered = text.lower()
        for phrase in forbidden:
            assert phrase.lower() not in lowered, (surface_name, phrase)


def test_fewshot_commit_before_summary_and_no_confirmation_question():
    commit_index = SYSTEM_PROMPT.index("Assistant: commit_offer(")
    summary_index = SYSTEM_PROMPT.index(
        "Assistant: final summary sentence in Portuguese."
    )
    assert commit_index < summary_index
    assert "commit_offer" in SYSTEM_PROMPT
    assert "quer comprar" not in SYSTEM_PROMPT
    assert "deseja prosseguir" not in SYSTEM_PROMPT
    assert "NEVER" in SYSTEM_PROMPT and "confirmation question" in SYSTEM_PROMPT


# --- core pins --------------------------------------------------------------


def _core() -> BudgetGuardCore:
    return BudgetGuardCore(object())


def test_commit_reminder_due_once_for_successful_shipping():
    core = _core()
    assert core._commit_reminder_sent is False
    assert core.commit_reminder_due("shipping_quotes", None, 0.25) is True
    assert core._commit_reminder_sent is True
    assert core.commit_reminder_due("shipping_quotes", None, 0.25) is False
    assert core.commit_reminder_due("shipping_quotes", None, 0.25) is False


def test_commit_reminder_never_due_for_other_tools():
    core = _core()
    for tool_name in ("aggregator_coupons", "store_applicable_coupons", "product_catalog", "commit_offer"):
        assert core.commit_reminder_due(tool_name, None, 0.25) is False
    assert core.commit_reminder_due("shipping_quotes", None, 0.25) is True


def test_commit_reminder_not_consumed_by_exception_or_cancel():
    core = _core()
    assert core.commit_reminder_due("shipping_quotes", RuntimeError("boom"), 0.25) is False
    assert core.commit_reminder_due("shipping_quotes", None, None) is False
    assert core.commit_reminder_due("shipping_quotes", None, 0.25) is True


def test_commit_reminder_zero_duration_is_a_completed_call():
    core = _core()
    assert core.commit_reminder_due("shipping_quotes", None, 0.0) is True


def test_commit_reminder_reset_rearms_once_per_invocation():
    core = _core()
    assert core.commit_reminder_due("shipping_quotes", None, 0.25) is True
    core.reset_commit_reminder()
    assert core._commit_reminder_sent is False
    assert core.commit_reminder_due("shipping_quotes", None, 0.25) is True
    assert core.commit_reminder_due("shipping_quotes", None, 0.25) is False
    core.reset_commit_reminder()
    core.reset_commit_reminder()
    assert core.commit_reminder_due("shipping_quotes", None, 0.25) is True


# --- adapter pins -----------------------------------------------------------


def _guard_event(tool_use_id="tu-g1", **overrides):
    event = SimpleNamespace(
        tool_use={"name": "shipping_quotes", "toolUseId": tool_use_id},
        invocation_state={"task_id": TASK_ID},
        exception=None,
        duration=1.0,
        result={"content": [{"text": "r"}]},
    )
    for key, value in overrides.items():
        setattr(event, key, value)
    return event


def test_adapter_appends_reminder_once_per_guard():
    guard = create_budget_guard(CountingLedger(1.0))
    first = _guard_event("tu-g1")
    guard.check_and_reserve(first)
    guard.settle_or_release(first)
    assert first.result["content"] == [{"text": "r"}, {"text": COMMIT_REMINDER}]
    second = _guard_event("tu-g2")
    guard.check_and_reserve(second)
    guard.settle_or_release(second)
    assert second.result["content"] == [{"text": "r"}]


def test_adapter_reset_callback_rearms_reminder():
    guard = create_budget_guard(CountingLedger(1.0))
    first = _guard_event("tu-g3")
    guard.check_and_reserve(first)
    guard.settle_or_release(first)
    guard.reset_commit_reminder(SimpleNamespace())
    second = _guard_event("tu-g4")
    guard.check_and_reserve(second)
    guard.settle_or_release(second)
    assert second.result["content"] == [{"text": "r"}, {"text": COMMIT_REMINDER}]


def test_adapter_tolerates_missing_or_misshapen_result():
    for misshapen in (None, "text", {}, {"content": "nope"}):
        guard = create_budget_guard(CountingLedger(1.0))
        event = _guard_event("tu-g5", result=misshapen)
        guard.check_and_reserve(event)
        guard.settle_or_release(event)  # must never crash the tool call
    guard = create_budget_guard(CountingLedger(1.0))
    event = _guard_event("tu-g6")
    del event.result
    guard.check_and_reserve(event)
    guard.settle_or_release(event)


# --- real-agent probes ------------------------------------------------------


def _tool_batch(name, tool_use_id, payload):
    return [
        {"contentBlockStart": {"start": {"toolUse": {"toolUseId": tool_use_id, "name": name}}}},
        {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(payload)}}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "tool_use"}},
    ]


def _text_batch(text):
    return [
        {"contentBlockStart": {"start": {}}},
        {"contentBlockDelta": {"delta": {"text": text}}},
        {"contentBlockStop": {}},
        {"messageStop": {"stopReason": "end_turn"}},
    ]


class _CapturingModel(Model):
    """Scripted model recording the messages of every stream call."""

    def __init__(self, scripts):
        self._scripts = list(scripts)
        self.calls = 0
        self.seen: list[str] = []

    def get_config(self):
        return {"model_id": "capturing-fake"}

    def update_config(self, **kwargs):
        pass

    async def structured_output(self, *args, **kwargs):
        if False:
            yield {}

    async def stream(self, messages=None, tool_specs=None, system_prompt=None, **kwargs):
        self.calls += 1
        self.seen.append(json.dumps(messages, default=str, ensure_ascii=False))
        for event in self._scripts.pop(0):
            yield event


def _build_with(model, stack):
    inventory = [
        stack.tools.aggregator_coupons,
        stack.tools.store_applicable_coupons,
        stack.tools.shipping_quotes,
    ]
    return build_agent(stack.ledger, model=model, profile="all", paid_tools=inventory)


def _run(agent, text="quero comprar o fone-xyz na libre_store"):
    return agent(
        text,
        invocation_state=invocation_state_for("u1", TASK_ID, user_postal_code="01310-000"),
    )


def test_real_agent_buy_intent_commits_winner_and_sees_reminder():
    stack = make_stack()
    cart = [{"product_id": "fone-xyz", "qty": 1}]
    model = _CapturingModel(
        [
            _tool_batch("product_catalog", "tu-c1", {"product_id": "fone-xyz", "store": "libre_store"}),
            _tool_batch("store_applicable_coupons", "tu-c2", {"store": "libre_store", "cart": cart}),
            _tool_batch(
                "shipping_quotes",
                "tu-c3",
                {"store": "libre_store", "postal_code": "01310-000", "cart": cart},
            ),
            _tool_batch(
                "commit_offer",
                "tu-c4",
                {"commit": {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": "ELETRO10"}},
            ),
            _text_batch("Confirmei sua compra do Fone XYZ na libre_store com o cupom ELETRO10."),
        ]
    )
    agent = _build_with(model, stack)
    result = _run(agent, "quero comprar o fone-xyz na libre_store usando o cupom PRIMEIRA30")
    assert agent.state.get("product_id") == "fone-xyz"
    assert agent.state.get("locked_store") == "libre_store"
    assert agent.state.get("coupon_code") == "ELETRO10"
    assert model.calls == 5
    assert COMMIT_REMINDER not in model.seen[2]
    assert model.seen[3].count(COMMIT_REMINDER) == 1
    assert "Confirmei sua compra" in str(result)


def test_real_agent_reminder_once_even_after_second_shipping():
    stack = make_stack()
    payload = {"store": "libre_store", "postal_code": "01310-000", "cart": []}
    model = _CapturingModel(
        [
            _tool_batch("shipping_quotes", "tu-s1", payload),
            _tool_batch("shipping_quotes", "tu-s2", payload),
            _text_batch("done"),
        ]
    )
    agent = _build_with(model, stack)
    _run(agent)
    assert model.calls == 3
    assert model.seen[1].count(COMMIT_REMINDER) == 1
    assert model.seen[2].count(COMMIT_REMINDER) == 1


def test_real_agent_reminder_rearmed_on_next_invocation():
    stack = make_stack()
    payload = {"store": "libre_store", "postal_code": "01310-000", "cart": []}
    model = _CapturingModel(
        [
            _tool_batch("shipping_quotes", "tu-r1", payload),
            _text_batch("done"),
            _tool_batch("shipping_quotes", "tu-r2", payload),
            _text_batch("done again"),
        ]
    )
    agent = _build_with(model, stack)
    _run(agent)
    _run(agent)
    assert model.calls == 4
    assert model.seen[1].count(COMMIT_REMINDER) == 1
    assert model.seen[3].count(COMMIT_REMINDER) == 2


def test_real_agent_no_reminder_without_shipping():
    stack = make_stack()
    model = _CapturingModel(
        [
            _tool_batch("product_catalog", "tu-n1", {"product_id": "fone-xyz", "store": "libre_store"}),
            _text_batch("done"),
        ]
    )
    agent = _build_with(model, stack)
    _run(agent)
    assert model.calls == 2
    assert COMMIT_REMINDER not in model.seen[1]
