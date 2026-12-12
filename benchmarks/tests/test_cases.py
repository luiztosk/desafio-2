"""ACC-051 legs 1-2 shape side (Plan 29 D4).

Pins exactly what ``run._case_fields`` / ``run_case`` consume: the seven
frozen cases with their exact dict shape, the closed seven-field
``CaseMetadata`` set, a positive spend cap per case, and name coverage
against ``EXPECTED_COMMITS``. Validity legs stay in
``test_evaluator.py``, untouched.
"""

from shared_python import CASES, EXPECTED_COMMITS

METADATA_FIELDS = {
    "store_scenario",
    "postal_code",
    "shipping_method",
    "customer_profile",
    "task_cap_usdc",
    "decision_driver",
    "notes",
}


def test_seven_cases_have_exact_dict_shape():
    assert len(CASES) == 7
    for case in CASES:
        assert set(case) == {"name", "input", "metadata"}
        assert isinstance(case["name"], str) and case["name"]
        assert isinstance(case["input"], str) and case["input"]


def test_case_metadata_field_set_is_exact():
    for case in CASES:
        assert set(case["metadata"]) == METADATA_FIELDS


def test_case_task_caps_are_positive_numbers():
    for case in CASES:
        cap = case["metadata"]["task_cap_usdc"]
        assert isinstance(cap, (int, float)) and not isinstance(cap, bool)
        assert cap > 0


def test_case_names_cover_expected_commits():
    assert {case["name"] for case in CASES} == set(EXPECTED_COMMITS)
