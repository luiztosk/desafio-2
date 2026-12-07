"""Tool profiles — single-sourced experimental factor for benchmarks.

Each profile is a list of tool callables. Imported by benchmarks/run.py.
"""

from .prompts import SYSTEM_PROMPT  # noqa: F401  (re-exported for convenience)

PROFILES: dict[str, list] = {
    "public_only": [],
    "plus_aggregator": [],
    "plus_applicable": [],
    "plus_shipping": [],
    "all": [],
}

__all__ = ["PROFILES", "SYSTEM_PROMPT"]
