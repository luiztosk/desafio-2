"""ACC-051 legs 3-5 shape side + live inventory predicate (Plan 29 D4).

Pins the five frozen profile name lists as one exact dict equality and
the injection predicate ``run_case`` depends on: the default inventory
built by ``benchmarks.run._paid_tools`` carries exactly the ``all``
profile names, bound to a single ``PaidTools`` instance. Resolution to
callables stays the composition root's job (``build_agent``); validity
legs remain in ``test_evaluator.py``, untouched.
"""

import run as bench_run

from buyer_api import PaidTools
from shared_python import PROFILES, InMemoryLedger

PLUS_SINGLETONS = {
    "plus_aggregator": "aggregator_coupons",
    "plus_applicable": "store_applicable_coupons",
    "plus_shipping": "shipping_quotes",
}


def test_exact_profile_table():
    assert PROFILES == {
        "public_only": [],
        "plus_aggregator": ["aggregator_coupons"],
        "plus_applicable": ["store_applicable_coupons"],
        "plus_shipping": ["shipping_quotes"],
        "all": [
            "aggregator_coupons",
            "store_applicable_coupons",
            "shipping_quotes",
        ],
    }


def test_public_only_declares_no_paid_tools():
    assert PROFILES["public_only"] == []


def test_inventory_names_predicate_matches_all_profile():
    inventory = bench_run._paid_tools(InMemoryLedger())
    inventory_names = {tool.__name__ for tool in inventory}

    assert inventory_names == set(PROFILES["all"])
    for singleton_name in PLUS_SINGLETONS.values():
        assert singleton_name in inventory_names
    assert len({id(tool.__self__) for tool in inventory}) == 1
    assert all(isinstance(tool.__self__, PaidTools) for tool in inventory)
