"""Tool profiles — single-sourced experimental factor for benchmarks.

Each profile is the ordered list of paid-tool NAMES available under it
(Plan 04 §4 order). Resolution from names to callables is the
composition root's job (buyer composition / benchmarks); shared_python
never imports buyer_api. Imported by benchmarks/run.py and buyer_api.
"""

from .prompts import SYSTEM_PROMPT

PROFILES: dict[str, list[str]] = {
    "public_only": [],
    "plus_aggregator": ["aggregator_coupons"],
    "plus_applicable": ["store_applicable_coupons"],
    "plus_shipping": ["shipping_quotes"],
    "all": ["aggregator_coupons", "store_applicable_coupons", "shipping_quotes"],
}

__all__ = ["PROFILES", "SYSTEM_PROMPT"]
