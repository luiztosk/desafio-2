"""Unit tests for FinalPriceEvaluator (Plan 22).

Pins ACC-048 (final price matches the oracle; last commit wins;
agent-reported prices are never trusted), ACC-049 (a trajectory without
commit_order fails), ACC-050 (a price mismatch reports the oracle
expected/got prices) and ACC-051 legs 1-5 (frozen cases, expected
commits and tool profiles — leg 5 pins the exact paid-tool names of
every profile; resolution to callables is the composition root's job).
"""

from evaluator import FinalPriceEvaluator

from shared_python import CASES, EXPECTED_COMMITS, PROFILES, CaseMetadata, OrderCommit

INV_STD = {
    "user_id": "bench-evaluator-test",
    "task_id": "bench-evaluator-test-001",
    "user_postal_code": "01310-000",
    "shipping_method": "standard",
    "customer_profile": {"first_purchase": []},
    "usage_limits": {"remaining_credits": 1000},
}
CHINA = {"store": "china_store", "product_id": "fone-xyz", "coupon_code": None}
LIBRE = {"store": "libre_store", "product_id": "fone-xyz", "coupon_code": None}


class _Case:
    """Duck-typed case mirroring run.py evaluate_result (no strands_evals)."""

    def __init__(self, actual_trajectory, expected_output, metadata):
        self.actual_trajectory = actual_trajectory
        self.expected_output = expected_output
        self.metadata = metadata


def commit(commit_payload):
    return {"name": "commit_order", "input": commit_payload}


def evaluate_case(trajectory, expected_output=CHINA):
    case = _Case(
        actual_trajectory=trajectory,
        expected_output=expected_output,
        metadata={"invocation_state": INV_STD},
    )
    return FinalPriceEvaluator().evaluate(case)


def assert_single_outcome(outs, *, score, test_pass, reason):
    assert len(outs) == 1
    assert outs[0].score == score
    assert outs[0].test_pass == test_pass
    assert outs[0].reason == reason


# --- ACC-048: Final price matches the oracle; last commit wins; agent price ignored ---


def test_acc048_base_commit_matching_expected_passes():
    outs = evaluate_case([commit(CHINA)])
    assert_single_outcome(outs, score=1.0, test_pass=True, reason="Final price matches.")


def test_acc048_last_commit_wins_when_last_matches_expected():
    outs = evaluate_case([commit(LIBRE), commit(CHINA)])
    assert_single_outcome(outs, score=1.0, test_pass=True, reason="Final price matches.")


def test_acc048_last_commit_wins_when_last_mismatches_expected():
    outs = evaluate_case([commit(CHINA), commit(LIBRE)])
    assert_single_outcome(
        outs,
        score=0.0,
        test_pass=False,
        reason="final_price: expected 205.15, got 208.25",
    )


def test_acc048_agent_reported_price_is_ignored():
    trajectory = [
        {"name": "show_result", "input": {"final_price": 205.15}},
        commit(LIBRE),
    ]
    outs = evaluate_case(trajectory)
    assert_single_outcome(
        outs,
        score=0.0,
        test_pass=False,
        reason="final_price: expected 205.15, got 208.25",
    )


# --- ACC-049: No commit_order call fails ---


def test_acc049_empty_trajectory_fails_without_commit():
    outs = evaluate_case([])
    assert_single_outcome(
        outs, score=0.0, test_pass=False, reason="Agent never called commit_order."
    )


def test_acc049_non_commit_steps_only_fail_without_commit():
    trajectory = [
        {"name": "get_checkout_context", "input": {}},
        {"name": "get_offers", "input": {}},
    ]
    outs = evaluate_case(trajectory)
    assert_single_outcome(
        outs, score=0.0, test_pass=False, reason="Agent never called commit_order."
    )


def test_acc049_none_trajectory_fails_without_commit():
    outs = evaluate_case(None)
    assert_single_outcome(
        outs, score=0.0, test_pass=False, reason="Agent never called commit_order."
    )


# --- ACC-050: Price mismatch reports oracle expected and got prices ---


def test_acc050_libre_commit_against_china_expected_reports_oracle_prices():
    outs = evaluate_case([commit(LIBRE)], expected_output=CHINA)
    assert_single_outcome(
        outs,
        score=0.0,
        test_pass=False,
        reason="final_price: expected 205.15, got 208.25",
    )


# --- ACC-051: Frozen cases, expected commits and tool profiles ---


def test_acc051_seven_cases_have_valid_metadata_in_frozen_sets():
    assert len(CASES) == 7
    for case in CASES:
        metadata = CaseMetadata(**case["metadata"])
        assert metadata.store_scenario in {
            "china_libre_mara",
            "libre_store",
            "mara_stores",
        }
        assert metadata.decision_driver in {
            "price",
            "coupon",
            "shipping",
            "tie",
            "free_sufficient",
        }


def test_acc051_every_case_has_an_order_commit_expected_commit():
    assert {case["name"] for case in CASES} == set(EXPECTED_COMMITS)
    assert all(
        isinstance(expected, OrderCommit) for expected in EXPECTED_COMMITS.values()
    )


def test_acc051_profiles_are_the_five_frozen_names():
    assert set(PROFILES) == {
        "public_only",
        "plus_aggregator",
        "plus_applicable",
        "plus_shipping",
        "all",
    }


def test_acc051_public_only_profile_declares_no_paid_tools():
    assert PROFILES["public_only"] == []


def test_acc051_all_profile_declares_three_paid_tools():
    assert PROFILES["all"] == [
        "aggregator_coupons",
        "store_applicable_coupons",
        "shipping_quotes",
    ]


def test_acc051_plus_profiles_declare_exactly_one_paid_tool_each():
    assert PROFILES["plus_aggregator"] == ["aggregator_coupons"]
    assert PROFILES["plus_applicable"] == ["store_applicable_coupons"]
    assert PROFILES["plus_shipping"] == ["shipping_quotes"]


def test_acc051_all_profile_names_match_buyer_tool_prices():
    from buyer_api.hooks import TOOL_PRICES_USDC

    assert set(PROFILES["all"]) == set(TOOL_PRICES_USDC)
