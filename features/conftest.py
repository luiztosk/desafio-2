"""Pytest collector for .feature files (Plan 16 sub-slice 4.1b).

Layout note: QA may run only ``uv run pytest features/...`` commands, so a
features-targeted run must itself load the bindings. pytest-bdd does not
collect ``.feature`` files on its own (verified: requesting the file yields
"no match"), therefore this conftest implements ``pytest_collect_file``:
each ``.feature`` file under ``features/`` becomes a collection node whose
items are the scenarios parsed by pytest-bdd itself. Bound slice scenarios
execute their steps through pytest-bdd's scenario machinery with the step
fixtures registered from ``features/steps/oracle_steps.py``; every scenario
outside the Plan 16 pilot slice scope is collected as a skip carrying an
explicit reason naming the slice scope (never deleted, never failed).
"""

import importlib.util
import re
import sys
from pathlib import Path

import pytest
from pytest_bdd.feature import get_features
from pytest_bdd.scenario import _execute_scenario

# Load the step definitions modules by path and re-export their pytest-bdd
# step fixtures (registered into each module's namespace by the
# @given/@when/@then decorators) plus the shared context fixtures into this
# conftest's namespace, so the fixture manager registers them for the
# features/ subtree.
for _module_name, _fixture_name in (
    ("oracle_steps", "oracle_ctx"),
    ("seller_steps", "seller_ctx"),
    ("buyer_steps", "buyer_ctx"),
):
    _STEPS_PATH = Path(__file__).parent / "steps" / f"{_module_name}.py"
    _spec = importlib.util.spec_from_file_location(_module_name, _STEPS_PATH)
    assert _spec is not None and _spec.loader is not None
    _steps_module = importlib.util.module_from_spec(_spec)
    sys.modules[_module_name] = _steps_module
    _spec.loader.exec_module(_steps_module)
    for _name in dir(_steps_module):
        if _name.startswith("pytestbdd_stepdef_") or _name == _fixture_name:
            globals()[_name] = getattr(_steps_module, _name)
    del _name, _steps_module, _spec, _STEPS_PATH
del _module_name, _fixture_name

# ACC ids bound by execution in this slice (Plan 16 section 5/7 scope).
BOUND_ACC_TAGS = {
    "ACC-001",
    "ACC-002",
    "ACC-003",
    "ACC-004",
    "ACC-005",
    "ACC-006",
    "ACC-007",
    "ACC-008",
    "ACC-009",
    "ACC-010",
    "ACC-011",
    "ACC-012",
    "ACC-013",
    "ACC-014",
    "ACC-016",
    "ACC-019",
    "ACC-020",
    "ACC-021",
    "ACC-022",
    "ACC-023",
    "ACC-024",
    "ACC-026",
    "ACC-027",
    "ACC-029",
    "ACC-030",
    "ACC-031",
    "ACC-032",
    "ACC-033",
    "ACC-034",
    "ACC-035",
    "ACC-036",
    "ACC-037",
    "ACC-038",
    "ACC-039",
    "ACC-040",
    "ACC-041",
    "ACC-042",
    "ACC-043",
    "ACC-044",
    "ACC-045",
    "ACC-047",
    "ACC-053",
    "ACC-054",
    "ACC-055",
    "ACC-056",
    "ACC-057",
    "ACC-058",
    "ACC-059",
    "ACC-060",
    "ACC-061",
    "ACC-062",
    "ACC-065",
    "ACC-066",
    "ACC-079",
    "ACC-080",
    "ACC-081",
    "ACC-082",
    "ACC-083",
    "ACC-084",
    "ACC-085",
    "ACC-086",
    "ACC-087",
    "ACC-088",
    "ACC-089",
    "ACC-090",
}
ORACLE_FEATURE = "006-oracle_commit_and_evaluation.feature"
SELLER_FEATURE = "005-x402_seller_and_signer.feature"
SPEND_CAP_FEATURE = "004-spend_cap.feature"
CHECKOUT_FLOW_FEATURE = "001-checkout_flow.feature"
STATE_CONTEXT_FEATURE = "003-state_and_context.feature"
TASK_TURNS_FEATURE = "002-task_turns.feature"
CHAT_ACCESS_FEATURE = "007-chat_access.feature"
PER_STORE_FEATURE = "009-per-store-pricing.feature"
BUDGET_FEATURE = "010-budget-degradation.feature"
BOUND_FEATURES = {
    ORACLE_FEATURE,
    SELLER_FEATURE,
    SPEND_CAP_FEATURE,
    CHECKOUT_FLOW_FEATURE,
    STATE_CONTEXT_FEATURE,
    TASK_TURNS_FEATURE,
    CHAT_ACCESS_FEATURE,
    PER_STORE_FEATURE,
    BUDGET_FEATURE,
}
SKIP_REASON = (
    "Plan 16 pilot slice (sub-slice 4.1b) scope: {acc} is not bound in this "
    "slice; scenario kept and skipped until its slice lands its bindings "
    "(not deleted, not weakened)"
)


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug or "scenario"


def _make_item(parent, name, *, tags, feature=None, template=None, example=None, skip_reason=None):
    if skip_reason is not None:

        def callobj():
            pytest.skip(skip_reason)

    else:

        def callobj(request):
            _execute_scenario(feature, template.render(example), request)

    callobj.__name__ = name
    item = pytest.Function.from_parent(parent, name=name, callobj=callobj)
    for tag in tags:
        item.add_marker(getattr(pytest.mark, tag))
    if skip_reason is not None:
        item.add_marker(pytest.mark.skip(reason=skip_reason))
    return item


class _FeatureFile(pytest.File):
    def collect(self):
        feature = get_features([str(self.path)])[0]
        for scenario_name, template in feature.scenarios.items():
            tags = set(template.tags) | set(feature.tags)
            acc_tags = sorted(tag for tag in tags if tag.startswith("ACC-"))
            acc_label = acc_tags[0] if acc_tags else "no-acc-tag"
            bound = (
                self.path.name in BOUND_FEATURES
                and bool(set(acc_tags) & BOUND_ACC_TAGS)
            )
            base_name = f"test_{acc_label.replace('-', '_').lower()}_{_slug(scenario_name)}"
            if not bound:
                yield _make_item(
                    self,
                    base_name,
                    tags=tags,
                    skip_reason=SKIP_REASON.format(acc=acc_label),
                )
                continue
            examples = []
            for example_set in template.examples:
                examples.extend(example_set.as_contexts())
            if examples:
                for example in examples:
                    suffix = _slug("-".join(example.values()))
                    yield _make_item(
                        self,
                        f"{base_name}[{suffix}]",
                        tags=tags,
                        feature=feature,
                        template=template,
                        example=example,
                    )
            else:
                yield _make_item(
                    self,
                    base_name,
                    tags=tags,
                    feature=feature,
                    template=template,
                    example={},
                )


def pytest_configure(config):
    # Register every tag used in the frozen feature files (ACC-xxx ids and
    # misc tags such as pending-fixture) so collection emits no
    # PytestUnknownMarkWarning noise.
    tags = set()
    for feature_path in Path(__file__).parent.glob("*.feature"):
        tags.update(re.findall(r"@([\w-]+)", feature_path.read_text()))
    for tag in sorted(tags):
        config.addinivalue_line(
            "markers", f"{tag}: acceptance tag from features/*.feature (Plan 16)"
        )


def pytest_collect_file(file_path, parent):
    if file_path.suffix == ".feature":
        return _FeatureFile.from_parent(parent, path=file_path)
    return None
