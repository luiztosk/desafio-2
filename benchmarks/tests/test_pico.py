"""PICO-001..013 offline legs for Plan 82 (benchmarks/pico.py).

Deterministic, no network/model/AWS: arm filtering is captured at the
real ``build_agent`` / counting ``strands.Agent`` seam (pattern of
``test_run.py``), the oracle table is recomputed from the shared oracle,
and metrics/renderer/guard/executor legs use canned fixtures.
"""

import inspect
import re
import sys
import types
from collections import Counter
from pathlib import Path

import pico
import pytest
import run as bench_run
from evaluator import FinalPriceEvaluator
from pico_cases import (
    PICO_EXPECTED_COMMITS_M,
    PICO_EXPECTED_COMMITS_S,
    PICO_M_CASES,
    PICO_ORACLE_TABLE_M,
    PICO_ORACLE_TABLE_S,
    PICO_S_CASES,
)

from shared_python import (
    CASES,
    EXPECTED_COMMITS,
    PROFILES,
    InMemoryLedger,
    InvocationState,
    OrderCommit,
    RunResult,
    compute_final_price,
)
from shared_python.oracle import CATALOG as ORACLE_CATALOG
from shared_python.oracle import COUPON_DB as ORACLE_COUPON_DB
from shared_python.schemas import CaseMetadata

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PAID = ["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"]
FREE = ["get_checkout_context", "commit_offer", "clear_product_lock", "product_catalog"]


# --------------------------------------------------------------------------
# Fixtures / helpers (pattern of benchmarks/tests/test_run.py)
# --------------------------------------------------------------------------


@pytest.fixture
def stub_trajectory(monkeypatch):
    holder = {"trajectory": []}

    class _Extractor:
        def extract_agent_tools_used_from_messages(self, messages):
            return holder["trajectory"]

    extractors = types.ModuleType("strands_evals.extractors")
    extractors.tools_use_extractor = _Extractor()
    parent = types.ModuleType("strands_evals")
    parent.__path__ = []
    parent.extractors = extractors
    monkeypatch.setitem(sys.modules, "strands_evals", parent)
    monkeypatch.setitem(sys.modules, "strands_evals.extractors", extractors)
    return holder


def _agent_tool_names(tools):
    names = []
    for tool in tools:
        name = getattr(tool, "tool_name", None) or getattr(tool, "__name__", None)
        if name is None and hasattr(tool, "tool_spec"):
            name = tool.tool_spec["name"]
        names.append(name)
    return names


def _install_counting_agent(monkeypatch):
    import strands

    constructed = []

    class _CountingAgent:
        def __init__(self, **kwargs):
            constructed.append(kwargs)
            self.kwargs = kwargs
            self.messages = []
            self.state = {}

        def __call__(self, prompt, invocation_state=None):
            self.messages.append({"role": "user", "content": prompt})
            return "fake answer"

    monkeypatch.setattr(strands, "Agent", _CountingAgent)
    return constructed


class _FakeAgent:
    def __init__(self):
        self.messages = []
        self.state = {}

    def __call__(self, prompt, invocation_state=None):
        self.messages.append({"role": "user", "content": prompt})
        return "fake answer"


def _inv_for(case):
    meta = case["metadata"]
    return InvocationState(
        user_id=f"bench-{case['name']}",
        task_id=f"bench-{case['name']}-all",
        user_postal_code=meta["postal_code"],
        shipping_method=meta["shipping_method"],
        customer_profile=dict(meta["customer_profile"]),
        usage_limits={"remaining_credits": 1000},
    )


def _result_for(case, commit, trajectory, spend):
    return RunResult(
        output="synthetic",
        trajectory=trajectory,
        invocation_state=_inv_for(case).model_dump(),
        agent_state={},
        commits=[OrderCommit(**commit)] if commit else [],
        spend_usdc=spend,
        blocked_calls=[e for e in trajectory if e.get("cancelled")],
    )


def _expected_s():
    return {n: OrderCommit(**d) for n, d in PICO_EXPECTED_COMMITS_S.items()}


def _entry(table, name):
    return next(e for e in table if e["name"] == name)


def _perfect_first_two_results(cases):
    full0 = PICO_EXPECTED_COMMITS_S[cases[0]["name"]]
    full1 = PICO_EXPECTED_COMMITS_S[cases[1]["name"]]
    return [
        _result_for(cases[0], full0, [{"name": "commit_offer", "input": full0}], 0.0),
        _result_for(cases[1], full1, [{"name": "commit_offer", "input": full1}], 0.0),
    ]


# --------------------------------------------------------------------------
# PICO-001 arm filtering (real build_agent, counting strands.Agent)
# --------------------------------------------------------------------------


def test_pico001_arm_tool_offerings(monkeypatch, stub_trajectory):
    case = PICO_S_CASES[0]
    constructed = _install_counting_agent(monkeypatch)
    expected_paid = {
        pico.ARM_Z: set(),
        pico.ARM_AB: {"aggregator_coupons", "shipping_quotes"},
        pico.ARM_FULL: set(PAID),
    }
    for arm in pico.ARM_IDS:
        constructed.clear()
        bench_run.run_case(
            case,
            "all",
            InMemoryLedger(),
            executor=pico.PicoInProcessExecutor(),
            disabled_tools=pico.ARM_DISABLED_TOOLS[arm],
        )
        assert len(constructed) == 1
        offered = _agent_tool_names(constructed[0]["tools"])
        assert set(FREE) <= set(offered), arm
        assert {t for t in offered if t in PAID} == expected_paid[arm], arm


def test_pico001_kwargs_forwarded_only_when_not_none(monkeypatch, stub_trajectory):
    captured = {}

    def factory(ledger, profile, paid_tools=None, **kwargs):
        captured.clear()
        captured["kwargs"] = kwargs
        captured["profile"] = profile
        return _FakeAgent()

    monkeypatch.setattr(bench_run, "build_agent", factory)
    bench_run.run_case(PICO_S_CASES[0], "all", InMemoryLedger())
    # §4.2: tool_trajectory collector is always passed (even with no
    # disabled_tools/model); disabled/model stay conditional.
    assert set(captured["kwargs"]) == {"tool_trajectory"}
    assert isinstance(captured["kwargs"]["tool_trajectory"], bench_run.ToolTrajectoryCollector)
    bench_run.run_case(
        PICO_S_CASES[0],
        "all",
        InMemoryLedger(),
        disabled_tools=["shipping_quotes"],
        model="anthropic.claude-haiku-4-5",
    )
    assert captured["kwargs"]["disabled_tools"] == ["shipping_quotes"]
    assert captured["kwargs"]["model"] == "anthropic.claude-haiku-4-5"
    assert isinstance(captured["kwargs"]["tool_trajectory"], bench_run.ToolTrajectoryCollector)
    assert captured["profile"] == "all"


# --------------------------------------------------------------------------
# PICO-002 budget wiring
# --------------------------------------------------------------------------


def test_pico002_every_case_cap_005_validates():
    for case in PICO_S_CASES + PICO_M_CASES:
        assert case["metadata"]["task_cap_usdc"] == 0.05
        CaseMetadata(**case["metadata"])


def test_pico002_ledger_cap_set_per_case_and_spend_within_cap(monkeypatch, stub_trajectory):
    case = PICO_S_CASES[0]
    constructed = _install_counting_agent(monkeypatch)
    ledger = InMemoryLedger()
    bench_run.run_case(case, "all", ledger, disabled_tools=pico.ARM_DISABLED_TOOLS[pico.ARM_Z])
    assert len(constructed) == 1
    assert ledger.remaining(f"bench-{case['name']}-all") == pytest.approx(0.05)

    class _SettlingAgent(_FakeAgent):
        def __init__(self, ledger_ref):
            super().__init__()
            self._ledger = ledger_ref

        def __call__(self, prompt, invocation_state=None):
            task_id = invocation_state["task_id"]
            ok, _ = self._ledger.reserve(task_id=task_id, tool_use_id="u1", amount=0.04)
            assert ok
            self._ledger.settle(task_id=task_id, tool_use_id="u1", success=True, was_cancelled=False)
            return "fake answer"

    settle_ledger = InMemoryLedger()
    monkeypatch.setattr(
        bench_run, "build_agent", lambda ledger, profile, paid_tools=None, **kw: _SettlingAgent(ledger)
    )
    result = bench_run.run_case(case, "all", settle_ledger)
    assert result.spend_usdc == pytest.approx(0.04)
    assert result.spend_usdc <= 0.05


# --------------------------------------------------------------------------
# PICO-003 divergence: generator == committed, floors recompute
# --------------------------------------------------------------------------


def test_pico003_generator_equals_committed():
    assert pico.derive_pico_cases("pico-s") == PICO_S_CASES
    assert pico.derive_pico_cases("pico-m") == PICO_M_CASES
    assert pico.build_oracle_table(PICO_S_CASES, "pico-s") == PICO_ORACLE_TABLE_S
    assert pico.build_oracle_table(PICO_M_CASES, "pico-m") == PICO_ORACLE_TABLE_M


def _assert_commit_total_recomputed(case, entry, arm):
    commit = entry["commits"][arm]
    assert commit["total"] > 0
    recomputed = compute_final_price(
        OrderCommit(
            store=commit["store"],
            product_id=entry["product_id"],
            coupon_code=commit["coupon_code"],
        ),
        _inv_for(case),
    )
    assert recomputed == pytest.approx(commit["total"])


def test_pico003_floors_uniqueness_and_totals_recompute():
    for _case, entry in zip(PICO_S_CASES + PICO_M_CASES, PICO_ORACLE_TABLE_S + PICO_ORACLE_TABLE_M):
        d = entry["divergences"]
        assert d["z_minus_full"] >= 5.00
        assert d["z_minus_ab"] >= 1.00
        assert d["ab_minus_full"] >= 1.00
        assert all(entry["argmin_unique"].values())


def test_pico003_totals_recompute_via_oracle():
    for case, entry in zip(PICO_S_CASES + PICO_M_CASES, PICO_ORACLE_TABLE_S + PICO_ORACLE_TABLE_M):
        for arm in ("z", "ab", "full"):
            _assert_commit_total_recomputed(case, entry, arm)


# --------------------------------------------------------------------------
# PICO-004 quotas
# --------------------------------------------------------------------------


def _counter_by(table, key):
    return Counter(e[key] for e in table)


def _waivers_text(table):
    return " ".join(table[0]["waivers"])


def _m_variant_cap_ok(variant_counts, variant, cap, waivers):
    return variant_counts[variant] <= cap or (
        variant_counts[variant] > cap and f"variant cap waived: {variant}" in waivers
    )


def test_pico004_sizes_superset_and_cep():
    assert len(PICO_S_CASES) == 10
    assert len(PICO_M_CASES) == 20
    assert PICO_M_CASES[:10] == PICO_S_CASES


def test_pico004_cep_counts_or_waiver():
    assert _counter_by(PICO_ORACLE_TABLE_S, "cep") == {"01310-000": 8, "20000-000": 2}
    assert _counter_by(PICO_ORACLE_TABLE_M, "cep") == {"01310-000": 16, "20000-000": 4} or "CEP quota waived" in _waivers_text(PICO_ORACLE_TABLE_M)


def test_pico004_variant_caps_or_waivers():
    s_variants = _counter_by(PICO_ORACLE_TABLE_S, "variant")
    s_waivers = _waivers_text(PICO_ORACLE_TABLE_S)
    assert s_variants["pickup"] <= 1 or "variant cap waived: pickup" in s_waivers
    assert s_variants["first"] <= 1 or "variant cap waived: first" in s_waivers
    # M variant caps hold or are waived (phase-5b relaxation notes).
    m_waivers = _waivers_text(PICO_ORACLE_TABLE_M)
    m_variants = _counter_by(PICO_ORACLE_TABLE_M, "variant")
    assert _m_variant_cap_ok(m_variants, "pickup", 2, m_waivers)
    assert _m_variant_cap_ok(m_variants, "first", 2, m_waivers)


def _flavour_counts(table):
    counts = {}
    for e in table:
        counts[e["flavour"]] = counts.get(e["flavour"], 0) + 1
    return counts


def test_pico004_flavour_brand_category_floors_or_waivers():
    s_floors = {"phones": 2, "audio": 2, "gaming": 2, "smart-home": 1}
    m_floors = {"phones": 3, "audio": 3, "gaming": 3, "smart-home": 2}
    for table, floors in (
        (PICO_ORACLE_TABLE_S, s_floors),
        (PICO_ORACLE_TABLE_M, m_floors),
    ):
        counts = _flavour_counts(table)
        waivers = _waivers_text(table)
        for flavour, floor in floors.items():
            assert counts.get(flavour, 0) >= floor or f"flavour floor waived: {flavour}" in waivers


def test_pico004_brand_and_category_floors_or_waivers():
    for table, brand_floor in ((PICO_ORACLE_TABLE_S, 6), (PICO_ORACLE_TABLE_M, 10)):
        waivers = _waivers_text(table)
        assert len({e["brand"] for e in table}) >= brand_floor or "brand floor waived" in waivers
        assert len({e["category"] for e in table}) >= 3


def test_pico004_product_repeats_carry_waiver():
    # Every product repeat (either tier) carries a waiver note.
    for table in (PICO_ORACLE_TABLE_S, PICO_ORACLE_TABLE_M):
        seen = set()
        for e in table:
            if e["product_id"] in seen:
                assert any("product repeat" in w for w in e["waivers"])
            seen.add(e["product_id"])


# --------------------------------------------------------------------------
# PICO-005 commit-rate + commits-only average, adjacent, empty -> —
# --------------------------------------------------------------------------


def _pico005_metrics():
    cases = PICO_S_CASES[:2]
    expected = _expected_s()
    full0 = PICO_EXPECTED_COMMITS_S[cases[0]["name"]]
    res_commit = _result_for(
        cases[0], full0, [{"name": "commit_offer", "input": full0}], 0.0
    )
    res_none = _result_for(cases[1], None, [], 0.0)
    metrics = pico.arm_metrics(
        cases, [res_commit, res_none], expected, pico.references_from_table(PICO_ORACLE_TABLE_S)
    )
    full_total = _entry(PICO_ORACLE_TABLE_S, cases[0]["name"])["commits"]["full"]["total"]
    return metrics, full_total


def test_pico005_commits_only_average_and_rate():
    metrics, full_total = _pico005_metrics()
    assert metrics["n_cases"] == 2
    assert metrics["n_commits"] == 1
    assert metrics["commit_rate"] == pytest.approx(0.5)
    assert metrics["avg_final_total_brl"] == pytest.approx(full_total)
    assert metrics["pass_rate"] == pytest.approx(0.5)


def test_pico005_score_defined_with_no_commit():
    metrics, _full_total = _pico005_metrics()
    # §4.1 score stays defined: perfect term 1 + no-commit 0 over denom>0 cases.
    assert metrics["score"] == pytest.approx(50.0)
    assert metrics["n_score_cases"] == 2
    assert metrics["n_excluded_cases"] == 0


def test_pico005_empty_arm_renders_dash_never_zero():
    empty = pico._empty_metrics()
    report = pico.render_pico_report(
        "pico-s", PICO_ORACLE_TABLE_S, {arm: dict(empty) for arm in pico.ARM_IDS}
    )
    assert (
        "| avg final total (committed subset) / commit_rate / score | — | — | — | — | — | — | — | — | — | — | — |"
        in report
    )
    assert "| Metric | Z avg | Z commit | Z score | AB avg | AB diff | AB commit | AB score | FULL avg | FULL diff | FULL commit | FULL score |" in report


def test_pico005_renderer_wide_row_adjacency():
    def m(avg, diff, n_commits, score):
        base = pico._empty_metrics()
        base.update(
            {
                "n_cases": 10,
                "n_commits": n_commits,
                "commit_rate": n_commits / 10,
                "avg_final_total_brl": avg,
                "diff_vs_z_brl": diff,
                "score": score,
                "n_score_cases": 10,
            }
        )
        return base

    report = pico.render_pico_report(
        "pico-s",
        PICO_ORACLE_TABLE_S,
        {
            pico.ARM_Z: m(100.0, None, 10, 10.0),
            pico.ARM_AB: m(96.66, -3.34, 9, 50.0),
            pico.ARM_FULL: m(90.0, -10.0, 8, 87.5),
        },
    )
    assert (
        "| avg final total (committed subset) / commit_rate / score | R$ 100,00 | 10/10 = 100% [72%, 100%] | 10,00 "
        "| R$ 96,66 | −R$ 3,34 | 9/10 = 90% [60%, 98%] | 50,00 | R$ 90,00 | −R$ 10,00 | 8/10 = 80% [49%, 94%] | 87,50 |"
    ) in report
    assert "denominators differ per arm" in report


# --------------------------------------------------------------------------
# PICO-006 BRL formatting
# --------------------------------------------------------------------------


def test_pico006_format_brl_pins():
    assert pico.format_brl(1234.56) == "R$ 1.234,56"
    assert pico.format_brl(1000000) == "R$ 1.000.000,00"
    assert pico.format_brl(0) == "R$ 0,00"
    assert pico.format_brl(None) == "—"


def test_pico006_format_diff_pins():
    assert pico.format_diff(-3.34) == "−R$ 3,34"
    assert "−" in pico.format_diff(-3.34)  # U+2212, not ASCII hyphen
    assert pico.format_diff(3.34) == "+R$ 3,34"
    assert pico.format_diff(0) == "R$ 0,00"
    assert pico.format_diff(0.0) == "R$ 0,00"  # Z diff cell literal (§4/PICO-006)
    assert pico.format_diff(None) == "—"
    assert pico.format_diff(-1234.5) == "−R$ 1.234,50"


# --------------------------------------------------------------------------
# PICO-007 D metrics
# --------------------------------------------------------------------------


def test_pico007_d_metrics_exact():
    cases = PICO_S_CASES[:2]
    expected = _expected_s()
    full0 = PICO_EXPECTED_COMMITS_S[cases[0]["name"]]
    full1 = PICO_EXPECTED_COMMITS_S[cases[1]["name"]]
    r1 = _result_for(
        cases[0],
        full0,
        [
            {"name": "product_catalog", "input": {}},
            {"name": "aggregator_coupons", "input": {}},
            {"name": "shipping_quotes", "input": {}},
            {"name": "commit_offer", "input": full0},
        ],
        0.03,
    )
    r2 = _result_for(
        cases[1],
        full1,
        [
            {"name": "aggregator_coupons", "input": {}, "cancelled": True},
            {"name": "commit_offer", "input": full1},
        ],
        0.0,
    )
    m = pico.arm_metrics(cases, [r1, r2], expected)
    assert m["avg_tool_calls"] == pytest.approx(3.0)
    assert m["avg_paid_calls"] == pytest.approx(1.0)
    assert m["blocked_paid_calls"] == 1
    assert m["n_paid_turns"] == 1  # paid turn == spend > 0
    assert m["spend_per_paid_turn_usdc"] == pytest.approx(0.03)
    assert m["total_spend_usdc"] == pytest.approx(0.03)


def test_pico007_zero_spend_paid_turn_renders_dash():
    case = PICO_S_CASES[0]
    full0 = PICO_EXPECTED_COMMITS_S[case["name"]]
    r = _result_for(case, full0, [{"name": "commit_offer", "input": full0}], 0.0)
    m = pico.arm_metrics([case], [r], _expected_s())
    assert m["spend_per_paid_turn_usdc"] is None
    report = pico.render_pico_report("pico-s", PICO_ORACLE_TABLE_S, {pico.ARM_Z: m})
    assert "| spend_per_paid_turn_usdc | — |" in report


# --------------------------------------------------------------------------
# PICO-008 cost guard (pure)
# --------------------------------------------------------------------------


def test_pico008_guard_projections_and_boundaries():
    global_id = "anthropic.claude-haiku-4-5"
    assert pico.projected_arm_run_usd(pico.ARM_Z, 10, global_id) == pytest.approx(0.072)
    assert pico.projected_arm_run_usd(pico.ARM_AB, 10, global_id) == pytest.approx(0.090)
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 10, global_id) == pytest.approx(0.096)
    for arm in pico.ARM_IDS:
        assert pico.arm_within_cap(arm, 10, "pico-s", global_id)


def test_pico008_guard_boundaries_full11_zero_and_m20():
    global_id = "anthropic.claude-haiku-4-5"
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 11, global_id) == pytest.approx(0.1056)
    assert not pico.arm_within_cap(pico.ARM_FULL, 11, "pico-s", global_id, cap_usd=0.10)
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 0, global_id) == 0.0
    assert pico.arm_within_cap(pico.ARM_FULL, 0, "pico-s", global_id)
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 20, global_id) == pytest.approx(0.192)
    assert pico.arm_within_cap(pico.ARM_FULL, 20, "pico-m", global_id)
    assert not pico.arm_within_cap(pico.ARM_FULL, 20, "pico-s", global_id)


def test_pico008_regional_premium_branch():
    regional = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
    assert pico.model_premium(regional) == pytest.approx(1.10)
    assert pico.model_premium("eu.anthropic.claude-haiku-4-5") == pytest.approx(1.10)
    assert pico.model_premium("anthropic.claude-haiku-4-5") == pytest.approx(1.0)
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 10, regional) == pytest.approx(0.1056)
    assert pico.arm_within_cap(pico.ARM_FULL, 10, "pico-s", regional) is True
    assert not pico.arm_within_cap(pico.ARM_FULL, 10, "pico-s", regional, cap_usd=0.10)


# --------------------------------------------------------------------------
# PICO-009 executor (direct execute, offline)
# --------------------------------------------------------------------------


def _agg_request(product_id):
    return types.SimpleNamespace(
        method="GET",
        path="/agregador/cupons",
        params={"product_id": product_id, "limit": 20},
        json_body=None,
    )


def _body_request(path, body):
    return types.SimpleNamespace(method="POST", path=path, params=None, json_body=body)


def _assert_aggregator_coupon_item(item, allowed_stores):
    assert set(item) == {"store", "code", "discount_pct", "valid_until", "first_purchase_only"}
    assert item["code"] in ORACLE_COUPON_DB
    assert item["store"] in allowed_stores


def test_pico009_aggregator_shapes_and_oracle_filter():
    executor = pico.PicoInProcessExecutor()
    pid = PICO_ORACLE_TABLE_S[0]["product_id"]
    out = executor.execute("aggregator_coupons", "t", "u", _agg_request(pid))
    assert out["coupons"]
    allowed_stores = set(ORACLE_CATALOG[pid]["prices_by_store"])
    for item in out["coupons"]:
        _assert_aggregator_coupon_item(item, allowed_stores)
    codes = {item["code"] for item in out["coupons"]}
    assert codes.isdisjoint({"CELULAR35", "AUDIO40", "SMART5"})
    assert executor.execute("aggregator_coupons", "t", "u", _agg_request("no-such-product")) == {
        "coupons": []
    }


def test_pico009_applicable_best_code_and_tiebreak():
    executor = pico.PicoInProcessExecutor()
    # Electronics product at libre >= 100 (ELETRO10 10% ties PRIMEIRA30 10%).
    pid = "prod_1003el263"
    price = float(ORACLE_CATALOG[pid]["prices_by_store"]["libre_store"])
    cart = [{"product_id": pid, "qty": 1}]
    first = executor.execute(
        "store_applicable_coupons",
        "t",
        "u",
        _body_request(
            "/loja/cupons/aplicaveis",
            {"store": "libre_store", "cart": cart, "customer_profile": {"first_purchase": ["libre_store"]}},
        ),
    )
    assert first["best_coupon"] == "PRIMEIRA30"  # equal pct: first-purchase wins
    assert first["subtotal_after_discount"] == pytest.approx(price - round(price * 10 / 100, 2))
    assert first["rules_applied"] == ["first_purchase"]
    standard = executor.execute(
        "store_applicable_coupons",
        "t",
        "u",
        _body_request("/loja/cupons/aplicaveis", {"store": "libre_store", "cart": cart, "customer_profile": {}}),
    )
    assert standard["best_coupon"] == "ELETRO10"
    assert standard["rules_applied"] == []
    unknown = executor.execute(
        "store_applicable_coupons",
        "t",
        "u",
        _body_request("/loja/cupons/aplicaveis", {"store": "libre_store", "cart": [{"product_id": "nope", "qty": 1}]}),
    )
    assert "error" in unknown


def test_pico009_shipping_oracle_costs_and_mara_threshold():
    executor = pico.PicoInProcessExecutor()
    cart = [{"product_id": "prod_1003el263", "qty": 1}]
    china = executor.execute(
        "shipping_quotes",
        "t",
        "u",
        _body_request("/entregas/cotacoes", {"store": "china_store", "postal_code": "01310-000", "cart": cart}),
    )
    assert china["options"] == [
        {"method": "standard", "cost": 5.15, "eta_days": 15},
        {"method": "express", "cost": 5.15, "eta_days": 3},
    ]
    libre = executor.execute(
        "shipping_quotes",
        "t",
        "u",
        _body_request("/entregas/cotacoes", {"store": "libre_store", "postal_code": "01310-000", "cart": cart}),
    )
    assert libre["options"][0]["cost"] == pytest.approx(8.25)
    # Mara: below 150.00 pre-discount subtotal -> flat 20.00; at/above -> 0.00.
    below = executor.execute(
        "shipping_quotes",
        "t",
        "u",
        _body_request(
            "/entregas/cotacoes",
            {"store": "mara_stores", "postal_code": "01310-000", "cart": [{"product_id": "fone-abc", "qty": 1}]},
        ),
    )
    assert below["options"][0]["cost"] == pytest.approx(20.00)
    above = executor.execute(
        "shipping_quotes",
        "t",
        "u",
        _body_request("/entregas/cotacoes", {"store": "mara_stores", "postal_code": "01310-000", "cart": cart}),
    )
    assert above["options"][0]["cost"] == pytest.approx(0.00)
    assert above["options"][1]["eta_days"] == 2


def test_pico009_transport_catalog_routes():
    executor = pico.PicoInProcessExecutor()
    pid = PICO_ORACLE_TABLE_S[0]["product_id"]
    detail = executor.transport.request("GET", f"/catalog/products/{pid}", None, None, None)
    assert detail.status_code == 200
    assert detail.json_body["product_id"] == pid
    assert set(detail.json_body["prices_by_store"]) == set(ORACLE_CATALOG[pid]["prices_by_store"])
    missing = executor.transport.request("GET", "/catalog/products/nope", None, None, None)
    assert missing.status_code == 404
    search = executor.transport.request("GET", "/catalog/products/search", {"name": "galaxy"}, None, None)
    assert search.status_code == 200
    assert search.json_body["products"]
    assert all("stores" in item for item in search.json_body["products"])


# --------------------------------------------------------------------------
# PICO-010 M defined-not-run + over-cap preflight
# --------------------------------------------------------------------------


def test_pico010_m_refused_zero_agent_constructions(monkeypatch):
    calls = {"n": 0}

    def factory(*args, **kwargs):
        calls["n"] += 1
        raise AssertionError("build_agent must not be called for pico-m without go")

    monkeypatch.setattr(bench_run, "build_agent", factory)
    assert inspect.signature(pico.run_pico).parameters["go"].default is False
    with pytest.raises(pico.PicoMRunRefused):
        pico.run_pico("pico-m")
    assert calls["n"] == 0


def test_pico010_over_cap_preflight_blocks_without_running(monkeypatch):
    # Amendment 6 (§5/PICO-027): a lower override blocks only the FULL
    # row (zero constructions for that cell); Z/AB rows proceed and the
    # top status is PARTIAL with no error.
    calls = {"n": 0}

    def counting_run_case(case, *args, **kwargs):
        calls["n"] += 1
        return _fake_completed_run_case(case, *args, **kwargs)

    monkeypatch.setattr(pico, "run_case", counting_run_case)
    out = pico.run_pico("pico-s", model_id="us.anthropic.claude-haiku-4-5-20251001-v1:0", cap_usd=0.10)
    assert out["status"] == "PARTIAL"
    assert out["error"] is None
    assert out["completed_case_runs"] == 20
    assert out["projections_usd"][pico.ARM_FULL] == pytest.approx(0.1056)
    assert calls["n"] == 20
    arms = out["by_budget"]["0.05"]["arms"]
    assert arms[pico.ARM_FULL] == {"status": "BLOCKED", "metrics": None, "cases": []}
    assert arms[pico.ARM_Z]["status"] == "COMPLETE"
    assert arms[pico.ARM_AB]["status"] == "COMPLETE"


# --------------------------------------------------------------------------
# PICO-011 evaluator semantics vs pico expected (FULL-best)
# --------------------------------------------------------------------------


def _evaluate(case, trajectory, expected_dict):
    eval_case = types.SimpleNamespace(
        actual_trajectory=trajectory,
        expected_output=expected_dict,
        metadata={"invocation_state": _inv_for(case).model_dump()},
    )
    return FinalPriceEvaluator().evaluate(eval_case)[0]


def test_pico011_full_best_commit_passes():
    case = PICO_S_CASES[0]
    full = PICO_EXPECTED_COMMITS_S[case["name"]]
    out = _evaluate(case, [{"name": "commit_offer", "input": full}], full)
    assert out.test_pass is True
    assert out.score == 1.0


def test_pico011_no_commit_and_wrong_price_fail():
    case = PICO_S_CASES[0]
    entry = _entry(PICO_ORACLE_TABLE_S, case["name"])
    full = PICO_EXPECTED_COMMITS_S[case["name"]]
    no_commit = _evaluate(case, [], full)
    assert no_commit.test_pass is False
    assert no_commit.score == 0.0
    z_commit = {
        "store": entry["commits"]["z"]["store"],
        "product_id": entry["product_id"],
        "coupon_code": None,
    }
    wrong = _evaluate(case, [{"name": "commit_offer", "input": z_commit}], full)
    assert wrong.test_pass is False
    assert wrong.score == 0.0


# --------------------------------------------------------------------------
# PICO-012 renderer -> README paste fidelity; LOG entry shape
# --------------------------------------------------------------------------


def test_pico012_readme_contains_renderer_product_tables():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert pico.render_product_table(PICO_ORACLE_TABLE_S, "pico-s") in readme
    assert pico.render_product_table(PICO_ORACLE_TABLE_M, "pico-m") in readme
    assert "benchmarks/LOG.md" in readme
    assert "### pico-m results" in readme
    assert "Z-oracle-filled" in readme
    assert "oracle_best" in readme
    assert "not run yet" not in readme


def test_pico012_log_entry_shape():
    log = (REPO_ROOT / "benchmarks" / "LOG.md").read_text(encoding="utf-8")
    assert "not metered in-process" in log
    template = "## YYYY-MM-DD — pico-s — <COMPLETE|PARTIAL|BLOCKED>" in log
    entry = re.search(r"## \d{4}-\d{2}-\d{2} — pico-s — (COMPLETE|PARTIAL|BLOCKED)", log)
    assert template or entry
    if entry and "<COMPLETE|PARTIAL|BLOCKED>" not in log:
        assert re.search(r"- config: [0-9a-f]{12} @ \S+", log)


# --------------------------------------------------------------------------
# PICO-013 non-perturbation of shared suites
# --------------------------------------------------------------------------


def test_pico013_shared_suites_unchanged_shape():
    assert len(CASES) == 7
    assert set(PROFILES) == {
        "public_only",
        "plus_aggregator",
        "plus_applicable",
        "plus_shipping",
        "all",
    }
    assert set(EXPECTED_COMMITS) == {c["name"] for c in CASES}
    pico_names = {c["name"] for c in PICO_S_CASES + PICO_M_CASES}
    assert pico_names.isdisjoint({c["name"] for c in CASES})
    params = inspect.signature(bench_run.run_case).parameters
    assert params["disabled_tools"].default is None
    assert params["model"].default is None


def test_pico013_expected_commits_match_full_best():
    for table, expected_raw in (
        (PICO_ORACLE_TABLE_S, PICO_EXPECTED_COMMITS_S),
        (PICO_ORACLE_TABLE_M, PICO_EXPECTED_COMMITS_M),
    ):
        assert set(expected_raw) == {e["name"] for e in table}
        for e in table:
            commit = expected_raw[e["name"]]
            assert commit["store"] == e["commits"]["full"]["store"]
            assert commit["coupon_code"] == e["commits"]["full"]["coupon_code"]
            assert commit["product_id"] == e["product_id"]


# --------------------------------------------------------------------------
# PICO-016 bench score (§4.1): term, clamp, denom guard, Z-reference diff
# --------------------------------------------------------------------------


def test_pico016_score_term_formula_and_clamps():
    assert pico.score_term(100.0, 80.0, 80.0) == pytest.approx(1.0)  # perfect
    assert pico.score_term(100.0, 80.0, 90.0) == pytest.approx(0.5)  # midpoint
    assert pico.score_term(100.0, 80.0, 100.0) == pytest.approx(0.0)  # at reference
    assert pico.score_term(100.0, 80.0, 120.0) == pytest.approx(0.0)  # worse floors 0
    assert pico.score_term(100.0, 80.0, 60.0) == pytest.approx(1.0)  # better caps 1
    assert pico.score_term(80.0, 80.0, 80.0) is None  # denom == 0
    assert pico.score_term(70.0, 80.0, 80.0) is None  # denom < 0


def test_pico016_perfect_nocommit_drag_and_all_none_scores():
    refs = pico.references_from_table(PICO_ORACLE_TABLE_S)
    expected = _expected_s()
    cases = PICO_S_CASES[:2]
    perfect = _perfect_first_two_results(cases)
    m = pico.arm_metrics(cases, perfect, expected, refs)
    assert m["score"] == pytest.approx(100.0)
    assert pico._format_score(m["score"]) == "100,00"
    assert m["n_score_cases"] == 2
    assert m["n_excluded_cases"] == 0
    dragged = pico.arm_metrics(
        cases, [perfect[0], _result_for(cases[1], None, [], 0.0)], expected, refs
    )
    assert dragged["score"] == pytest.approx(50.0)  # no-commit counts 0 in mean
    all_none = pico.arm_metrics(
        cases,
        [_result_for(cases[0], None, [], 0.0), _result_for(cases[1], None, [], 0.0)],
        expected,
        refs,
    )
    assert all_none["score"] == pytest.approx(0.0)
    assert pico._format_score(all_none["score"]) == "0,00"


def test_pico016_clamp_below_reference_and_above_best_real_cases():
    refs = pico.references_from_table(PICO_ORACLE_TABLE_S)
    expected = _expected_s()
    case = next(c for c in PICO_S_CASES if c["metadata"]["shipping_method"] == "standard")
    entry = _entry(PICO_ORACLE_TABLE_S, case["name"])
    # Z-best commit total = z_reference + freight > z_reference -> term floors 0.
    z_commit = {
        "store": entry["commits"]["z"]["store"],
        "product_id": entry["product_id"],
        "coupon_code": None,
    }
    worse = pico.arm_metrics(
        [case],
        [_result_for(case, z_commit, [{"name": "commit_offer", "input": z_commit}], 0.0)],
        expected,
        refs,
    )
    assert worse["score"] == pytest.approx(0.0)
    # Beating oracle_best caps at 1.00: synthetic reference above the actual.
    full = PICO_EXPECTED_COMMITS_S[case["name"]]
    actual = entry["commits"]["full"]["total"]
    synth_refs = {case["name"]: (actual + 30.0, actual + 10.0)}
    better = pico.arm_metrics(
        [case],
        [_result_for(case, full, [{"name": "commit_offer", "input": full}], 0.0)],
        expected,
        synth_refs,
    )
    assert better["score"] == pytest.approx(100.0)


def test_pico016_denom_exclusion_counted():
    expected = _expected_s()
    cases = PICO_S_CASES[:2]
    entry0 = _entry(PICO_ORACLE_TABLE_S, cases[0]["name"])
    actual0 = entry0["commits"]["full"]["total"]
    refs = {
        cases[0]["name"]: (actual0 + 20.0, actual0),  # denom>0, perfect -> term 1
        cases[1]["name"]: (50.0, 50.0),  # denom == 0 -> excluded from mean
    }
    results = _perfect_first_two_results(cases)
    m = pico.arm_metrics(cases, results, expected, refs)
    assert m["score"] == pytest.approx(100.0)
    assert m["n_score_cases"] == 1
    assert m["n_excluded_cases"] == 1


def test_pico016_diff_vs_z_reference_formula():
    refs = pico.references_from_table(PICO_ORACLE_TABLE_S)
    expected = _expected_s()
    cases = PICO_S_CASES[:2]
    results = _perfect_first_two_results(cases)
    by_arm = pico.compute_pico_metrics(
        cases, {pico.ARM_AB: results, pico.ARM_Z: results}, expected, refs
    )
    e0 = _entry(PICO_ORACLE_TABLE_S, cases[0]["name"])
    e1 = _entry(PICO_ORACLE_TABLE_S, cases[1]["name"])
    expected_avg = (e0["commits"]["full"]["total"] + e1["commits"]["full"]["total"]) / 2
    expected_ref_mean = (e0["z_reference_total"] + e1["z_reference_total"]) / 2
    assert by_arm[pico.ARM_AB]["avg_final_total_brl"] == pytest.approx(expected_avg)
    assert by_arm[pico.ARM_AB]["z_reference_mean_committed"] == pytest.approx(expected_ref_mean)
    assert by_arm[pico.ARM_AB]["diff_vs_z_brl"] == pytest.approx(expected_avg - expected_ref_mean)
    # Z diff defined literally R$ 0,00; empty subset diff is None -> —.
    assert by_arm[pico.ARM_Z]["diff_vs_z_brl"] == 0.0
    assert pico.format_diff(by_arm[pico.ARM_Z]["diff_vs_z_brl"]) == "R$ 0,00"


def test_pico016_diff_vs_z_empty_subset():
    refs = pico.references_from_table(PICO_ORACLE_TABLE_S)
    expected = _expected_s()
    cases = PICO_S_CASES[:2]
    empty = pico.compute_pico_metrics(
        cases,
        {pico.ARM_AB: [_result_for(cases[0], None, [], 0.0), _result_for(cases[1], None, [], 0.0)]},
        expected,
        refs,
    )
    assert empty[pico.ARM_AB]["diff_vs_z_brl"] is None
    assert pico.format_diff(empty[pico.ARM_AB]["diff_vs_z_brl"]) == "—"
    assert empty[pico.ARM_AB]["score"] == pytest.approx(0.0)


def _denom_positive_count(table):
    return sum(1 for e in table if e["z_reference_total"] - e["oracle_best_total"] > 0)


def test_pico016_committed_denom_counts_and_reference_values():
    assert _denom_positive_count(PICO_ORACLE_TABLE_S) == 10
    assert _denom_positive_count(PICO_ORACLE_TABLE_M) == 19


def test_pico016_reference_values_recompute():
    for e in PICO_ORACLE_TABLE_S + PICO_ORACLE_TABLE_M:
        prices = ORACLE_CATALOG[e["product_id"]]["prices_by_store"]
        assert e["z_reference_total"] == pytest.approx(min(float(p) for p in prices.values()))
        assert e["oracle_best_total"] == pytest.approx(e["commits"]["full"]["total"])


# --------------------------------------------------------------------------
# PICO-017 reporting: score + asymmetry footnote in renderer/README/LOG
# --------------------------------------------------------------------------


def _uniform_metrics(**overrides):
    base = dict(
        pico._empty_metrics(),
        n_cases=10,
        n_commits=10,
        commit_rate=1.0,
        avg_final_total_brl=100.0,
        score=50.0,
        n_score_cases=10,
    )
    base.update(overrides)
    return {arm: dict(base) for arm in pico.ARM_IDS}


def test_pico017_renderer_header_score_footnote_and_headline():
    metrics = _uniform_metrics()
    report = pico.render_pico_report("pico-s", PICO_ORACLE_TABLE_S, metrics)
    assert (
        "| Metric | Z avg | Z commit | Z score | AB avg | AB diff | AB commit | AB score "
        "| FULL avg | FULL diff | FULL commit | FULL score |"
    ) in report
    assert pico.ASYMMETRY_FOOTNOTE in report
    assert pico.ASYMMETRY_FOOTNOTE in pico.render_product_table(PICO_ORACLE_TABLE_S, "pico-s")
    assert "denom>0: 10/10" in report
    assert "excluded denom≤0 cases counted: 0" in report
    assert "R$ 0,00" in report  # Z reference definition (renderer string pin)


def test_pico017_headline_score_and_denom():
    headline = pico.headline_for_metrics(_uniform_metrics())
    assert "score 50,00" in headline
    assert "denom>0: 10/10 (excluded counted: 0)" in headline
    assert headline.count("score ") == 3


def test_pico017_readme_and_log_carry_score_and_footnote():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert pico.ASYMMETRY_FOOTNOTE in readme
    assert pico.render_product_table(PICO_ORACLE_TABLE_S, "pico-s") in readme
    assert pico.render_product_table(PICO_ORACLE_TABLE_M, "pico-m") in readme
    log = (REPO_ROOT / "benchmarks" / "LOG.md").read_text(encoding="utf-8")
    assert "score …" in log
    assert "denom>0: S 10/10, M 19/20 (excluded counted)" in log


# --------------------------------------------------------------------------
# PICO-018 Wilson commit-rate intervals
# --------------------------------------------------------------------------


def test_pico018_wilson_interval_known_values():
    lo, hi = pico.wilson_interval(5, 10)
    assert lo * 100 == pytest.approx(23.7, abs=0.15)
    assert hi * 100 == pytest.approx(76.3, abs=0.15)
    lo, hi = pico.wilson_interval(8, 10)
    assert lo * 100 == pytest.approx(49.0, abs=0.15)
    assert hi * 100 == pytest.approx(94.3, abs=0.15)


def test_pico018_wilson_interval_edges():
    lo, hi = pico.wilson_interval(10, 10)
    assert lo * 100 == pytest.approx(72.2, abs=0.15)
    assert hi * 100 == pytest.approx(100.0)
    lo, hi = pico.wilson_interval(0, 10)
    assert lo == pytest.approx(0.0)
    assert hi * 100 == pytest.approx(27.8, abs=0.15)
    assert pico.wilson_interval(0, 0) == (0.0, 1.0)


def test_pico018_commit_cell_wilson_format():
    m = dict(pico._empty_metrics(), n_cases=10, n_commits=8, commit_rate=0.8)
    assert pico._commit_cell(m) == "8/10 = 80% [49%, 94%]"
    assert pico._commit_cell(pico._empty_metrics()) == "—"


def test_pico018_wilson_footnote_in_report_and_readme():
    assert pico.WILSON_FOOTNOTE == (
        "n=10: ±26.3pp at p=.5; 10/10 licenses ≥72% only; no significance/precision claims."
    )
    metrics = _uniform_metrics()
    report = pico.render_pico_report("pico-s", PICO_ORACLE_TABLE_S, metrics)
    assert pico.WILSON_FOOTNOTE in report
    assert "10/10 = 100% [72%, 100%]" in report
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert pico.WILSON_FOOTNOTE in readme


# --------------------------------------------------------------------------
# PICO-019 two-line cost disclosure (never summed)
# --------------------------------------------------------------------------


def _pico019_report_and_lines():
    metrics = _uniform_metrics(total_spend_usdc=0.03, spend_per_paid_turn_usdc=0.03)
    report = pico.render_pico_report("pico-s", PICO_ORACLE_TABLE_S, metrics)
    lines = report.splitlines()
    x402_lines = [line for line in lines if line.startswith("x402 USDC")]
    aws_lines = [line for line in lines if line.startswith("AWS inference USD")]
    return report, x402_lines, aws_lines


def test_pico019_two_cost_lines_separate_never_summed():
    _report, x402_lines, aws_lines = _pico019_report_and_lines()
    assert len(x402_lines) == 1
    assert len(aws_lines) == 1
    assert x402_lines[0] != aws_lines[0]
    assert "simulated test-USDC" in x402_lines[0]
    assert "total $0.0300 (per paid turn $0.0300)" in x402_lines[0]


def test_pico019_aws_line_contents_and_never_summed():
    _report, x402_lines, aws_lines = _pico019_report_and_lines()
    assert "projected per arm-run" in aws_lines[0]
    assert "$0.1056" in aws_lines[0]
    assert "vs $0.15 cap" in aws_lines[0]
    assert "not metered in-process / pending console readback" in aws_lines[0]
    assert "never summed" in x402_lines[0]
    assert "never summed" in aws_lines[0]


def test_pico019_not_run_log_and_readme_lines():
    not_run = pico.render_pico_report("pico-s", PICO_ORACLE_TABLE_S, None)
    assert "x402 USDC" in not_run
    assert "AWS inference USD" in not_run
    log = (REPO_ROOT / "benchmarks" / "LOG.md").read_text(encoding="utf-8")
    assert "- x402_usdc (simulated test-USDC, separate from AWS):" in log
    assert "- aws_inference_usd: projected" in log
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "x402 USDC (simulated test-USDC ledger, separate from AWS inference)" in readme
    assert "AWS inference USD: projected per arm-run" in readme


# --------------------------------------------------------------------------
# PICO-020 header/LOG pins + named failures
# --------------------------------------------------------------------------


def test_pico020_tier_pin_lines_and_rule_citation():
    assert pico.tier_pin_line("pico-s") == (
        "pico (S) — smoke/regression micro-benchmark, not leaderboard evidence"
    )
    assert pico.tier_pin_line("pico-m") == (
        "nano (M) — smoke/regression micro-benchmark, not leaderboard evidence"
    )
    assert "Plan 83 §5.7" in pico.DIVERGENT_CASE_RULE_NOTE
    assert "flip the winner" in pico.DIVERGENT_CASE_RULE_NOTE


def test_pico020_tier_pin_placement_in_renderings():
    product = pico.render_product_table(PICO_ORACLE_TABLE_S, "pico-s")
    assert product.startswith("### pico (S) products")
    assert pico.tier_pin_line("pico-s") in product
    assert pico.DIVERGENT_CASE_RULE_NOTE in product
    report = pico.render_pico_report("pico-m", PICO_ORACLE_TABLE_M, None)
    assert pico.tier_pin_line("pico-m") in report
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert pico.tier_pin_line("pico-s") in readme
    assert pico.tier_pin_line("pico-m") in readme


def test_pico020_arm_metrics_named_no_commit_failures():
    refs = pico.references_from_table(PICO_ORACLE_TABLE_S)
    expected = _expected_s()
    cases = PICO_S_CASES[:2]
    full0 = PICO_EXPECTED_COMMITS_S[cases[0]["name"]]
    results = [
        _result_for(cases[0], full0, [{"name": "commit_offer", "input": full0}], 0.0),
        _result_for(cases[1], None, [], 0.0),
    ]
    m = pico.arm_metrics(cases, results, expected, refs)
    assert m["no_commit_case_ids"] == [cases[1]["name"]]
    assert m["n_no_commit"] == 1


def _pico020_log_entry():
    return pico.render_log_entry(
        date="2026-12-15",
        tier="pico-s",
        status="PARTIAL",
        config_digest="0123456789ab",
        short_commit="abc1234",
        projections={
            arm: pico.projected_arm_run_usd(arm, 10, pico.PICO_MODEL_ID) for arm in pico.ARM_IDS
        },
        headline="Z synthetic",
        notes="synthetic entry",
        model_id=pico.PICO_MODEL_ID,
        x402_totals={
            pico.ARM_Z: (0.0, None),
            pico.ARM_AB: (0.03, 0.03),
            pico.ARM_FULL: (0.06, 0.02),
        },
        no_commit_by_arm={
            pico.ARM_Z: ["pico-a-01310-std"],
            pico.ARM_AB: [],
            pico.ARM_FULL: ["pico-b-20000-std", "pico-c-01310-first"],
        },
    )


def test_pico020_render_log_entry_pins_and_failures():
    entry = _pico020_log_entry()
    assert entry.startswith("## 2026-12-15 — pico-s — PARTIAL")
    assert (
        "- date: 2026-12-15 | commit: abc1234 | model: us.anthropic.claude-haiku-4-5-20251001-v1:0 "
        "| config: 0123456789ab"
    ) in entry
    assert "- x402_usdc (simulated test-USDC, separate from AWS):" in entry
    assert "AB total $0.0300 (per paid turn $0.0300)" in entry


def test_pico020_render_log_entry_aws_and_no_commit_lines():
    entry = _pico020_log_entry()
    assert "- aws_inference_usd: projected" in entry
    assert "not metered in-process / pending console readback" in entry
    assert (
        "- no_commit_failures: Z [pico-a-01310-std] (1) | AB [] (0) "
        "| FULL [pico-b-20000-std, pico-c-01310-first] (2)"
    ) in entry


# --------------------------------------------------------------------------
# Mutation-hardening pins (survivor-style boundaries; tests only)
#
# Scoped mutmut over benchmarks/pico.py cannot execute mutants in this
# repo layout (benchmarks.pico dotted path vs bare `pico` import; see
# handoff), so these tests pin exact boundaries/constants/orderings that
# common mutants (>= vs >, clamp bounds, premium factor, tie-breaks,
# threshold 150, U+2212 sign, Wilson z/n<=0 guards) would flip.
# --------------------------------------------------------------------------


def test_mh_cost_constants_and_caps_exact():
    assert pico.PICO_S_CAP_PER_ARM_RUN_USD == 0.15
    assert pico.PICO_M_CAP_PER_ARM_RUN_USD == 1.00
    assert pico.TIER_CAPS_USD == {"pico-s": 0.15, "pico-m": 1.00}


def test_mh_cost_constants_per_case_and_limits():
    assert pico.HIGH_PER_CASE_USD == {
        pico.ARM_Z: 0.0072,
        pico.ARM_AB: 0.0090,
        pico.ARM_FULL: 0.0096,
    }
    assert pico.REGIONAL_PREMIUM == 1.10
    assert pico.REGIONAL_MODEL_PREFIXES == ("us.", "eu.", "apac.")
    assert pico.AGGREGATOR_LIMIT_CAP == 20
    assert pico.PRODUCT_SEARCH_LIMIT == 10


def test_mh_arm_disabled_sets_exact_and_tool_tuples():
    assert pico.ARM_IDS == (pico.ARM_Z, pico.ARM_AB, pico.ARM_FULL)
    assert pico.ARM_DISABLED_TOOLS[pico.ARM_Z] == (
        "aggregator_coupons",
        "store_applicable_coupons",
        "shipping_quotes",
    )
    assert pico.ARM_DISABLED_TOOLS[pico.ARM_AB] == ("store_applicable_coupons",)
    assert pico.ARM_DISABLED_TOOLS[pico.ARM_FULL] is None
    assert pico.PAID_TOOL_NAMES == (
        "aggregator_coupons",
        "store_applicable_coupons",
        "shipping_quotes",
    )
    assert pico.FREE_TOOL_NAMES == (
        "get_checkout_context",
        "commit_offer",
        "clear_product_lock",
        "product_catalog",
    )


def test_mh_arm_disabled_set_relationships():
    assert set(pico.PAID_TOOL_NAMES).isdisjoint(pico.FREE_TOOL_NAMES)
    # Every paid tool is disabled for Z; AB keeps aggregator+shipping enabled.
    assert set(pico.ARM_DISABLED_TOOLS[pico.ARM_Z]) == set(pico.PAID_TOOL_NAMES)
    assert set(pico.PAID_TOOL_NAMES) - set(pico.ARM_DISABLED_TOOLS[pico.ARM_AB]) == {
        "aggregator_coupons",
        "shipping_quotes",
    }


def test_mh_model_premium_prefixes_and_none():
    assert pico.model_premium("apac.anthropic.claude-haiku-4-5") == pytest.approx(1.10)
    assert pico.model_premium("us.") == pytest.approx(1.10)
    assert pico.model_premium(None) == 1.0
    assert pico.model_premium("") == 1.0
    assert pico.model_premium("US.anthropic.claude-haiku-4-5") == 1.0  # case-sensitive
    assert pico.model_premium("xus.anthropic.claude-haiku-4-5") == 1.0  # anchored prefix
    assert pico.model_premium("us-anthropic") == 1.0  # dot required


def test_mh_cost_guard_exact_cap_boundary(monkeypatch):
    # Projection exactly at cap is within cap (<=, not <).
    monkeypatch.setitem(pico.HIGH_PER_CASE_USD, pico.ARM_FULL, 0.01)
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 10) == pytest.approx(0.10)
    assert pico.arm_within_cap(pico.ARM_FULL, 10, "pico-s") is True
    assert pico.arm_within_cap(pico.ARM_FULL, 15, "pico-s") is True
    assert pico.arm_within_cap(pico.ARM_FULL, 16, "pico-s") is False
    # Regional premium pushes the same run over an explicit $0.10 override cap.
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 10, "eu.anthropic.x") == pytest.approx(0.11)
    assert pico.arm_within_cap(pico.ARM_FULL, 10, "pico-s", "eu.anthropic.x", cap_usd=0.10) is False
    assert pico.arm_within_cap(pico.ARM_FULL, 10, "pico-m", "eu.anthropic.x") is True


def test_mh_cost_guard_pico_m_cap_boundary_and_premium_still_inside():
    # pico-m cap is exactly 1.00: FULL 104 cases in, 105 out (global model).
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 104) == pytest.approx(0.9984)
    assert pico.arm_within_cap(pico.ARM_FULL, 104, "pico-m") is True
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 105) == pytest.approx(1.008)
    assert pico.arm_within_cap(pico.ARM_FULL, 105, "pico-m") is False
    # AB regional x1.10 at n=10 (0.099) stays inside the 0.10 pico-s cap.
    assert pico.projected_arm_run_usd(pico.ARM_AB, 10, "apac.x") == pytest.approx(0.099)
    assert pico.arm_within_cap(pico.ARM_AB, 10, "pico-s", "apac.x") is True
    with pytest.raises(ValueError, match="unknown pico tier"):
        pico.tier_cap_usd("pico-x")
    with pytest.raises(KeyError):
        pico.projected_arm_run_usd("no-such-arm", 10)


def _row_statuses(rows):
    return [r["status"] for r in rows]


def test_mh_preflight_reports_first_over_cap_arm_in_order(monkeypatch):
    monkeypatch.setitem(pico.HIGH_PER_CASE_USD, pico.ARM_Z, 0.02)
    result, rows = pico._pico_preflight("pico-s", PICO_S_CASES, "anthropic.claude-haiku-4-5")
    assert rows[0]["arm"] == pico.ARM_Z and rows[0]["status"] == "BLOCKED"
    assert rows[0]["projected_usd"] == pytest.approx(0.2000)
    assert _row_statuses(rows) == ["BLOCKED", "PASS", "PASS"]
    assert result["preflight_rows"] == rows
    assert result["error"] is None


def test_mh_pico_status_strings_and_completed():
    assert pico._pico_status("projected over cap: x", 0) == "BLOCKED"
    assert pico._pico_status("projected over cap: x", 3) == "PARTIAL"
    assert pico._pico_status(None, 0) == "COMPLETE"
    assert pico._pico_status(None, 5) == "COMPLETE"


def test_mh_score_term_exact_fractions_and_just_outside_clamps():
    assert pico.score_term(100.0, 80.0, 95.0) == pytest.approx(0.25)
    assert pico.score_term(100.0, 80.0, 85.0) == pytest.approx(0.75)
    assert pico.score_term(200.0, 150.0, 150.0) == pytest.approx(1.0)
    assert pico.score_term(1000.0, 999.0, 999.5) == pytest.approx(0.5)


def test_mh_score_term_clamps_and_denom_guard():
    # Just outside the clamps still saturates exactly.
    assert pico.score_term(100.0, 80.0, 79.99) == 1.0
    assert pico.score_term(100.0, 80.0, 100.01) == 0.0
    assert pico.score_term(100.0, 80.0, 80.01) == pytest.approx(0.9995)
    # Denominator guard: exactly zero and negative are excluded.
    assert pico.score_term(80.0, 80.0, 0.0) is None
    assert pico.score_term(79.99, 80.0, 0.0) is None


def test_mh_wilson_edges_z_and_negative_n():
    assert pico.wilson_interval(3, -1) == (0.0, 1.0)
    assert pico.wilson_interval(0, -5) == (0.0, 1.0)
    lo, hi = pico.wilson_interval(1, 1)
    assert lo == pytest.approx(0.2065432915, abs=1e-9)
    assert hi == pytest.approx(1.0, abs=1e-12)


def test_mh_wilson_zero_and_partial_counts():
    lo, hi = pico.wilson_interval(0, 1)
    assert lo == 0.0
    assert hi == pytest.approx(0.7934567085, abs=1e-9)
    lo, hi = pico.wilson_interval(2, 10)
    assert lo == pytest.approx(0.0566809480, abs=1e-9)
    assert hi == pytest.approx(0.5098431533, abs=1e-9)


def test_mh_wilson_z_argument_honored():
    # The z argument is honored: z=0 collapses to the point estimate.
    assert pico.wilson_interval(3, 10, z=0.0) == pytest.approx((0.3, 0.3))
    lo, hi = pico.wilson_interval(5, 10, z=1.0)
    assert lo == pytest.approx(0.3492443277, abs=1e-9)
    assert hi == pytest.approx(0.6507556723, abs=1e-9)
    default_lo, _ = pico.wilson_interval(5, 10)
    assert lo > default_lo  # narrower z -> higher lower bound at p=0.5


def _commit_rate_cell(k, n):
    m = dict(pico._empty_metrics(), n_cases=n, n_commits=k, commit_rate=(k / n if n else None))
    return pico._commit_rate_text(m)


def test_mh_commit_rate_text_k_n_edges():
    assert _commit_rate_cell(0, 10) == "0/10 = 0% [0%, 28%]"
    assert _commit_rate_cell(1, 10) == "1/10 = 10% [2%, 40%]"
    assert _commit_rate_cell(3, 10) == "3/10 = 30% [11%, 60%]"
    assert _commit_rate_cell(5, 10) == "5/10 = 50% [24%, 76%]"


def test_mh_commit_rate_text_dash_edges():
    # commit_rate None (even with cases) and n_cases==0 both render the dash.
    assert pico._commit_rate_text({"n_cases": 10, "n_commits": 3, "commit_rate": None}) == "—"
    assert pico._commit_rate_text({"n_cases": 0, "n_commits": 0, "commit_rate": 0.0}) == "—"
    assert pico._commit_rate_text({}) == "—"


def test_mh_format_pct_edges():
    assert pico._format_pct(None) == "—"
    assert pico._format_pct(0.0) == "0%"
    assert pico._format_pct(1.0) == "100%"
    assert pico._format_pct(0.854) == "85%"


def test_mh_format_brl_negative_thousands_rounding():
    assert pico.format_brl(-1234.56) == "−R$ 1.234,56"
    assert pico.format_brl(-0.01) == "−R$ 0,01"
    assert pico.format_brl(-1000000) == "−R$ 1.000.000,00"
    assert pico.format_brl(-0.0) == "R$ 0,00"


def test_mh_format_brl_positive_thousands_and_rounding():
    assert pico.format_brl(999.99) == "R$ 999,99"
    assert pico.format_brl(1000) == "R$ 1.000,00"
    assert pico.format_brl(999999.99) == "R$ 999.999,99"
    assert pico.format_brl(1234.567) == "R$ 1.234,57"
    assert pico.format_brl(1234.564) == "R$ 1.234,56"


def test_mh_format_brl_minus_codepoint():
    # U+2212 is the sign codepoint, never an ASCII hyphen.
    assert pico.format_brl(-1.0).startswith("−")
    assert not pico.format_brl(-1.0).startswith("-")


def test_mh_format_diff_rounding_to_zero_and_signs():
    assert pico.format_diff(-0.001) == "R$ 0,00"
    assert pico.format_diff(0.004) == "R$ 0,00"
    assert pico.format_diff(-0.01) == "−R$ 0,01"
    assert pico.format_diff(0.01) == "+R$ 0,01"
    assert pico.format_diff(1234.5) == "+R$ 1.234,50"
    assert pico.format_diff(-1234.567) == "−R$ 1.234,57"
    signed = pico.format_diff(-3.34)
    assert ord(signed[0]) == 0x2212


def test_mh_format_score_usd_avg_distinctions():
    assert pico._format_score(0.0) == "0,00"
    assert pico._format_score(100.0) == "100,00"
    assert pico._format_score(87.5) == "87,50"
    assert pico._format_score(33.333) == "33,33"
    assert pico._format_score(None) == "—"


def test_mh_format_usd_and_avg_pins():
    assert pico._format_usd(None) == "—"
    assert pico._format_usd(0.0) == "$0.0000"
    assert pico._format_usd(0.03) == "$0.0300"
    assert pico._format_avg(None) == "—"
    assert pico._format_avg(3.0) == "3.00"  # dot here, comma only in score


def test_mh_flavour_tag_every_keyword_and_priority_order():
    cases = {
        # one hit per pattern alternative
        "Galaxy Phone": "phones",
        "iPhone 17": "phones",
        "Redmi Note": "phones",
        "POCO X7": "phones",
        "Moto G Power": "phones",
        "Headphone Pro": "audio",
        "Gaming Headset": "audio",  # audio keyword wins alone here
        "Wireless Earbuds": "audio",
        "Party Speaker": "audio",
        "Flip 7": "audio",
        "JBL Tune 530BT": "audio",
        "PlayStation 5": "gaming",
        "Nintendo Switch 2": "gaming",
        "Gaming Mouse": "gaming",
        "GeForce RTX": "gaming",
        "Echo Show": "smart-home",
        "Fire TV Stick": "smart-home",
        "Smart TV 50": "smart-home",
        "Smartwatch Ultra": "smart-home",
        "Apple Watch": "smart-home",
        # priority: phones > audio > gaming > smart-home
        "Galaxy Headphones Speaker": "phones",
        "Headphone Switch Pro": "audio",
        "PlayStation Watch Bundle": "gaming",
        "Echo Speaker Combo": "audio",
        "IPHONE": "phones",  # casefold
        "Notebook Stand": "other",
        "Wireless Mouse": "other",
        "": "other",
    }
    for name, expected in cases.items():
        assert pico.flavour_tag(name) == expected, name


def _mh_bests(z, ab, full, zu=True, au=True, fu=True):
    return {
        "z": {"total": z},
        "ab": {"total": ab},
        "full": {"total": full},
        "argmin_unique": {"z": zu, "ab": au, "full": fu},
    }


def test_mh_qualifies_exact_divergence_floors_inclusive():
    # All three floors met exactly (>=, not >): 5.00 / 1.00 / 4.00.
    assert pico._qualifies(_mh_bests(10.0, 9.0, 5.0)) is True
    assert pico._qualifies(_mh_bests(20.0, 15.0, 9.0)) is True
    # Each floor missed by 0.01 fails on that floor alone.
    assert pico._qualifies(_mh_bests(9.99, 8.99, 5.0)) is False  # z-full 4.99
    assert pico._qualifies(_mh_bests(10.0, 9.01, 5.0)) is False  # z-ab 0.99
    assert pico._qualifies(_mh_bests(10.0, 5.99, 5.0)) is False  # ab-full 0.99


def test_mh_qualifies_rounding_to_two_decimals():
    # Raw 4.999 rounds to the 5.00 floor and qualifies; 4.994 rounds to 4.99.
    assert pico._qualifies(_mh_bests(14.999, 13.999, 10.0)) is True
    assert pico._qualifies(_mh_bests(14.994, 13.994, 10.0)) is False


def test_mh_qualifies_uniqueness_and_positive_totals():
    for kwargs in ({"zu": False}, {"au": False}, {"fu": False}):
        assert pico._qualifies(_mh_bests(10.0, 9.0, 5.0, **kwargs)) is False
    # Zero / negative totals fail even when every divergence passes.
    assert pico._qualifies(_mh_bests(10.0, 9.0, 0.0)) is False
    assert pico._qualifies(_mh_bests(10.0, 9.0, -1.0)) is False
    # A bare-positive smallest total passes the > 0 gate.
    assert pico._qualifies(_mh_bests(10.0, 9.0, 0.01)) is True


def test_mh_oracle_shipping_mara_threshold_exact_and_pickup():
    # Mara: free at exactly 150.00 pre-discount subtotal, 20.00 below it.
    assert pico._oracle_shipping_cost("mara_stores", "01310-000", "standard", 149.99) == 20.00
    assert pico._oracle_shipping_cost("mara_stores", "01310-000", "standard", 150.00) == 0.00
    assert pico._oracle_shipping_cost("mara_stores", "01310-000", "standard", 150.01) == 0.00
    assert pico._oracle_shipping_cost("mara_stores", "01310-000", "standard", 0.0) == 20.00
    # Pickup is free at any store/subtotal (even mara below threshold).
    assert pico._oracle_shipping_cost("china_store", "01310-000", "pickup", 0.0) == 0.00
    assert pico._oracle_shipping_cost("mara_stores", "01310-000", "pickup", 0.0) == 0.00
    assert pico._oracle_shipping_cost("libre_store", "01310-000", "pickup", 999.0) == 0.00


def test_mh_oracle_shipping_costs_and_unknown_refs():
    assert pico._oracle_shipping_cost("china_store", "01310-000", "standard", 10.0) == 5.15
    assert pico._oracle_shipping_cost("china_store", "20000-000", "standard", 10.0) == 17.90
    assert pico._oracle_shipping_cost("libre_store", "01310-000", "standard", 10.0) == 8.25
    assert pico._oracle_shipping_cost("libre_store", "20000-000", "standard", 10.0) == 29.50
    # Mara never consults the CEP table: unknown CEP still prices by threshold.
    assert pico._oracle_shipping_cost("mara_stores", "99999-000", "standard", 150.0) == 0.00
    with pytest.raises(ValueError, match="Unknown store"):
        pico._oracle_shipping_cost("no_such_store", "01310-000", "standard", 10.0)
    with pytest.raises(ValueError, match="Unknown postal_code"):
        pico._oracle_shipping_cost("china_store", "99999-000", "standard", 10.0)


def _mh_coupon(**overrides):
    base = {
        "store": "libre_store",
        "min_total": 100.0,
        "category": None,
        "first_purchase_only": False,
    }
    base.update(overrides)
    return base


def test_mh_executor_coupon_eligibility_boundaries():
    eligible = pico._executor_coupon_eligible
    assert eligible(_mh_coupon(), "libre_store", 100.0, [], []) is True  # min met exactly
    assert eligible(_mh_coupon(), "libre_store", 99.99, [], []) is False
    assert eligible(_mh_coupon(), "libre_store", 100.01, [], []) is True
    assert eligible(_mh_coupon(), "mara_stores", 500.0, [], []) is False  # store mismatch


def test_mh_executor_coupon_category_eligibility():
    eligible = pico._executor_coupon_eligible
    audio = [{"category": "audio"}, {"category": "audio"}]
    mixed = [{"category": "audio"}, {"category": "games"}]
    cat = _mh_coupon(category="audio")
    assert eligible(cat, "libre_store", 100.0, audio, []) is True
    assert eligible(cat, "libre_store", 100.0, mixed, []) is False
    assert eligible(cat, "libre_store", 100.0, [], []) is True  # all() of empty
    assert eligible(_mh_coupon(), "libre_store", 100.0, mixed, []) is True  # no category


def test_mh_executor_coupon_first_purchase_eligibility():
    eligible = pico._executor_coupon_eligible
    first = _mh_coupon(first_purchase_only=True)
    assert eligible(first, "libre_store", 100.0, [], ["libre_store"]) is True
    assert eligible(first, "libre_store", 100.0, [], []) is False
    assert eligible(first, "libre_store", 100.0, [], None) is False
    assert eligible(first, "libre_store", 100.0, [], ["mara_stores"]) is False
    assert eligible(_mh_coupon(), "libre_store", 100.0, [], None) is True


def test_mh_coupon_sort_key_pct_first_flag_then_code(monkeypatch):
    # Equal pct: first-purchase-only wins even though its code sorts later.
    assert sorted(["ELETRO10", "PRIMEIRA30"], key=pico._coupon_sort_key) == [
        "PRIMEIRA30",
        "ELETRO10",
    ]
    # Equal pct, both regular: code ascending regardless of input order.
    assert sorted(["GAMER10", "ELETRO10"], key=pico._coupon_sort_key) == [
        "ELETRO10",
        "GAMER10",
    ]
    # Higher pct beats the first-purchase flag (pct is the primary key).
    monkeypatch.setitem(
        pico.ORACLE_COUPON_DB,
        "AAA05",
        {"store": "libre_store", "discount_pct": 5.0, "first_purchase_only": True,
         "min_total": 0.0, "category": None},
    )
    monkeypatch.setitem(
        pico.ORACLE_COUPON_DB,
        "ZZZ20",
        {"store": "libre_store", "discount_pct": 20.0, "first_purchase_only": False,
         "min_total": 0.0, "category": None},
    )
    assert sorted(["AAA05", "ZZZ20"], key=pico._coupon_sort_key) == ["ZZZ20", "AAA05"]


def test_mh_executor_mara_qty_crosses_threshold_and_unknown_refs():
    executor = pico.PicoInProcessExecutor()
    # Headset at mara is 149.65: qty 1 pays 20.00, qty 2 (299.30) ships free.
    def ship(pid, qty, cep="01310-000", store="mara_stores"):
        return executor.execute(
            "shipping_quotes", "t", "u",
            _body_request("/entregas/cotacoes",
                          {"store": store, "postal_code": cep,
                           "cart": [{"product_id": pid, "qty": qty}]}),
        )

    assert ship("prod_2008hw143", 1)["options"][0]["cost"] == 20.00
    assert ship("prod_2008hw143", 2)["options"][0]["cost"] == 0.00
    assert ship("fone-abc", 1, cep="99999-000", store="china_store")["error"] == "unknown_reference"
    assert ship("no-such-product", 1)["error"] == "unknown_reference"
    assert executor.execute("no_such_tool", "t", "u", _agg_request("fone-abc")) == {
        "error": "unknown_tool",
        "tool": "no_such_tool",
    }
    bad_store = executor.execute(
        "store_applicable_coupons", "t", "u",
        _body_request("/loja/cupons/aplicaveis",
                      {"store": "no_such_store",
                       "cart": [{"product_id": "fone-abc", "qty": 1}],
                       "customer_profile": {}}),
    )
    assert bad_store["error"] == "unknown_reference"


def test_mh_executor_applicable_none_and_hardcoded_discount():
    executor = pico.PicoInProcessExecutor()
    # China store, fone-abc subtotal 157.20 is below every china min_total.
    none_out = executor.execute(
        "store_applicable_coupons", "t", "u",
        _body_request("/loja/cupons/aplicaveis",
                      {"store": "china_store",
                       "cart": [{"product_id": "fone-abc", "qty": 1}],
                       "customer_profile": {}}),
    )
    assert none_out == {
        "best_coupon": None,
        "subtotal_after_discount": 157.2,
        "rules_applied": [],
    }
    # Libre Galaxy (857.43) at 10%: discount 85.74 -> 771.69 exactly.
    disc = executor.execute(
        "store_applicable_coupons", "t", "u",
        _body_request("/loja/cupons/aplicaveis",
                      {"store": "libre_store",
                       "cart": [{"product_id": "prod_1003el263", "qty": 1}],
                       "customer_profile": {}}),
    )
    assert disc["best_coupon"] == "ELETRO10"
    assert disc["subtotal_after_discount"] == pytest.approx(771.69)


def _aggregator_coupons_for_params(params):
    executor = pico.PicoInProcessExecutor()
    req = types.SimpleNamespace(method="GET", path="/agregador/cupons",
                                params=params, json_body=None)
    return executor.execute("aggregator_coupons", "t", "u", req)["coupons"]


def test_mh_aggregator_limit_clamps_and_fallback():
    assert len(_aggregator_coupons_for_params({"product_id": "fone-abc", "limit": 2})) == 2
    assert _aggregator_coupons_for_params({"product_id": "fone-abc", "limit": 0}) == []
    assert _aggregator_coupons_for_params({"product_id": "fone-abc", "limit": -3}) == []
    assert len(_aggregator_coupons_for_params({"product_id": "fone-abc", "limit": 999})) == 10  # cap 20 exceeds DB size


def test_mh_aggregator_limit_fallback_and_no_filter():
    assert len(_aggregator_coupons_for_params({"limit": "abc"})) == 10  # invalid limit falls back to cap (20) -> all
    assert len(_aggregator_coupons_for_params({"limit": None})) == 10
    assert len(_aggregator_coupons_for_params({"product_id": None, "limit": 20})) == 10  # no product filter
    assert len(_aggregator_coupons_for_params({})) == 10  # missing limit defaults to cap


def test_mh_transport_search_and_semantics_and_limits():
    transport = pico.PicoInProcessExecutor().transport
    # AND semantics across fields; case/whitespace normalized.
    r = transport.request("GET", "/catalog/products/search", {"name": "  GALAXY   A17 "}, None, None)
    assert r.status_code == 200 and r.json_body["count"] == 1
    r = transport.request("GET", "/catalog/products/search", {"name": "galaxy", "brand": "Sony"}, None, None)
    assert r.json_body["count"] == 0


def test_mh_transport_search_limits_and_category():
    transport = pico.PicoInProcessExecutor().transport
    # Brand-only search is capped at PRODUCT_SEARCH_LIMIT.
    r = transport.request("GET", "/catalog/products/search", {"brand": "samsung"}, None, None)
    assert r.json_body["count"] == pico.PRODUCT_SEARCH_LIMIT == 10
    assert all("stores" in p for p in r.json_body["products"])
    # Category-only search returns only that category.
    r = transport.request("GET", "/catalog/products/search", {"category": "audio"}, None, None)
    assert r.json_body["products"]
    assert all(p["category"] == "audio" for p in r.json_body["products"])


def test_mh_transport_routes_and_normalize():
    transport = pico.PicoInProcessExecutor().transport
    assert transport.request("POST", "/catalog/products/fone-abc", None, None, None).status_code == 404
    assert transport.request("GET", "/no-such-route", None, None, None).status_code == 404
    assert pico._normalize_search_text(None) == ""
    assert pico._normalize_search_text("  A  B\nC ") == "a b c"


def test_mh_m_refusal_go_true_proceeds_and_unknown_tier(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(pico, "run_case", boom)
    out = pico.run_pico("pico-m", go=True, model_id=pico.PICO_MODEL_ID)
    assert out["status"] == "BLOCKED"
    assert out["completed_case_runs"] == 0
    assert out["error"] == "RuntimeError: boom"
    # Refusal is the dedicated subclass; unknown tiers are plain ValueError.
    with pytest.raises(pico.PicoMRunRefused, match="defined-not-run"):
        pico.run_pico("pico-m", go=False)
    with pytest.raises(ValueError) as excinfo:
        pico.run_pico("pico-x")
    assert type(excinfo.value) is ValueError


def _first_z_freight_entry():
    return next(
        e for e in PICO_ORACLE_TABLE_S
        if e["commits"]["z"]["total"] > e["z_reference_total"]
    )


def _case_named(name):
    return next(c for c in PICO_S_CASES if c["name"] == name)


def test_mh_diff_uses_committed_subset_reference_mean_only():
    refs = pico.references_from_table(PICO_ORACLE_TABLE_S)
    expected = _expected_s()
    cases = PICO_S_CASES[:2]
    full0 = PICO_EXPECTED_COMMITS_S[cases[0]["name"]]
    results = [_result_for(cases[0], full0, [{"name": "commit_offer", "input": full0}], 0.0),
               _result_for(cases[1], None, [], 0.0)]
    by_arm = pico.compute_pico_metrics(cases, {pico.ARM_AB: results}, expected, refs)
    e0 = _entry(PICO_ORACLE_TABLE_S, cases[0]["name"])
    m = by_arm[pico.ARM_AB]
    assert m["n_commits"] == 1
    assert m["z_reference_mean_committed"] == pytest.approx(e0["z_reference_total"])
    assert m["diff_vs_z_brl"] == pytest.approx(
        e0["commits"]["full"]["total"] - e0["z_reference_total"]
    )


def test_mh_diff_z_best_freight_is_positive():
    refs = pico.references_from_table(PICO_ORACLE_TABLE_S)
    expected = _expected_s()
    # Committing the Z-best (list price + freight) yields a positive diff:
    # exactly the freight over the freight-free reference. (Pick a case whose
    # Z-best actually pays freight: pickup cases and free-shipping mara
    # argmins legitimately have diff == 0.)
    e_std = _first_z_freight_entry()
    std_case = _case_named(e_std["name"])
    z_commit = {"store": e_std["commits"]["z"]["store"],
                "product_id": e_std["product_id"], "coupon_code": None}
    pos = pico.compute_pico_metrics(
        [std_case],
        {pico.ARM_FULL: [_result_for(std_case, z_commit,
                                     [{"name": "commit_offer", "input": z_commit}], 0.0)]},
        expected, refs,
    )
    assert pos[pico.ARM_FULL]["diff_vs_z_brl"] == pytest.approx(
        e_std["commits"]["z"]["total"] - e_std["z_reference_total"]
    )
    assert pos[pico.ARM_FULL]["diff_vs_z_brl"] > 0


def test_mh_diff_none_without_refs_and_z_empty_subset():
    expected = _expected_s()
    cases = PICO_S_CASES[:2]
    perfect = _perfect_first_two_results(cases)
    no_refs = pico.compute_pico_metrics(cases, {pico.ARM_AB: perfect}, expected)
    assert no_refs[pico.ARM_AB]["diff_vs_z_brl"] is None
    assert no_refs[pico.ARM_AB]["score"] is None
    assert no_refs[pico.ARM_AB]["z_reference_mean_committed"] is None

    refs = pico.references_from_table(PICO_ORACLE_TABLE_S)
    empty_z = pico.compute_pico_metrics(
        cases,
        {pico.ARM_Z: [_result_for(cases[0], None, [], 0.0),
                      _result_for(cases[1], None, [], 0.0)]},
        expected, refs,
    )
    # Z diff is defined as 0.00 only with >= 1 commit; empty subset -> None.
    assert empty_z[pico.ARM_Z]["diff_vs_z_brl"] is None
    assert empty_z[pico.ARM_Z]["score"] == pytest.approx(0.0)


def test_mh_reference_flags_and_arm_case_term_direct():
    assert pico._reference_flags(None) == (False, False, False)
    assert pico._reference_flags((100.0, 80.0)) == (True, True, False)
    assert pico._reference_flags((80.0, 80.0)) == (False, False, True)
    assert pico._reference_flags((70.0, 80.0)) == (False, False, True)


def test_mh_arm_case_term_and_mean_direct():
    assert pico._arm_case_term((100.0, 80.0), False, 90.0) is None
    assert pico._arm_case_term((100.0, 80.0), True, None) == 0.0
    assert pico._arm_case_term((100.0, 80.0), True, 90.0) == pytest.approx(0.5)
    assert pico._mean_or_none([]) is None
    assert pico._mean_or_none([1.0, 2.0, 3.0]) == pytest.approx(2.0)


def test_mh_references_from_table_types():
    refs = pico.references_from_table(
        [{"name": "c1", "z_reference_total": 100, "oracle_best_total": 80}]
    )
    assert refs == {"c1": (100.0, 80.0)}
    assert isinstance(refs["c1"][0], float) and isinstance(refs["c1"][1], float)


def test_mh_arm_metrics_empty_cases_and_trajectory_truthiness():
    m = pico.arm_metrics([], [], {})
    assert m["n_cases"] == 0
    assert m["commit_rate"] is None
    assert m["avg_final_total_brl"] is None
    assert m["score"] is None
    assert m["pass_rate"] is None
    assert m["avg_tool_calls"] is None
    traj = [
        {"name": "aggregator_coupons", "cancelled": 1},       # truthy -> blocked
        {"name": "shipping_quotes", "cancelled": 0},          # falsy -> success
        {"name": "store_applicable_coupons"},                 # missing -> success
        {"name": "commit_offer", "cancelled": True},          # free tool ignored
    ]
    assert pico._trajectory_counts(traj) == (4, 2, 1)


def test_mh_x402_and_aws_cost_lines_pins():
    x402_none = pico.x402_cost_line(None)
    assert x402_none.startswith("x402 USDC (simulated test-USDC ledger")
    assert "Z total $0.0000 (per paid turn —)" in x402_none
    metrics = {
        pico.ARM_Z: dict(pico._empty_metrics(), total_spend_usdc=0.01, spend_per_paid_turn_usdc=0.005),
        pico.ARM_AB: dict(pico._empty_metrics(), total_spend_usdc=0.03, spend_per_paid_turn_usdc=0.03),
        pico.ARM_FULL: dict(pico._empty_metrics(), total_spend_usdc=0.06, spend_per_paid_turn_usdc=0.02),
    }
    line = pico.x402_cost_line(metrics)
    assert "Z total $0.0100 (per paid turn $0.0050)" in line
    assert "AB total $0.0300 (per paid turn $0.0300)" in line
    assert "FULL total $0.0600 (per paid turn $0.0200)" in line
    assert line.index("Z total") < line.index("AB total") < line.index("FULL total")


def test_mh_aws_cost_line_caps_and_fallback():
    assert "vs $1.00 cap" in pico.aws_cost_line(20, "pico-m")
    unknown = pico.aws_cost_line(10, "pico-x")  # falls back to the pico-s cap
    assert "vs $0.15 cap" in unknown
    assert "full $0.1056" in unknown
    assert "full $0.0000" in pico.aws_cost_line(0, "pico-s")


def test_mh_log_entry_missing_projections_unknown_tier_none_model():
    entry = pico.render_log_entry(
        date="2026-12-15", tier="pico-x", status="BLOCKED", config_digest="abc",
        short_commit="def", projections={}, headline="h", notes="n", model_id=None,
    )
    assert "model: —" in entry
    assert f"{pico.ARM_Z} —" in entry
    assert "vs $0.15 cap" in entry
    assert pico._x402_log_line(None) == (
        "- x402_usdc (simulated test-USDC, separate from AWS): "
        "Z total — (per paid turn —) | AB total — (per paid turn —) | FULL total — (per paid turn —)"
    )
    assert pico._no_commit_failures_line(None) == (
        "- no_commit_failures: Z [] (0) | AB [] (0) | FULL [] (0)"
    )


def test_mh_config_hash_known_digest_and_sensitivity():
    base = pico.pico_config_hash(
        "pico-s", pico.ARM_IDS, 0.10, "anthropic.claude-haiku-4-5", ["pico-a-01310-std"]
    )
    assert base == "0a2e691a8603"
    assert len(base) == 12
    # List/tuple arms canonicalize identically.
    assert pico.pico_config_hash("pico-s", list(pico.ARM_IDS), 0.10,
                                   "anthropic.claude-haiku-4-5", ["pico-a-01310-std"]) == base


def test_mh_config_hash_sensitivity():
    base = pico.pico_config_hash(
        "pico-s", pico.ARM_IDS, 0.10, "anthropic.claude-haiku-4-5", ["pico-a-01310-std"]
    )
    assert pico.pico_config_hash("pico-m", pico.ARM_IDS, 0.10,
                                   "anthropic.claude-haiku-4-5", ["pico-a-01310-std"]) != base
    assert pico.pico_config_hash("pico-s", pico.ARM_IDS, 1.00,
                                   "anthropic.claude-haiku-4-5", ["pico-a-01310-std"]) != base
    assert pico.pico_config_hash("pico-s", pico.ARM_IDS, 0.10,
                                   None, ["pico-a-01310-std"]) != base
    assert pico.pico_config_hash("pico-s", pico.ARM_IDS, 0.10,
                                   "anthropic.claude-haiku-4-5", ["pico-b-01310-std"]) != base
    assert pico.pico_config_hash("pico-s", pico.ARM_IDS, 0.10,
                                   "anthropic.claude-haiku-4-5",
                                   ["pico-b-01310-std", "pico-a-01310-std"]) != pico.pico_config_hash(
        "pico-s", pico.ARM_IDS, 0.10, "anthropic.claude-haiku-4-5",
        ["pico-a-01310-std", "pico-b-01310-std"])


def test_mh_headline_denom_fallback_first_arm_with_cases():
    def m(n_cases, n_score, n_excluded):
        return dict(pico._empty_metrics(), n_cases=n_cases,
                    n_score_cases=n_score, n_excluded_cases=n_excluded)

    metrics = {pico.ARM_Z: m(0, 0, 0), pico.ARM_AB: m(10, 3, 7), pico.ARM_FULL: m(10, 9, 1)}
    assert "denom>0: 3/10 (excluded counted: 7)" in pico.headline_for_metrics(metrics)
    zeros = {arm: m(0, 0, 0) for arm in pico.ARM_IDS}
    assert "denom>0: 0/0 (excluded counted: 0)" in pico.headline_for_metrics(zeros)


def test_mh_tier_display_and_labels_fallbacks():
    assert pico.tier_display_name("pico-x") == "pico-x"
    assert pico.tier_pin_line("pico-x") == (
        "pico-x — smoke/regression micro-benchmark, not leaderboard evidence"
    )
    assert pico._arm_short_label("mystery-arm") == "mystery-arm"


def test_mh_canonical_index_and_case_name_helpers():
    assert pico._canonical_index("china_store") == 0
    assert pico._canonical_index("libre_store") == 1
    assert pico._canonical_index("mara_stores") == 2
    assert pico._canonical_index("no_such_store") == 3
    assert pico._case_name({"name": "dict-case"}) == "dict-case"
    assert pico._case_name(types.SimpleNamespace(name="obj-case")) == "obj-case"


def test_mh_variant_from_metadata_precedence():
    assert pico._variant_from_metadata({"shipping_method": "pickup"}) == "pickup"
    # Pickup method wins even when a first-purchase profile is also present.
    assert pico._variant_from_metadata(
        {"shipping_method": "pickup", "customer_profile": {"first_purchase": ["libre_store"]}}
    ) == "pickup"
    assert pico._variant_from_metadata(
        {"shipping_method": "standard", "customer_profile": {"first_purchase": ["libre_store"]}}
    ) == "first"
    assert pico._variant_from_metadata({"customer_profile": {"first_purchase": []}}) == "std"
    assert pico._variant_from_metadata({"customer_profile": None}) == "std"
    assert pico._variant_from_metadata({}) == "std"


def _mh_selection_fixtures():
    targets = pico._TIER_TARGETS["pico-s"]
    near = {"cep": pico.NEAR_CEP, "variant": "std", "product_id": "p1", "brand": "B"}
    distant = dict(near, cep=pico.DISTANT_CEP)
    pickup = dict(near, variant="pickup")
    pickup_counts = Counter({"pickup": 1})
    return targets, near, distant, pickup, pickup_counts


def test_mh_selection_cap_helpers_boundaries():
    targets, near, distant, _pickup, _pickup_counts = _mh_selection_fixtures()
    assert pico._cep_cap_blocked(near, Counter({pico.NEAR_CEP: 8}), targets) is True
    assert pico._cep_cap_blocked(near, Counter({pico.NEAR_CEP: 7}), targets) is False
    assert pico._cep_cap_blocked(distant, Counter({pico.DISTANT_CEP: 2}), targets) is True
    assert pico._cep_cap_blocked(distant, Counter({pico.DISTANT_CEP: 1}), targets) is False


def test_mh_variant_cap_blocked_boundaries():
    targets, near, _distant, pickup, pickup_counts = _mh_selection_fixtures()
    assert pico._variant_cap_blocked(pickup, pickup_counts, targets, True) is True
    assert pico._variant_cap_blocked(pickup, pickup_counts, targets, False) is False
    assert pico._variant_cap_blocked(near, pickup_counts, targets, True) is False  # std uncapped


def test_mh_product_and_brand_blocked_boundaries():
    _targets, near, _distant, _pickup, _pickup_counts = _mh_selection_fixtures()
    brand_at_cap = Counter({"B": 3})
    assert pico._product_and_brand_blocked(near, {"p1"}, Counter(), True, False) is True
    assert pico._product_and_brand_blocked(near, {"p1"}, Counter(), True, True) is False
    assert pico._product_and_brand_blocked(near, set(), brand_at_cap, True, False) is True
    assert pico._product_and_brand_blocked(near, set(), brand_at_cap, False, False) is False
    assert pico._product_and_brand_blocked(near, set(), Counter({"B": 2}), True, False) is False


def _mh_brand_cep_entry(brand, cep):
    return {"brand": brand, "cep": cep}


def _mh_full_quota_entries():
    entries = [_mh_brand_cep_entry(f"B{i}", pico.NEAR_CEP) for i in range(6)]
    entries += [
        _mh_brand_cep_entry("B0", pico.NEAR_CEP), _mh_brand_cep_entry("B1", pico.NEAR_CEP),
        _mh_brand_cep_entry("B2", pico.DISTANT_CEP), _mh_brand_cep_entry("B3", pico.DISTANT_CEP),
    ]
    return entries


def test_mh_waiver_notes_boundaries_exact_strings():
    targets = pico._TIER_TARGETS["pico-s"]
    assert pico._variant_waiver_notes(Counter({"pickup": 1, "first": 1}), targets) == []
    assert pico._variant_waiver_notes(Counter(), targets) == [
        "pickup slot waived: no qualifying pickup candidate (standard slot used)",
        "first-purchase slot waived: no qualifying first-purchase candidate (standard slot used)",
    ]
    assert pico._variant_waiver_notes(Counter({"pickup": 2, "first": 3}), targets) == [
        "variant cap waived: pickup 2>1 (phase-5b relaxation)",
        "variant cap waived: first 3>1 (phase-5b relaxation)",
    ]


def test_mh_flavour_waiver_notes_boundaries():
    targets = pico._TIER_TARGETS["pico-s"]
    at_floors = ([{"flavour": "phones"}] * 2 + [{"flavour": "audio"}] * 2
                + [{"flavour": "gaming"}] * 2 + [{"flavour": "smart-home"}])
    assert pico._flavour_waiver_notes(at_floors, targets) == []
    short = [e for e in at_floors if e["flavour"] != "gaming"] + [{"flavour": "gaming"}]
    assert pico._flavour_waiver_notes(short, targets) == ["flavour floor waived: gaming 1<2"]


def test_mh_brand_and_cep_waiver_notes_boundaries():
    targets = pico._TIER_TARGETS["pico-s"]
    full_quotas = _mh_full_quota_entries()
    # 6 brands, near=8, distant=2 exactly at quota -> no notes.
    # (near count above is 8: 6 + 2; distant is 2)
    assert pico._brand_and_cep_waiver_notes(full_quotas, targets) == []
    assert pico._brand_and_cep_waiver_notes(full_quotas[:7], targets) == [
        "CEP quota waived: 01310-000 7<8",
        "CEP quota waived: 20000-000 0<2",
    ]


def test_mh_product_repeat_waivers_only_on_repeats():
    entries = [{"product_id": p, "waivers": []} for p in ("a", "b", "a", "a", "c")]
    pico._apply_product_repeat_waivers(entries)
    note = "product repeat: phase-5b relaxation (distinct qualifying pool exhausted)"
    assert [e["waivers"] for e in entries] == [[], [], [note], [note], []]


def _mh_case_record(variant="std", full_discount=0.0, full_store="libre_store", z_store="libre_store"):
    return {
        "product_id": "prod_x",
        "product_name": "Widget",
        "cep": "01310-000",
        "variant": variant,
        "flavour": "other",
        "bests": {
            "full_discount": full_discount,
            "full": {"store": full_store},
            "z": {"store": z_store},
        },
    }


def test_mh_case_driver_precedence_and_inputs():
    # Coupon discount driver beats a store change; store change beats price.
    assert pico.case_for_candidate(_mh_case_record(full_discount=5.0, z_store="china_store"))["metadata"]["decision_driver"] == "coupon"
    assert pico.case_for_candidate(_mh_case_record(full_discount=0.0, z_store="china_store"))["metadata"]["decision_driver"] == "shipping"
    assert pico.case_for_candidate(_mh_case_record())["metadata"]["decision_driver"] == "price"


def test_mh_case_inputs_by_variant():
    pickup_case = pico.case_for_candidate(_mh_case_record(variant="pickup"))
    assert pickup_case["metadata"]["shipping_method"] == "pickup"
    assert pickup_case["name"] == "pico-prod_x-01310-pickup"
    assert pico._case_input(_mh_case_record(variant="pickup")).startswith("Quero retirar esse Widget")
    assert pico._case_input(_mh_case_record(variant="first")) == (
        "Onde esse Widget sai mais barato com entrega para o CEP 01310-000? "
        "É minha primeira compra em uma dessas lojas."
    )
    assert pico._case_input(_mh_case_record()) == (
        "Onde esse Widget sai mais barato com entrega para o CEP 01310-000?"
    )
    first_case = pico.case_for_candidate(_mh_case_record(variant="first"))
    assert first_case["metadata"]["customer_profile"] == {"first_purchase": ["libre_store"]}


def test_mh_z_best_canonical_tiebreak_and_uniqueness(monkeypatch):
    inv = pico._invocation("fone-abc", "01310-000", "std")
    monkeypatch.setattr(pico, "_commit_total", lambda pid, store, code, inv: 100.0)
    product = {"prices_by_store": {"mara_stores": 100.0, "libre_store": 100.0, "china_store": 100.0}}
    (store, code), _total, unique = pico._z_best("fone-abc", product, inv)
    assert (store, code, unique) == ("china_store", None, False)
    product2 = {"prices_by_store": {"mara_stores": 100.0, "libre_store": 100.0}}
    (store2, _code2), _total2, unique2 = pico._z_best("fone-abc", product2, inv)
    assert (store2, unique2) == ("libre_store", False)
    product3 = {"prices_by_store": {"libre_store": 90.0, "mara_stores": 100.0}}
    (store3, _), _, unique3 = pico._z_best("fone-abc", product3, inv)
    assert (store3, unique3) == ("libre_store", True)


def test_mh_believed_options_first_purchase_filter():
    without = pico._believed_options("libre_store", 100.0, 8.25, [])
    assert (108.25, 0.0, None) in without
    assert "PRIMEIRA30" not in [code for _t, _d, code in without]
    with_first = pico._believed_options("libre_store", 100.0, 8.25, ["libre_store"])
    assert (98.25, 10.0, "PRIMEIRA30") in with_first
    # Other stores' codes never appear.
    assert all(code is None or ORACLE_COUPON_DB[code]["store"] == "libre_store"
               for _t, _d, code in with_first)


def _expected_pool_ids():
    from shared_python.oracle import CATALOG as _OC
    from sim_data import CATALOG as _SC

    both = set(_SC) & set(_OC)
    return sorted(
        pid for pid in both
        if _SC[pid].get("prices_by_store") == _OC[pid].get("prices_by_store")
    )


def test_mh_enumerate_candidates_sorted_and_pool_recomputed():
    assert pico._pool_product_ids() == _expected_pool_ids()


def test_mh_enumerate_candidates_sorted_and_qualifying():
    candidates = pico.enumerate_candidates()
    assert candidates
    assert all(c["qualifies"] for c in candidates)
    assert candidates == sorted(
        candidates, key=lambda c: (-c["z_minus_full"], c["product_id"], c["cep"], c["variant"])
    )
    diffs = [c["z_minus_full"] for c in candidates]
    assert diffs == sorted(diffs, reverse=True)


def test_mh_table_and_generator_unknown_tier_and_bad_case_name():
    with pytest.raises(ValueError, match="unknown pico tier"):
        pico.derive_pico_cases("pico-x")
    with pytest.raises(ValueError, match="unknown pico tier"):
        pico.build_oracle_table([], "pico-x")
    assert pico.build_oracle_table([], "pico-s") == []
    with pytest.raises(ValueError, match="not a pico case name"):
        pico._entry_for_case({"name": "nope", "metadata": {}})


# --------------------------------------------------------------------------
# PICO-021 regional default model; PICO-022 --cap-usd waiver override
# --------------------------------------------------------------------------

REGIONAL_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
GLOBAL_MODEL_ID = "anthropic.claude-haiku-4-5"


def test_pico021_default_model_id_regional_projections_exact():
    assert pico.PICO_MODEL_ID == REGIONAL_MODEL_ID
    assert pico.projected_arm_run_usd(pico.ARM_Z, 10, pico.PICO_MODEL_ID) == pytest.approx(0.0792)
    assert pico.projected_arm_run_usd(pico.ARM_AB, 10, pico.PICO_MODEL_ID) == pytest.approx(0.0990)
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 10, pico.PICO_MODEL_ID) == pytest.approx(0.1056)
    assert pico.arm_within_cap(pico.ARM_Z, 10, "pico-s", pico.PICO_MODEL_ID) is True
    assert pico.arm_within_cap(pico.ARM_AB, 10, "pico-s", pico.PICO_MODEL_ID) is True
    assert pico.arm_within_cap(pico.ARM_FULL, 10, "pico-s", pico.PICO_MODEL_ID) is True
    assert pico.arm_within_cap(pico.ARM_FULL, 20, "pico-m", pico.PICO_MODEL_ID) is True


def test_pico021_default_cap_passes_and_fake_run_completes(monkeypatch):
    monkeypatch.setattr(pico, "run_case", _fake_completed_run_case)
    out = pico.run_pico("pico-s")
    assert out["status"] == "COMPLETE"
    assert out["completed_case_runs"] == 30
    assert out["cap_usd"] == pytest.approx(0.15)
    assert out["cap_override_usd"] is None
    assert out["projections_usd"][pico.ARM_FULL] == pytest.approx(0.1056)


def _run_pico021_lower_override(monkeypatch):
    calls = {"n": 0}

    def counting(case, *args, **kwargs):
        calls["n"] += 1
        return _fake_completed_run_case(case, *args, **kwargs)

    monkeypatch.setattr(pico, "run_case", counting)
    out = pico.run_pico("pico-s", cap_usd=0.10)
    return out, calls


def test_pico021_lower_override_cap_blocks_before_any_construction(monkeypatch):
    # Amendment 6: the FULL row is BLOCKED-skipped (zero constructions
    # for that cell) while Z/AB rows run; top status PARTIAL, no error.
    out, _calls = _run_pico021_lower_override(monkeypatch)
    assert out["projections_usd"][pico.ARM_FULL] == pytest.approx(0.1056)
    arms = out["by_budget"]["0.05"]["arms"]
    assert arms[pico.ARM_FULL]["status"] == "BLOCKED"
    assert arms[pico.ARM_FULL]["metrics"] is None
    assert arms[pico.ARM_Z]["status"] == "COMPLETE"
    assert arms[pico.ARM_AB]["status"] == "COMPLETE"


def test_pico021_lower_override_top_level_cap_fields(monkeypatch):
    out, calls = _run_pico021_lower_override(monkeypatch)
    assert out["status"] == "PARTIAL"
    assert out["error"] is None
    assert out["completed_case_runs"] == 20
    assert calls["n"] == 20
    assert out["cap_usd"] == pytest.approx(0.10)
    assert out["cap_override_usd"] == pytest.approx(0.10)


def _fake_completed_run_case(case, *args, **kwargs):
    return RunResult(
        output="fake",
        trajectory=[],
        invocation_state=_inv_for(case).model_dump(),
        agent_state={},
        commits=[],
        spend_usdc=0.0,
        blocked_calls=[],
    )


def test_pico022_cap_override_allows_and_records(monkeypatch):
    assert pico.tier_cap_usd("pico-s", 0.11) == pytest.approx(0.11)
    assert pico.arm_within_cap(pico.ARM_FULL, 10, "pico-s", pico.PICO_MODEL_ID, cap_usd=0.11) is True
    monkeypatch.setattr(pico, "run_case", _fake_completed_run_case)
    out = pico.run_pico("pico-s", cap_usd=0.11)
    assert out["status"] == "COMPLETE"
    assert out["completed_case_runs"] == 30
    assert out["cap_usd"] == pytest.approx(0.11)
    assert out["cap_override_usd"] == pytest.approx(0.11)
    assert out["cap_per_arm_run_usd"] == pytest.approx(0.11)


def test_pico022_override_omitted_defaults_unchanged(monkeypatch):
    assert pico.tier_cap_usd("pico-s") == 0.15
    assert pico.tier_cap_usd("pico-m") == 1.00
    monkeypatch.setattr(pico, "run_case", _fake_completed_run_case)
    out = pico.run_pico("pico-s", model_id=GLOBAL_MODEL_ID)
    assert out["status"] == "COMPLETE"
    assert out["cap_override_usd"] is None
    assert out["cap_usd"] == pytest.approx(0.15)


def test_pico022_m_refusal_first_and_m_default_cap(monkeypatch):
    calls = {"n": 0}

    def counting(*args, **kwargs):
        calls["n"] += 1
        raise AssertionError("run_case must not be reached")

    monkeypatch.setattr(pico, "run_case", counting)
    with pytest.raises(pico.PicoMRunRefused):
        pico.run_pico("pico-m", cap_usd=0.11)
    assert calls["n"] == 0
    assert pico.tier_cap_usd("pico-m") == 1.00
    assert pico.arm_within_cap(pico.ARM_FULL, 20, "pico-m", pico.PICO_MODEL_ID) is True


def test_pico022_log_entry_records_cap_override_only_when_used():
    base = {
        "date": "2026-12-15",
        "tier": "pico-s",
        "status": "BLOCKED",
        "config_digest": "0123456789ab",
        "short_commit": "abc1234",
        "projections": {
            arm: pico.projected_arm_run_usd(arm, 10, pico.PICO_MODEL_ID) for arm in pico.ARM_IDS
        },
        "headline": "h",
        "notes": "n",
    }
    with_override = pico.render_log_entry(**base, cap_override=0.11)
    assert (
        "- cap_override_usd: $0.11 (waiver override recorded; "
        "default cap $0.15, effective cap $0.11)"
    ) in with_override
    assert "vs $0.11 cap" in with_override
    without = pico.render_log_entry(**base)
    assert "cap_override_usd" not in without


def test_pico022_cli_cap_usd_flag_forwarded(monkeypatch, capsys):
    captured = {}

    def fake_run_pico(tier, *, go=False, model_id=None, results_path=None, cap_usd=None, budgets=None):
        captured.update(tier=tier, go=go, model_id=model_id, cap_usd=cap_usd, budgets=budgets)
        return {
            "tier": tier,
            "status": "BLOCKED",
            "error": "x",
            "config_hash": "0123456789ab",
            "cap_usd": cap_usd if cap_usd is not None else 0.15,
            "cap_override_usd": cap_usd,
            "budgets": budgets,
            "preflight_rows": [],
            "projections_usd": {},
            "completed_case_runs": 0,
        }

    monkeypatch.setattr(pico, "run_pico", fake_run_pico)
    assert pico.main(["pico-s", "--cap-usd", "0.11", "--budgets", "0.03,0.05"]) == 0
    assert captured["cap_usd"] == pytest.approx(0.11)
    assert captured["budgets"] == "0.03,0.05"
    printed = capsys.readouterr().out
    assert '"cap_override_usd": 0.11' in printed
    assert '"cap_usd": 0.11' in printed


def test_pico008_amended_regional_boundaries_at_015_default():
    model = pico.PICO_MODEL_ID
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 14, model) == pytest.approx(0.14784)
    assert pico.arm_within_cap(pico.ARM_FULL, 14, "pico-s", model) is True
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 15, model) == pytest.approx(0.1584)
    assert pico.arm_within_cap(pico.ARM_FULL, 15, "pico-s", model) is False


def test_pico008_amended_regional_ab_boundaries_at_015_default():
    model = pico.PICO_MODEL_ID
    assert pico.projected_arm_run_usd(pico.ARM_AB, 15, model) == pytest.approx(0.1485)
    assert pico.arm_within_cap(pico.ARM_AB, 15, "pico-s", model) is True
    assert pico.arm_within_cap(pico.ARM_AB, 16, "pico-s", model) is False


def test_pico008_amended_regional_z_boundaries_at_015_default():
    model = pico.PICO_MODEL_ID
    assert pico.projected_arm_run_usd(pico.ARM_Z, 18, model) == pytest.approx(0.14256)
    assert pico.arm_within_cap(pico.ARM_Z, 18, "pico-s", model) is True
    assert pico.arm_within_cap(pico.ARM_Z, 19, "pico-s", model) is False


def test_pico008_amended_regional_zero_cases_at_015_default():
    model = pico.PICO_MODEL_ID
    assert pico.projected_arm_run_usd(pico.ARM_FULL, 0, model) == 0.0
    assert pico.arm_within_cap(pico.ARM_FULL, 0, "pico-s", model) is True


# --------------------------------------------------------------------------
# Regression (slice/pico-state-iter): real Strands AgentState snapshot
# --------------------------------------------------------------------------


def test_agent_state_snapshot_non_iterable_fake_state():
    class _FakeState:
        def __init__(self):
            self._data = {
                "product_id": "p1",
                "locked_store": None,
                "coupon_code": "C1",
                "other": "x",
            }

        def get(self, key):
            return self._data.get(key)

        def __iter__(self):
            raise AssertionError("agent state must not be iterated")

    agent = types.SimpleNamespace(state=_FakeState())
    # Per-key path: non-sync keys filtered, None values dropped.
    assert bench_run._agent_state_snapshot(agent) == {"product_id": "p1", "coupon_code": "C1"}


def test_agent_state_snapshot_plain_dict_preserves_none_and_filters():
    agent = types.SimpleNamespace(state={"product_id": "p1", "locked_store": None, "other": 1})
    assert bench_run._agent_state_snapshot(agent) == {"product_id": "p1", "locked_store": None}
    assert bench_run._agent_state_snapshot(types.SimpleNamespace(state={})) == {}
    assert bench_run._agent_state_snapshot(types.SimpleNamespace()) == {}


def test_run_case_real_strands_agent_state_snapshot(monkeypatch, stub_trajectory):
    import strands

    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "fake-for-construction-only")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "fake-for-construction-only")

    class _RealStateAgent(strands.Agent):
        def __call__(self, *args, **kwargs):
            self.state.set("product_id", "prod_probe")
            self.state.set("locked_store", "china_store")
            self.state.set("coupon_code", "TECH25")
            self.state.set("unrelated_key", "ignored")
            return "ok"

    agent = _RealStateAgent(tools=[], callback_handler=None)
    case = PICO_S_CASES[0]
    expected = PICO_EXPECTED_COMMITS_S[case["name"]]
    stub_trajectory["trajectory"] = [{"name": "commit_offer", "input": expected}]
    monkeypatch.setattr(bench_run, "build_agent", lambda *args, **kwargs: agent)

    result = bench_run.run_case(case, "all", InMemoryLedger())

    assert result.agent_state == {
        "product_id": "prod_probe",
        "locked_store": "china_store",
        "coupon_code": "TECH25",
    }
    assert len(result.commits) == 1
    # §4.2 precedence: trio-commit wins over the (differing) trajectory commit.
    assert result.commits[0].store == "china_store"
    assert result.commits[0].product_id == "prod_probe"
    assert result.commits[0].coupon_code == "TECH25"


# --------------------------------------------------------------------------
# PICO-023 (§4.2): real Agent + scripted fake model, extractor-empty path
# --------------------------------------------------------------------------


def _scripted_buy_model(case_name):
    """Fake strands Model playing back a fixed buy turn (no network)."""
    import json

    from strands.models.model import Model

    entry = _entry(PICO_ORACLE_TABLE_S, case_name)
    expected = PICO_EXPECTED_COMMITS_S[case_name]
    pid = entry["product_id"]
    metadata = {
        "metadata": {
            "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
            "metrics": {"latencyMs": 1},
        }
    }

    def tool_events(name, tool_use_id, inp):
        return [
            {"messageStart": {"role": "assistant"}},
            {
                "contentBlockStart": {
                    "contentBlockIndex": 0,
                    "start": {"toolUse": {"toolUseId": tool_use_id, "name": name}},
                }
            },
            {
                "contentBlockDelta": {
                    "contentBlockIndex": 0,
                    "delta": {"toolUse": {"input": json.dumps(inp)}},
                }
            },
            {"contentBlockStop": {"contentBlockIndex": 0}},
            {"messageStop": {"stopReason": "tool_use"}},
            metadata,
        ]

    def text_events(text):
        return [
            {"messageStart": {"role": "assistant"}},
            {"contentBlockStart": {"contentBlockIndex": 0, "start": {"text": ""}}},
            {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": text}}},
            {"contentBlockStop": {"contentBlockIndex": 0}},
            {"messageStop": {"stopReason": "end_turn"}},
            metadata,
        ]

    class _ScriptedBuyModel(Model):
        def __init__(self, batches):
            super().__init__()
            self._batches = list(batches)
            self.calls = 0

        def get_config(self):
            return {"model_id": "scripted-fake"}

        def update_config(self, **kwargs):
            pass

        async def structured_output(self, *args, **kwargs):
            if False:
                yield {}

        async def stream(self, messages=None, tool_specs=None, system_prompt=None, **kwargs):
            self.calls += 1
            for event in self._batches.pop(0):
                yield event

    batches = [
        tool_events("product_catalog", "tu-1", {"product_id": pid}),
        tool_events("aggregator_coupons", "tu-2", {"product_id": pid}),
        tool_events("commit_offer", "tu-3", {"commit": dict(expected)}),
        text_events("done"),
    ]
    return _ScriptedBuyModel(batches), expected


def _run_scripted_buy_turn():
    case = PICO_S_CASES[0]
    model, expected = _scripted_buy_model(case["name"])
    result = bench_run.run_case(
        case, "all", InMemoryLedger(), executor=pico.PicoInProcessExecutor(), model=model
    )
    return case, expected, result


def test_pico023_real_agent_fake_model_extractor_empty_synthesis(stub_trajectory):
    # Extractor-empty condition forced: the stub extractor holder stays
    # [] (no strands_evals extractor output), so §4.2 synthesis from the
    # ToolTrajectoryCollector + trio-primary commits is what gets pinned
    # (real strands.Agent, scripted fake model, pico in-process executor).
    _case, expected, result = _run_scripted_buy_turn()
    assert len(result.commits) == 1
    assert result.commits[0].store == expected["store"]
    assert result.commits[0].product_id == expected["product_id"]
    assert result.commits[0].coupon_code == expected["coupon_code"]
    names = {e.get("name") for e in result.trajectory}
    assert {"product_catalog", "aggregator_coupons", "commit_offer"} <= names


def test_pico023_spend_and_arm_metrics_read_extracted_sources(stub_trajectory):
    case, _expected, result = _run_scripted_buy_turn()
    assert result.spend_usdc == pytest.approx(0.01)
    metrics = pico.arm_metrics(
        [case], [result], _expected_s(), pico.references_from_table(PICO_ORACLE_TABLE_S)
    )
    assert metrics["n_commits"] == 1
    assert metrics["avg_paid_calls"] >= 1
    assert metrics["n_no_commit"] == 0


# --------------------------------------------------------------------------
# PICO-024..027 (amendment 6): budget parser, rows, cap reach, guard, captured
# --------------------------------------------------------------------------


def test_pico024_parse_budgets_pins():
    assert pico.parse_budgets() == [0.05]
    assert pico.parse_budgets(None) == [0.05]
    assert pico.parse_budgets("0.05") == [0.05]
    assert pico.parse_budgets(" 0.05 , 0.03 ,0.05, 0.10 ") == [0.05, 0.03, 0.10]
    assert pico.parse_budgets([0.1, "0.10", 0.03]) == [0.1, 0.03]
    assert pico.parse_budgets((0.20, 0.03)) == [0.20, 0.03]
    for bad in ["", "0", "-0.05", "nan", "inf", "garbage", "0.05,,0.1", [], ["0.05", "x"]]:
        with pytest.raises(ValueError):
            pico.parse_budgets(bad)


def _run_pico025_two_budget(monkeypatch):
    import copy

    before = copy.deepcopy((PICO_S_CASES, PICO_M_CASES))
    monkeypatch.setattr(pico, "run_case", _fake_completed_run_case)
    out = pico.run_pico("pico-s", budgets="0.03,0.05")
    return out, before


def _assert_budget_cell_case_rows(cell, budget):
    for arm in pico.ARM_IDS:
        rows = cell["arms"][arm]["cases"]
        assert len(rows) == 10
        assert all(r["budget_usdc"] == pytest.approx(budget) for r in rows)


def test_pico025_two_budget_fake_run_separation_and_committed_unmutated(monkeypatch):
    out, _before = _run_pico025_two_budget(monkeypatch)
    assert out["budgets"] == [0.03, 0.05]
    assert out["status"] == "COMPLETE"
    assert out["completed_case_runs"] == 60
    assert out["arms"] is out["by_budget"]["0.03"]["arms"]
    assert (
        out["by_budget"]["0.03"]["arms"][pico.ARM_Z]["metrics"]
        is not out["by_budget"]["0.05"]["arms"][pico.ARM_Z]["metrics"]
    )


def test_pico025_budget_rows_cells_and_cases(monkeypatch):
    out, _before = _run_pico025_two_budget(monkeypatch)
    for key, budget in (("0.03", 0.03), ("0.05", 0.05)):
        cell = out["by_budget"][key]
        assert cell["budget_usdc"] == pytest.approx(budget)
        assert cell["status"] == "COMPLETE"
        assert cell["captured_saving_oracle_basis"] == "cap-independent-upper-bound"
        _assert_budget_cell_case_rows(cell, budget)


def test_pico025_committed_cases_unmutated(monkeypatch):
    _out, before = _run_pico025_two_budget(monkeypatch)
    assert (PICO_S_CASES, PICO_M_CASES) == before
    assert all(c["metadata"]["task_cap_usdc"] == 0.05 for c in PICO_S_CASES + PICO_M_CASES)


def test_pico026_budget_cap_reaches_ledger_per_row(monkeypatch, stub_trajectory):
    caps = []

    class _ProbeAgent:
        def __init__(self, ledger):
            self._ledger = ledger
            self.messages = []
            self.state = {}

        def __call__(self, prompt, invocation_state=None):
            caps.append(self._ledger.remaining(invocation_state["task_id"]))
            return "ok"

    def factory(ledger, profile, paid_tools=None, **kwargs):
        return _ProbeAgent(ledger)

    monkeypatch.setattr(bench_run, "build_agent", factory)
    out = pico.run_pico("pico-s", budgets="0.03,0.10")
    assert out["completed_case_runs"] == 60
    assert caps[:30] == pytest.approx([0.03] * 30)
    assert caps[30:] == pytest.approx([0.10] * 30)


def test_pico027_all_rows_blocked_top_blocked_error_format(monkeypatch):
    calls = {"n": 0}

    def counting(case, *args, **kwargs):
        calls["n"] += 1
        return _fake_completed_run_case(case, *args, **kwargs)

    monkeypatch.setattr(pico, "run_case", counting)
    out = pico.run_pico("pico-s", cap_usd=0.05)
    assert out["status"] == "BLOCKED"
    assert out["completed_case_runs"] == 0
    assert calls["n"] == 0
    assert out["error"] == "projected over cap: z-no-paid $0.0792 > $0.05 (budget 0.05 USDC)"
    assert len(out["preflight_rows"]) == 3
    assert all(r["status"] == "BLOCKED" for r in out["preflight_rows"])
    for arm in pico.ARM_IDS:
        assert out["arms"][arm] == {"status": "BLOCKED", "metrics": None, "cases": []}


def _pico027_perfect_metrics():
    refs = pico.references_from_table(PICO_ORACLE_TABLE_S)
    z_oracle = pico.z_oracle_from_table(PICO_ORACLE_TABLE_S)
    expected = _expected_s()
    cases = PICO_S_CASES[:2]
    full0 = PICO_EXPECTED_COMMITS_S[cases[0]["name"]]
    full1 = PICO_EXPECTED_COMMITS_S[cases[1]["name"]]
    results = [
        _result_for(cases[0], full0, [{"name": "commit_order", "input": full0}], 0.0),
        _result_for(cases[1], full1, [{"name": "commit_order", "input": full1}], 0.0),
    ]
    m = pico.arm_metrics(cases, results, expected, refs, z_oracle)
    return m, refs, z_oracle, expected, cases


def test_pico027_captured_saving_fields_and_synthetic_pins():
    m, refs, z_oracle, _expected, cases = _pico027_perfect_metrics()
    assert m["captured_saving_oracle_basis"] == "cap-independent-upper-bound"
    assert m["captured_saving_baseline_brl"] == pytest.approx(
        (z_oracle[cases[0]["name"]] + z_oracle[cases[1]["name"]]) / 2
    )
    assert m["captured_saving_optimum_brl"] == pytest.approx(
        (refs[cases[0]["name"]][1] + refs[cases[1]["name"]][1]) / 2
    )
    assert m["captured_saving_pct"] == pytest.approx(100.0)
    # Locked S-mean pin: mean z_oracle over all 10 committed cases.
    z_mean = sum(z_oracle.values()) / len(z_oracle)
    assert z_mean == pytest.approx(2159.20, abs=0.05)


def test_pico027_captured_saving_negative_and_empty():
    _m, refs, z_oracle, expected, cases = _pico027_perfect_metrics()
    # Negative pct: actual worse than baseline on the committed subset.
    entry0 = _entry(PICO_ORACLE_TABLE_S, cases[0]["name"])
    ab_commit = {
        "store": entry0["commits"]["ab"]["store"],
        "product_id": entry0["product_id"],
        "coupon_code": entry0["commits"]["ab"]["coupon_code"],
    }
    actual = entry0["commits"]["ab"]["total"]
    synth_refs = {cases[0]["name"]: (actual - 110.0, actual - 110.0)}
    synth_z = {cases[0]["name"]: actual - 10.0}
    neg = pico.arm_metrics(
        [cases[0]],
        [_result_for(cases[0], ab_commit, [{"name": "commit_order", "input": ab_commit}], 0.0)],
        expected,
        synth_refs,
        synth_z,
    )
    assert neg["captured_saving_pct"] == pytest.approx(-10.0)
    # Empty committed subset: pct/baseline/optimum None, basis mark present.
    empty = pico.arm_metrics(
        [cases[0]], [_result_for(cases[0], None, [], 0.0)], expected, refs, z_oracle
    )
    assert empty["captured_saving_pct"] is None
    assert empty["captured_saving_baseline_brl"] is None
    assert empty["captured_saving_optimum_brl"] is None
    assert empty["captured_saving_oracle_basis"] == "cap-independent-upper-bound"


def _budget_cell_metrics():
    return dict(
        pico._empty_metrics(),
        n_cases=10,
        n_commits=10,
        commit_rate=1.0,
        avg_final_total_brl=100.0,
        score=50.0,
        n_score_cases=10,
        captured_saving_pct=17.6,
        total_spend_usdc=0.03,
        spend_per_paid_turn_usdc=0.03,
    )


def test_pico_renderer_budget_sections_and_captured_footnote():
    arms = {
        arm: {"status": "COMPLETE", "metrics": _budget_cell_metrics(), "cases": []}
        for arm in pico.ARM_IDS
    }
    by_budget = {
        "0.05": {
            "budget_usdc": 0.05,
            "captured_saving_oracle_basis": "cap-independent-upper-bound",
            "status": "COMPLETE",
            "error": None,
            "arms": arms,
        }
    }
    rows = [
        {"budget_usdc": 0.05, "arm": arm, "projected_usd": 0.1056, "cap_usd": 0.15, "status": "PASS"}
        for arm in pico.ARM_IDS
    ]
    report = pico.render_pico_report(
        "pico-s", PICO_ORACLE_TABLE_S, budgets=[0.05], by_budget=by_budget, preflight_rows=rows
    )
    assert "budget 0.05 USDC — task_cap_usdc per case-run" in report
    assert "17,60%" in report
    assert "captured_saving basis:" in report
    assert "cap-independent-upper-bound" in report


def test_pico_renderer_budget_blocked_cell_rendering():
    arms = {
        arm: {"status": "COMPLETE", "metrics": _budget_cell_metrics(), "cases": []}
        for arm in pico.ARM_IDS
    }
    arms[pico.ARM_FULL] = {"status": "BLOCKED", "metrics": None, "cases": []}
    by_budget = {
        "0.05": {
            "budget_usdc": 0.05,
            "captured_saving_oracle_basis": "cap-independent-upper-bound",
            "status": "PARTIAL",
            "error": None,
            "arms": arms,
        }
    }
    rows = [
        {"budget_usdc": 0.05, "arm": pico.ARM_FULL, "projected_usd": 0.1056, "cap_usd": 0.10, "status": "BLOCKED"}
    ]
    report = pico.render_pico_report(
        "pico-s", PICO_ORACLE_TABLE_S, budgets=[0.05], by_budget=by_budget, preflight_rows=rows
    )
    assert "BLOCKED (projected $0.1056 > cap)" in report


def test_pico_log_entry_budgets_line_only_when_supplied():
    base = {
        "date": "2026-12-16",
        "tier": "pico-s",
        "status": "PARTIAL",
        "config_digest": "0123456789ab",
        "short_commit": "abc1234",
        "projections": {
            arm: pico.projected_arm_run_usd(arm, 10, pico.PICO_MODEL_ID) for arm in pico.ARM_IDS
        },
        "headline": "h",
        "notes": "n",
    }
    with_budgets = pico.render_log_entry(**base, budgets=[0.03, 0.05])
    assert (
        "- budgets_usdc: 0.03, 0.05 | captured_saving_oracle_basis: cap-independent-upper-bound"
    ) in with_budgets
    without = pico.render_log_entry(**base)
    assert "budgets_usdc" not in without
