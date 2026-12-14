"""Benchmarks-local supplemental budget cases (Plan 60 S4, ACC-087..090).

These cases are exercised unit-level only: ``run._collect_rows`` still
iterates the shared ``CASES`` x ``PROFILES`` grid (ACC-051 pins seven
cases / five profiles), so these dicts never enter the 35-run smoke.
They share the ``{"name", "input", "metadata"}`` shape and valid
``CaseMetadata`` values of the shared cases, with Portuguese inputs,
and carry no ``EXPECTED_COMMITS`` entry (``evaluate_result`` fails
them gracefully by name).
"""

BUDGET_CASES: list[dict] = [
    {
        "name": "budget-cap-0-05-partial-ranking",
        "input": "Qual a melhor oferta com entrega? Orçamento de 0.05 USDC.",
        "metadata": {
            "store_scenario": "china_libre_mara",
            "postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": []},
            "task_cap_usdc": 0.05,
            "decision_driver": "price",
            "notes": "Cap 0.05 funds aggregator+applicable (0.04); shipping blocked (ACC-087).",
        },
    },
    {
        "name": "budget-cap-0-03-constrained",
        "input": "Qual a melhor oferta com entrega? Orçamento de 0.03 USDC.",
        "metadata": {
            "store_scenario": "china_libre_mara",
            "postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": []},
            "task_cap_usdc": 0.03,
            "decision_driver": "price",
            "notes": "Cap 0.03 funds a subset within cap; remaining needed tools blocked (ACC-087).",
        },
    },
    {
        "name": "budget-zero-cap-price-only",
        "input": "Qual a melhor oferta? Orçamento de 0.00 USDC.",
        "metadata": {
            "store_scenario": "china_libre_mara",
            "postal_code": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": []},
            "task_cap_usdc": 0.0,
            "decision_driver": "price",
            "notes": "Zero cap disables paid purchases; free-catalog price-only ranking (ACC-090).",
        },
    },
]

__all__ = ["BUDGET_CASES"]
