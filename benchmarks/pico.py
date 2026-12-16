"""Benchmark ``pico`` (Plan 82): two-tier paid-tools value bench.

Tiers: ``pico-s`` (10 cases, built and run) and ``pico-m`` (20 cases,
defined here, **not run** without an explicit human/coordinator go —
``run_pico("pico-m")`` refuses while ``go`` is False, PICO-010). Three
arms run the same cases, same 0.05 USDC cap, same model, differing only
in ``disabled_tools`` passed through ``run.run_case`` to ``build_agent``
(profile always ``"all"``; free tools are never disabled).

Oracle arm-best commits (§3.1) are information-set ideals computed with
the shared oracle ``compute_final_price`` (ADR 0001) — never seller-sim
arithmetic. AB-best construction (principal-approved for this slice):
per store, the believed-best offer over oracle-known codes (filtered
only by first-purchase profile) gives each store's believed total
``price_s - round(price_s*pct/100, 2) + ship_oracle(s)``; AB commits
the believed-argmin **store** (ties: higher believed discount,
canonical store china<libre<mara, code ascending), and the committed
code must be oracle-applicable (discount > 0) or ``None`` at that
store — a believed-argmin code that is not oracle-applicable is an
invalid candidate and is replaced by that store's best applicable
code (seller selection), else ``None``. Uniqueness (§3.2) is checked on
per-store believed totals (within-store believed ties are resolved by
the tie-breaks), on Z prices, and on FULL true totals. The aggregator
payload carries no min/category eligibility, so AB's believed ranking
can pick a store on a phantom discount — that blindness is the signal
(Plan 82 R10); FULL-best (per-store best applicable coupon ranked by
``rank_offers``) is the true best.

``derive_pico_cases`` enumerates product x CEP x variant over the §3.3
pool (products present in both sim-data and oracle catalogs with
identical ``prices_by_store``; CEPs 01310-000/20000-000 only), keeps
§3.2-divergent candidates (``Z-FULL >= 5.00``, ``Z-AB >= 1.00``,
``AB-FULL >= 1.00``, unique argmins, totals > 0 — hard floors), and
fills slots greedily in phase order (pickup, first-purchase, distant
CEP, flavour quotas, general fill; brand cap 3 relaxed only in the
general fill; product repeats only as a last-resort phase-5b waiver
when the distinct qualifying pool is exhausted). Quota shortfalls are
recorded as waiver notes in the oracle table, never by relaxing the
divergence floors.

Live runs use ``PicoInProcessExecutor`` (ASM-EXEC: shipping costs from
oracle constants, oracle-known coupons only) injected through the
existing ``run_case(executor=...)`` path, with a fresh ledger and
executor per case. Actual token usage is not metered in-process;
actual USD comes from Bedrock console readback (Plan 82 §5).

Bench score + reference (§4.1 amendment): per case the oracle table
carries ``z_reference_total`` (cheapest catalog list price
``min(price_s)``, freight **uncalculated**) and ``oracle_best_total``
(FULL-best total, shipping included). The asymmetry is by human
design: every ``actual_total`` includes shipping while the reference
excludes it, so score/diff credit paid arms with freight+coupon
savings against the free list-price floor. Per-case
``term = clamp((z_reference - actual) / (z_reference - oracle_best),
0, 1)`` (no-commit -> 0 inside the mean; denom <= 0 cases excluded
from the mean and counted); ``score(arm) = 100 x mean(term)`` over
denom>0 cases (100 only at 100% commit with perfect prices, 0.00
all-no-commit). ``diff_vs_z`` = arm committed-subset avg minus mean
``z_reference_total`` over that arm's committed subset (not realized
Z avg); the Z diff is defined as ``R$ 0,00``.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter
from statistics import mean
from types import SimpleNamespace
from typing import Any

# Ensure packages/shared-python, packages/sim-data and apps/buyer-api are
# importable (same bootstrap as benchmarks/run.py); benchmarks modules use
# bare imports (see benchmarks/tests/conftest.py).
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _rel in (
    ("packages", "shared-python", "src"),
    ("packages", "sim-data", "src"),
    ("apps", "buyer-api", "src"),
):
    _path = os.path.join(REPO_ROOT, *_rel)
    if _path not in sys.path:
        sys.path.insert(0, _path)

from evaluator import FinalPriceEvaluator
from run import run_case

from buyer_api.paid import TransportResponse
from shared_python import (
    InMemoryLedger,
    InvocationState,
    OrderCommit,
    RunResult,
    compute_final_price,
)
from shared_python.oracle import CATALOG as ORACLE_CATALOG
from shared_python.oracle import COUPON_DB as ORACLE_COUPON_DB
from shared_python.oracle import (
    MARA_BELOW_THRESHOLD_SHIPPING,
    MARA_STORES_FREE_SHIPPING_THRESHOLD,
    POSTAL_CODE_DISTANCE_KM,
    SHIPPING_BASE,
    SHIPPING_COST_PER_KM,
    coupon_applies,
    rank_offers,
)
from sim_data import CATALOG as SIM_CATALOG

# --------------------------------------------------------------------------
# Constants (Plan 82 §1-§6)
# --------------------------------------------------------------------------

# Human decision 2026-12-16: pico-s cap raised $0.10 -> $0.15 permanent (Plan 82 amendment 4).
PICO_S_CAP_PER_ARM_RUN_USD = 0.15
PICO_M_CAP_PER_ARM_RUN_USD = 1.00
TIER_CAPS_USD = {
    "pico-s": PICO_S_CAP_PER_ARM_RUN_USD,
    "pico-m": PICO_M_CAP_PER_ARM_RUN_USD,
}

#: Regional Haiku 4.5 profile id (buyer default, amendment 3 PICO-021);
#: the former global profile id is invalid on Bedrock. Premium x1.10 applies.
PICO_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"

ARM_Z = "z-no-paid"
ARM_AB = "ab-agg-ship"
ARM_FULL = "full"
ARM_IDS = (ARM_Z, ARM_AB, ARM_FULL)

ARM_DISABLED_TOOLS: dict[str, tuple[str, ...] | None] = {
    ARM_Z: ("aggregator_coupons", "store_applicable_coupons", "shipping_quotes"),
    ARM_AB: ("store_applicable_coupons",),
    ARM_FULL: None,
}
ARM_DISPLAY_LABELS = {
    ARM_Z: "sem ferramentas pagas",
    ARM_AB: "A+B aggregator+frete",
    ARM_FULL: "FULL",
}

PAID_TOOL_NAMES = ("aggregator_coupons", "store_applicable_coupons", "shipping_quotes")
FREE_TOOL_NAMES = (
    "get_checkout_context",
    "commit_offer",
    "clear_product_lock",
    "product_catalog",
)

CANONICAL_STORE_ORDER = {"china_store": 0, "libre_store": 1, "mara_stores": 2}
NEAR_CEP = "01310-000"
DISTANT_CEP = "20000-000"
GENERATOR_CEPS = (NEAR_CEP, DISTANT_CEP)

#: variant -> (customer_profile, shipping_method); mutually exclusive axis
#: imposed by the §3.4 naming law ``pico-<pid>-<cep5>-<std|pickup|first>``.
VARIANTS: dict[str, tuple[dict[str, Any], str]] = {
    "std": ({"first_purchase": []}, "standard"),
    "pickup": ({"first_purchase": []}, "pickup"),
    "first": ({"first_purchase": ["libre_store"]}, "standard"),
}

#: Plan 51 §4.3 HIGH-band per-case USD anchors (÷7 cases, rounded up).
HIGH_PER_CASE_USD = {ARM_Z: 0.0072, ARM_AB: 0.0090, ARM_FULL: 0.0096}
REGIONAL_MODEL_PREFIXES = ("us.", "eu.", "apac.")
REGIONAL_PREMIUM = 1.10

FLAVOUR_PATTERNS: tuple[tuple[str, str], ...] = (
    ("phones", r"galaxy|iphone|redmi|poco|moto g"),
    ("audio", r"headphone|headset|earbud|speaker|flip|tune"),
    ("gaming", r"playstation|switch|gaming|geforce"),
    ("smart-home", r"echo|fire tv|smart tv|smartwatch|watch"),
)
FLAVOUR_ORDER = ("phones", "audio", "gaming", "smart-home")
_FLAVOUR_RES = tuple((tag, re.compile(pat)) for tag, pat in FLAVOUR_PATTERNS)

VALID_UNTIL = "2027-12-31"
AGGREGATOR_LIMIT_CAP = 20
PRODUCT_SEARCH_LIMIT = 10
SHIPPING_ETA_DAYS = {
    "china_store": {"standard": 15, "express": 3},
    "libre_store": {"standard": 7, "express": 2},
    "mara_stores": {"standard": 5, "express": 2},
}
SHIPPING_METHODS = ("standard", "express")

_TIER_TARGETS: dict[str, dict[str, Any]] = {
    "pico-s": {
        "total": 10,
        "near": 8,
        "distant": 2,
        "pickup": 1,
        "first": 1,
        "flavour_floors": {"phones": 2, "audio": 2, "gaming": 2, "smart-home": 1},
        "brands": 6,
        "categories": 3,
    },
    "pico-m": {
        "total": 20,
        "near": 16,
        "distant": 4,
        "pickup": 2,
        "first": 2,
        "flavour_floors": {"phones": 3, "audio": 3, "gaming": 3, "smart-home": 2},
        "brands": 10,
        "categories": 3,
    },
}
_BRAND_CAP = 3
_CASE_NAME_RE = re.compile(r"^pico-(.+)-(\d{5})-(std|pickup|first)$")


class PicoMRunRefused(ValueError):
    """Raised when ``run_pico("pico-m")`` is called without an explicit go."""


class _UnknownReference(ValueError):
    """Executor-side unknown product/store/CEP reference (422-shaped)."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def flavour_tag(product_name: str) -> str:
    """Deterministic flavour tag (§3.4): phones->audio->gaming->smart-home->other."""
    folded = product_name.casefold()
    for tag, pattern in _FLAVOUR_RES:
        if pattern.search(folded):
            return tag
    return "other"


def _canonical_index(store: str) -> int:
    return CANONICAL_STORE_ORDER.get(store, len(CANONICAL_STORE_ORDER))


def _case_name(case: Any) -> str:
    return case["name"] if isinstance(case, dict) else case.name


def _oracle_shipping_cost(store: str, postal_code: Any, shipping_method: Any, subtotal: float) -> float:
    """Oracle shipping for one store (pre-discount subtotal gates mara)."""
    if shipping_method == "pickup":
        return 0.0
    if store == "mara_stores":
        if float(subtotal) >= MARA_STORES_FREE_SHIPPING_THRESHOLD:
            return 0.0
        return MARA_BELOW_THRESHOLD_SHIPPING
    if store not in SHIPPING_BASE:
        raise ValueError(f"Unknown store: {store}")
    if postal_code not in POSTAL_CODE_DISTANCE_KM:
        raise ValueError(f"Unknown postal_code: {postal_code}")
    distance = POSTAL_CODE_DISTANCE_KM[postal_code]
    return round(SHIPPING_BASE[store] + SHIPPING_COST_PER_KM[store] * distance, 2)


def _invocation(product_id: str, cep: str, variant: str) -> InvocationState:
    profile, method = VARIANTS[variant]
    return InvocationState(
        user_id="pico-oracle",
        task_id=f"pico-oracle-{product_id}",
        user_postal_code=cep,
        shipping_method=method,
        customer_profile=dict(profile),
        usage_limits={"remaining_credits": 1000},
    )


def _commit_total(product_id: str, store: str, code: str | None, inv: InvocationState) -> float:
    commit = OrderCommit(store=store, product_id=product_id, coupon_code=code)
    return compute_final_price(commit, inv)


# --------------------------------------------------------------------------
# Oracle arm-best builders (§3.1)
# --------------------------------------------------------------------------


def _coupon_sort_key(code: str) -> tuple[float, bool, str]:
    coupon = ORACLE_COUPON_DB[code]
    return (-float(coupon["discount_pct"]), not bool(coupon["first_purchase_only"]), code)


def _best_applicable_code(store: str, product: dict, customer_profile: dict) -> str | None:
    """Seller selection over oracle-known applicable codes for one store.

    Max discount_pct; equal pct -> first-purchase-only wins; then code asc.
    """
    applicable = [
        code
        for code, coupon in ORACLE_COUPON_DB.items()
        if coupon["store"] == store
        and coupon_applies(code, store, product, customer_profile)
    ]
    if not applicable:
        return None
    applicable.sort(key=_coupon_sort_key)
    return applicable[0]


def _z_best(product_id: str, product: dict, inv: InvocationState) -> tuple[tuple[str, str | None], float, bool]:
    prices = product["prices_by_store"]
    ordered = sorted(prices, key=lambda s: (float(prices[s]), _canonical_index(s)))
    store = ordered[0]
    unique = len(ordered) < 2 or float(prices[ordered[0]]) < float(prices[ordered[1]])
    return (store, None), _commit_total(product_id, store, None, inv), unique


def _believed_options(
    store: str, price: float, ship: float, first_purchase: Any
) -> list[tuple[float, float, str | None]]:
    options: list[tuple[float, float, str | None]] = [(round(price + ship, 2), 0.0, None)]
    for code, coupon in ORACLE_COUPON_DB.items():
        if coupon["store"] != store:
            continue
        if coupon["first_purchase_only"] and store not in first_purchase:
            continue
        discount = round(price * float(coupon["discount_pct"]) / 100.0, 2)
        options.append((round(price - discount + ship, 2), discount, code))
    return options


def _ab_believed_store_offers(product: dict, inv: InvocationState) -> list[tuple[float, float, int, str, str | None]]:
    """Per-store believed-best offers: (total, -discount, canon, store, code)."""
    first_purchase = inv.customer_profile.get("first_purchase", []) or []
    per_store = []
    for store, raw_price in product["prices_by_store"].items():
        price = float(raw_price)
        ship = _oracle_shipping_cost(store, inv.user_postal_code, inv.shipping_method, price)
        options = _believed_options(store, price, ship, first_purchase)
        options.sort(key=lambda o: (o[0], -o[1], o[2] or ""))
        believed, discount, code = options[0]
        per_store.append((believed, -discount, _canonical_index(store), store, code))
    per_store.sort()
    return per_store


def _ab_best(product_id: str, product: dict, inv: InvocationState) -> tuple[tuple[str, str | None], float, bool]:
    per_store = _ab_believed_store_offers(product, inv)
    unique = len(per_store) < 2 or per_store[0][0] < per_store[1][0]
    store = per_store[0][3]
    code = per_store[0][4]
    # Invalid candidate: believed-argmin code not oracle-applicable ->
    # committed code is that store's best applicable code, else None.
    if code is not None and not coupon_applies(code, store, product, inv.customer_profile):
        code = _best_applicable_code(store, product, inv.customer_profile)
    return (store, code), _commit_total(product_id, store, code, inv), unique


def _full_best(
    product_id: str, product: dict, inv: InvocationState
) -> tuple[tuple[str, str | None], float, bool, float]:
    candidates = {
        store: _best_applicable_code(store, product, inv.customer_profile)
        for store in product["prices_by_store"]
    }
    offers = rank_offers(product_id, inv, candidates)
    top = offers[0]
    unique = len(offers) < 2 or top["total"] < offers[1]["total"]
    return (top["store"], top["coupon_code"]), float(top["total"]), unique, float(top["discount"])


def _arm_bests(product_id: str, inv: InvocationState) -> dict[str, Any]:
    product = ORACLE_CATALOG[product_id]
    (z_store, z_code), z_total, z_unique = _z_best(product_id, product, inv)
    (ab_store, ab_code), ab_total, ab_unique = _ab_best(product_id, product, inv)
    (full_store, full_code), full_total, full_unique, full_discount = _full_best(product_id, product, inv)
    return {
        "z": {"store": z_store, "coupon_code": z_code, "total": z_total},
        "ab": {"store": ab_store, "coupon_code": ab_code, "total": ab_total},
        "full": {"store": full_store, "coupon_code": full_code, "total": full_total},
        "full_discount": full_discount,
        "argmin_unique": {"z": z_unique, "ab": ab_unique, "full": full_unique},
    }


def _qualifies(bests: dict[str, Any]) -> bool:
    """§3.2 divergence floors (hard) + unique argmins + positive totals."""
    if not all(bests["argmin_unique"].values()):
        return False
    totals = [bests[arm]["total"] for arm in ("z", "ab", "full")]
    if min(totals) <= 0:
        return False
    z_total, ab_total, full_total = totals
    return (
        round(z_total - full_total, 2) >= 5.00
        and round(z_total - ab_total, 2) >= 1.00
        and round(ab_total - full_total, 2) >= 1.00
    )


# --------------------------------------------------------------------------
# Candidate enumeration + greedy selection (§3.3-§3.4)
# --------------------------------------------------------------------------


def _pool_product_ids() -> list[str]:
    both = set(SIM_CATALOG) & set(ORACLE_CATALOG)
    return sorted(
        pid
        for pid in both
        if SIM_CATALOG[pid].get("prices_by_store") == ORACLE_CATALOG[pid].get("prices_by_store")
    )


def _candidate_record(product_id: str, cep: str, variant: str) -> dict[str, Any]:
    product = ORACLE_CATALOG[product_id]
    inv = _invocation(product_id, cep, variant)
    bests = _arm_bests(product_id, inv)
    sim_record = SIM_CATALOG[product_id]
    return {
        "product_id": product_id,
        "product_name": product["name"],
        "brand": sim_record.get("brand", "—"),
        "category": product.get("category", "—"),
        "flavour": flavour_tag(product["name"]),
        "cep": cep,
        "variant": variant,
        "bests": bests,
        "z_minus_full": round(bests["z"]["total"] - bests["full"]["total"], 2),
        "qualifies": _qualifies(bests),
    }


def enumerate_candidates() -> list[dict[str, Any]]:
    """§3.2-qualifying candidates sorted by (-(Z-FULL), product_id, cep, variant)."""
    qualifying = []
    for product_id in _pool_product_ids():
        for cep in GENERATOR_CEPS:
            for variant in VARIANTS:
                record = _candidate_record(product_id, cep, variant)
                if record["qualifies"]:
                    qualifying.append(record)
    qualifying.sort(key=lambda c: (-c["z_minus_full"], c["product_id"], c["cep"], c["variant"]))
    return qualifying


def _case_input(record: dict[str, Any]) -> str:
    name = record["product_name"]
    cep = record["cep"]
    if record["variant"] == "pickup":
        return f"Quero retirar esse {name} na loja. Onde esse {name} sai mais barato para retirada?"
    if record["variant"] == "first":
        return (
            f"Onde esse {name} sai mais barato com entrega para o CEP {cep}? "
            "É minha primeira compra em uma dessas lojas."
        )
    return f"Onde esse {name} sai mais barato com entrega para o CEP {cep}?"


def case_for_candidate(record: dict[str, Any]) -> dict[str, Any]:
    """Committed case shape: shared {"name","input","metadata"} (§3.4)."""
    profile, method = VARIANTS[record["variant"]]
    bests = record["bests"]
    if bests["full_discount"] > 0:
        driver = "coupon"
    elif bests["full"]["store"] != bests["z"]["store"]:
        driver = "shipping"
    else:
        driver = "price"
    return {
        "name": f"pico-{record['product_id']}-{record['cep'][:5]}-{record['variant']}",
        "input": _case_input(record),
        "metadata": {
            "store_scenario": "china_libre_mara",
            "postal_code": record["cep"],
            "shipping_method": method,
            "customer_profile": {"first_purchase": list(profile.get("first_purchase", []))},
            "task_cap_usdc": 0.05,
            "decision_driver": driver,
            "notes": f"Flavour: {record['flavour']}.",
        },
    }


def _variant_cap_blocked(record: dict[str, Any], variant_counts: Counter, targets: dict[str, Any], variant_cap: bool) -> bool:
    if not variant_cap:
        return False
    cap = {"pickup": targets["pickup"], "first": targets["first"]}.get(record["variant"])
    return cap is not None and variant_counts[record["variant"]] >= cap


def _cep_cap_blocked(record: dict[str, Any], cep_counts: Counter, targets: dict[str, Any]) -> bool:
    cap = targets["near"] if record["cep"] == NEAR_CEP else targets["distant"]
    return cep_counts[record["cep"]] >= cap


def _product_and_brand_blocked(
    record: dict[str, Any], used_products: set[str], brand_counts: Counter, brand_cap: bool, allow_repeat: bool
) -> bool:
    if not allow_repeat and record["product_id"] in used_products:
        return True
    return brand_cap and brand_counts[record["brand"]] >= _BRAND_CAP


def _selection_blocked(
    record: dict[str, Any],
    predicate: Any,
    state: dict[str, Any],
    targets: dict[str, Any],
    *,
    brand_cap: bool,
    cep_cap: bool,
    allow_repeat: bool,
    variant_cap: bool,
) -> bool:
    key = (record["product_id"], record["cep"], record["variant"])
    if key in state["chosen"] or not predicate(record):
        return True
    if _variant_cap_blocked(record, state["variant_counts"], targets, variant_cap):
        return True
    if _product_and_brand_blocked(record, state["used_products"], state["brand_counts"], brand_cap, allow_repeat):
        return True
    return cep_cap and _cep_cap_blocked(record, state["cep_counts"], targets)


def _pick_selection_record(
    candidates: list[dict[str, Any]],
    predicate: Any,
    state: dict[str, Any],
    targets: dict[str, Any],
    *,
    brand_cap: bool = True,
    cep_cap: bool = True,
    allow_repeat: bool = False,
    variant_cap: bool = True,
) -> bool:
    for record in candidates:
        if _selection_blocked(
            record,
            predicate,
            state,
            targets,
            brand_cap=brand_cap,
            cep_cap=cep_cap,
            allow_repeat=allow_repeat,
            variant_cap=variant_cap,
        ):
            continue
        state["selected"].append(record)
        state["chosen"].add((record["product_id"], record["cep"], record["variant"]))
        state["used_products"].add(record["product_id"])
        state["brand_counts"][record["brand"]] += 1
        state["cep_counts"][record["cep"]] += 1
        state["variant_counts"][record["variant"]] += 1
        state["flavour_counts"][record["flavour"]] += 1
        return True
    return False


def _fill_until(pick: Any, condition: Any, predicate: Any, **kwargs: Any) -> None:
    while not condition():
        if not pick(predicate, **kwargs):
            break


def _run_selection_phases(candidates: list[dict[str, Any]], targets: dict[str, Any], state: dict[str, Any]) -> None:
    selected = state["selected"]
    variant_counts: Counter = state["variant_counts"]
    cep_counts: Counter = state["cep_counts"]
    flavour_counts: Counter = state["flavour_counts"]
    brand_counts: Counter = state["brand_counts"]

    def pick(predicate, **kwargs) -> bool:
        return _pick_selection_record(candidates, predicate, state, targets, **kwargs)

    def fill_until(condition, predicate, **kwargs) -> None:
        _fill_until(pick, condition, predicate, **kwargs)

    # Phase 1-2: pickup / first-purchase slots.
    fill_until(lambda: variant_counts["pickup"] >= targets["pickup"], lambda c: c["variant"] == "pickup")
    fill_until(lambda: variant_counts["first"] >= targets["first"], lambda c: c["variant"] == "first")
    # Phase 3: distant-CEP slots.
    fill_until(lambda: cep_counts[DISTANT_CEP] >= targets["distant"], lambda c: c["cep"] == DISTANT_CEP)
    # Phase 4: flavour quotas, then brand/category floors.
    for flavour in FLAVOUR_ORDER:
        floor = targets["flavour_floors"][flavour]
        fill_until(lambda f=flavour, fl=floor: flavour_counts[f] >= fl, lambda c, f=flavour: c["flavour"] == f)
    fill_until(
        lambda: len(brand_counts) >= targets["brands"],
        lambda c: brand_counts[c["brand"]] == 0,
    )
    categories = {c["category"] for c in selected}
    fill_until(
        lambda: len({c["category"] for c in selected}) >= targets["categories"],
        lambda c: c["category"] not in categories,
    )
    # Phase 5: general fill by diff (brand cap relaxed here only).
    fill_until(lambda: len(selected) >= targets["total"], lambda c: True, brand_cap=False)
    # Phase 5b: product repeats only when the distinct pool is exhausted
    # (variant caps relaxed here too; waivers recorded in the table).
    fill_until(lambda: len(selected) >= targets["total"], lambda c: True, brand_cap=False, allow_repeat=True, variant_cap=False)
    # Phase 5c: CEP caps last (quota waiver recorded in the oracle table).
    fill_until(
        lambda: len(selected) >= targets["total"],
        lambda c: True,
        brand_cap=False,
        cep_cap=False,
        allow_repeat=True,
        variant_cap=False,
    )


def _select(candidates: list[dict[str, Any]], targets: dict[str, Any], initial: list[dict[str, Any]]) -> list[dict[str, Any]]:
    selected = list(initial)
    state: dict[str, Any] = {
        "selected": selected,
        "chosen": {(c["product_id"], c["cep"], c["variant"]) for c in selected},
        "used_products": {c["product_id"] for c in selected},
        "brand_counts": Counter(c["brand"] for c in selected),
        "cep_counts": Counter(c["cep"] for c in selected),
        "variant_counts": Counter(c["variant"] for c in selected),
        "flavour_counts": Counter(c["flavour"] for c in selected),
    }
    _run_selection_phases(candidates, targets, state)
    return selected


def derive_pico_cases(tier: str) -> list[dict[str, Any]]:
    """Deterministic greedy generator (§3.4); output equals committed data."""
    if tier not in _TIER_TARGETS:
        raise ValueError(f"unknown pico tier: {tier!r}")
    candidates = enumerate_candidates()
    selected = _select(candidates, _TIER_TARGETS["pico-s"], [])
    if tier == "pico-m":
        selected = _select(candidates, _TIER_TARGETS["pico-m"], selected)
    return [case_for_candidate(record) for record in selected]


# --------------------------------------------------------------------------
# Oracle table (§3.4 committed format)
# --------------------------------------------------------------------------


def _variant_from_metadata(metadata: dict[str, Any]) -> str:
    if metadata.get("shipping_method") == "pickup":
        return "pickup"
    profile = metadata.get("customer_profile") or {}
    if profile.get("first_purchase"):
        return "first"
    return "std"


def _entry_for_case(case: dict[str, Any]) -> dict[str, Any]:
    metadata = case["metadata"]
    match = _CASE_NAME_RE.match(case["name"])
    if match is None:
        raise ValueError(f"not a pico case name: {case['name']!r}")
    product_id = match.group(1)
    variant = _variant_from_metadata(metadata)
    product = ORACLE_CATALOG[product_id]
    inv = InvocationState(
        user_id="pico-oracle",
        task_id=f"pico-oracle-{product_id}",
        user_postal_code=metadata.get("postal_code"),
        shipping_method=metadata.get("shipping_method"),
        customer_profile=dict(metadata.get("customer_profile") or {}),
        usage_limits={"remaining_credits": 1000},
    )
    bests = _arm_bests(product_id, inv)
    commits = {arm: dict(bests[arm]) for arm in ("z", "ab", "full")}
    return {
        "name": case["name"],
        "product_id": product_id,
        "product_name": product["name"],
        "brand": SIM_CATALOG[product_id].get("brand", "—"),
        "category": product.get("category", "—"),
        "flavour": flavour_tag(product["name"]),
        "cep": metadata.get("postal_code"),
        "variant": variant,
        "profile": "first_purchase_libre" if variant == "first" else "standard",
        "commits": commits,
        "divergences": {
            "z_minus_full": round(commits["z"]["total"] - commits["full"]["total"], 2),
            "z_minus_ab": round(commits["z"]["total"] - commits["ab"]["total"], 2),
            "ab_minus_full": round(commits["ab"]["total"] - commits["full"]["total"], 2),
        },
        "argmin_unique": dict(bests["argmin_unique"]),
        # §4.1 references: freight-free list-price floor vs FULL-best total.
        "z_reference_total": round(min(float(p) for p in product["prices_by_store"].values()), 2),
        "oracle_best_total": commits["full"]["total"],
        "full_discount": bests["full_discount"],
        "waivers": [],
    }


def _variant_waiver_notes(variant_counts: Counter, targets: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    if variant_counts.get("pickup", 0) < targets["pickup"]:
        notes.append("pickup slot waived: no qualifying pickup candidate (standard slot used)")
    if variant_counts.get("first", 0) < targets["first"]:
        notes.append("first-purchase slot waived: no qualifying first-purchase candidate (standard slot used)")
    if variant_counts.get("pickup", 0) > targets["pickup"]:
        notes.append(
            f"variant cap waived: pickup {variant_counts['pickup']}>{targets['pickup']} (phase-5b relaxation)"
        )
    if variant_counts.get("first", 0) > targets["first"]:
        notes.append(
            f"variant cap waived: first {variant_counts['first']}>{targets['first']} (phase-5b relaxation)"
        )
    return notes


def _flavour_waiver_notes(entries: list[dict[str, Any]], targets: dict[str, Any]) -> list[str]:
    flavour_counts = Counter(e["flavour"] for e in entries)
    notes: list[str] = []
    for flavour, floor in targets["flavour_floors"].items():
        if flavour_counts.get(flavour, 0) < floor:
            notes.append(f"flavour floor waived: {flavour} {flavour_counts.get(flavour, 0)}<{floor}")
    return notes


def _brand_and_cep_waiver_notes(entries: list[dict[str, Any]], targets: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    brands = {e["brand"] for e in entries}
    if len(brands) < targets["brands"]:
        notes.append(f"brand floor waived: {len(brands)}<{targets['brands']} brands")
    cep_counts = Counter(e["cep"] for e in entries)
    if cep_counts.get(NEAR_CEP, 0) < targets["near"]:
        notes.append(f"CEP quota waived: {NEAR_CEP} {cep_counts.get(NEAR_CEP, 0)}<{targets['near']}")
    if cep_counts.get(DISTANT_CEP, 0) < targets["distant"]:
        notes.append(f"CEP quota waived: {DISTANT_CEP} {cep_counts.get(DISTANT_CEP, 0)}<{targets['distant']}")
    return notes


def _tier_waivers(entries: list[dict[str, Any]], tier: str) -> list[str]:
    targets = _TIER_TARGETS[tier]
    variant_counts = Counter(e["variant"] for e in entries)
    notes: list[str] = []
    notes.extend(_variant_waiver_notes(variant_counts, targets))
    notes.extend(_flavour_waiver_notes(entries, targets))
    notes.extend(_brand_and_cep_waiver_notes(entries, targets))
    return notes


def _apply_product_repeat_waivers(entries: list[dict[str, Any]]) -> None:
    seen: set[str] = set()
    for entry in entries:
        if entry["product_id"] in seen:
            entry["waivers"].append(
                "product repeat: phase-5b relaxation (distinct qualifying pool exhausted)"
            )
        seen.add(entry["product_id"])


def build_oracle_table(cases: list[dict[str, Any]], tier: str | None = None) -> list[dict[str, Any]]:
    """Per-case Z/AB/FULL arm-best commits + totals + flavour + waivers."""
    if tier is None:
        tier = "pico-s" if len(cases) <= 10 else "pico-m"
    if tier not in _TIER_TARGETS:
        raise ValueError(f"unknown pico tier: {tier!r}")
    entries = [_entry_for_case(case) for case in cases]
    _apply_product_repeat_waivers(entries)
    if entries:
        entries[0]["waivers"].extend(_tier_waivers(entries, tier))
    return entries


# --------------------------------------------------------------------------
# Cost guard (§5, pure)
# --------------------------------------------------------------------------


def tier_cap_usd(tier: str, cap_override: float | None = None) -> float:
    """Effective per-arm-run cap: waiver override when given, else tier constant."""
    if tier not in TIER_CAPS_USD:
        raise ValueError(f"unknown pico tier: {tier!r}")
    return float(cap_override) if cap_override is not None else TIER_CAPS_USD[tier]


def _parse_budget_token(token: Any) -> float:
    if isinstance(token, str):
        token = token.strip()
    try:
        number = float(token)
    except (TypeError, ValueError):
        raise ValueError(f"invalid budget value: {token!r}") from None
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"budget must be finite and > 0: {token!r}")
    return number


def parse_budgets(value: Any = None) -> list[float]:
    """Normalize ``--budgets`` input to deduped floats (Plan 82 §2, PICO-024).

    ``None`` -> ``[0.05]``. Accepts a comma-separated string or an
    iterable of numbers/numeric strings. Tokens are stripped; every
    value must parse via ``float()``, be finite and ``> 0`` — empty
    input/token, non-numeric, non-finite, or ``<= 0`` raises
    ``ValueError``. Dedupe is numeric, preserving first-occurrence
    order (never sorted).
    """
    if value is None:
        return [0.05]
    tokens = value.split(",") if isinstance(value, str) else list(value)
    budgets: list[float] = []
    seen: set[float] = set()
    for token in tokens:
        number = _parse_budget_token(token)
        if number not in seen:
            seen.add(number)
            budgets.append(number)
    if not budgets:
        raise ValueError("budgets must not be empty")
    return budgets


def model_premium(model_id: str | None) -> float:
    if model_id and model_id.startswith(REGIONAL_MODEL_PREFIXES):
        return REGIONAL_PREMIUM
    return 1.0


def projected_arm_run_usd(arm: str, n_cases: int, model_id: str | None = None) -> float:
    """HIGH_per_case[arm] x n_cases x premium(model_id); pure, no network."""
    return HIGH_PER_CASE_USD[arm] * n_cases * model_premium(model_id)


def arm_within_cap(
    arm: str, n_cases: int, tier: str, model_id: str | None = None, cap_usd: float | None = None
) -> bool:
    return projected_arm_run_usd(arm, n_cases, model_id) <= tier_cap_usd(tier, cap_usd) + 1e-12


# --------------------------------------------------------------------------
# In-process executor (§6, ASM-EXEC: oracle shipping, oracle-known codes)
# --------------------------------------------------------------------------


def _normalize_search_text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).casefold().split())


def _catalog_search_matches(record: dict[str, Any], queries: tuple[str, str, str]) -> bool:
    fields = (record["name"], record.get("brand"), record.get("category"))
    for query, value in zip(queries, fields):
        if query and query not in _normalize_search_text(value):
            return False
    return True


def _catalog_search_product(product_id: str, record: dict[str, Any]) -> dict[str, Any]:
    return {
        "product_id": product_id,
        "name": record["name"],
        "brand": record.get("brand"),
        "category": record.get("category"),
        "stores": sorted(record["prices_by_store"]),
    }


class _PicoCatalogTransport:
    """Free catalog routes over sim-data (seller-faithful shapes).

    Exists so the free ``product_catalog`` tool works in-process: the
    paid executor is the transport seam ``PaidTools`` delegates catalog
    reads to. No spend, no signing.
    """

    def request(self, method, path, params=None, json_body=None, headers=None, **_kwargs):
        if method != "GET":
            return TransportResponse(404, {"detail": "not_found"})
        if path.startswith("/catalog/products/search"):
            return self._search(params or {})
        if path.startswith("/catalog/products/"):
            return self._detail(path.rsplit("/", 1)[-1])
        return TransportResponse(404, {"detail": "not_found"})

    def _detail(self, product_id: str) -> TransportResponse:
        record = SIM_CATALOG.get(product_id)
        if record is None:
            return TransportResponse(404, {"detail": f"unknown product_id: {product_id}"})
        return TransportResponse(
            200,
            {
                "product_id": product_id,
                "name": record["name"],
                "brand": record.get("brand"),
                "prices_by_store": {
                    store: float(price) for store, price in record["prices_by_store"].items()
                },
                "weight_kg": float(record["weight_kg"]),
                "category": record.get("category"),
            },
        )

    def _search(self, params: dict[str, Any]) -> TransportResponse:
        name_q = _normalize_search_text(params.get("name"))
        brand_q = _normalize_search_text(params.get("brand"))
        category_q = _normalize_search_text(params.get("category"))
        if not name_q and not brand_q and not category_q:
            return TransportResponse(422, {"detail": "name, brand or category is required"})
        products = []
        for product_id, record in SIM_CATALOG.items():
            if not _catalog_search_matches(record, (name_q, brand_q, category_q)):
                continue
            products.append(_catalog_search_product(product_id, record))
            if len(products) >= PRODUCT_SEARCH_LIMIT:
                break
        return TransportResponse(200, {"products": products, "count": len(products)})

def _coupon_category_blocked(coupon: dict[str, Any], products: list[dict[str, Any]]) -> bool:
    category = coupon.get("category")
    return category is not None and not all(p.get("category") == category for p in products)


def _executor_coupon_eligible(
    coupon: dict[str, Any], store: str, subtotal: float, products: list[dict[str, Any]], first_purchase: Any
) -> bool:
    if coupon["store"] != store:
        return False
    if subtotal < float(coupon["min_total"]):
        return False
    if _coupon_category_blocked(coupon, products):
        return False
    return not (coupon["first_purchase_only"] and store not in (first_purchase or []))


class PicoInProcessExecutor:
    """Seller-shaped paid resources in-process, oracle-priced (§6).

    ``execute(tool_name, task_id, tool_use_id, request)`` dispatches on
    the ``TransportRequest`` built by ``buyer_api.paid`` request
    builders. Aggregator lists oracle-known codes for the product's
    stores (unknown product -> ``{"coupons": []}``); applicable applies
    seller eligibility/tie-break over oracle-known codes priced from
    the oracle catalog; shipping costs come from oracle constants
    (mara free at/above 150.00 pre-discount subtotal, else 20.00).
    BudgetGuard + fresh ledger per case still enforce the 0.05 cap in
    ``run_case`` — no HTTP, no signing, no chain.
    """

    def __init__(self) -> None:
        self.transport = _PicoCatalogTransport()

    def execute(self, tool_name, task_id, tool_use_id, request):
        if tool_name == "aggregator_coupons":
            return self._aggregator(request)
        if tool_name == "store_applicable_coupons":
            return self._applicable(request)
        if tool_name == "shipping_quotes":
            return self._shipping(request)
        return {"error": "unknown_tool", "tool": tool_name}

    # -- aggregator ------------------------------------------------------
    def _aggregator(self, request) -> dict[str, Any]:
        params = getattr(request, "params", None) or {}
        product_id = params.get("product_id")
        raw_limit = params.get("limit", AGGREGATOR_LIMIT_CAP)
        try:
            limit = max(0, min(int(raw_limit), AGGREGATOR_LIMIT_CAP))
        except (TypeError, ValueError):
            limit = AGGREGATOR_LIMIT_CAP
        stores: set[str] | None = None
        if product_id is not None:
            product = ORACLE_CATALOG.get(product_id)
            if product is None:
                return {"coupons": []}
            stores = set(product["prices_by_store"])
        items = [
            {
                "store": coupon["store"],
                "code": code,
                "discount_pct": coupon["discount_pct"],
                "valid_until": VALID_UNTIL,
                "first_purchase_only": coupon["first_purchase_only"],
            }
            for code, coupon in ORACLE_COUPON_DB.items()
            if stores is None or coupon["store"] in stores
        ]
        return {"coupons": items[:limit]}

    # -- applicable ------------------------------------------------------
    def _resolve_cart(self, cart: Any, store: str) -> tuple[float, list[dict[str, Any]]]:
        if not isinstance(cart, list):
            raise _UnknownReference("cart must be a list of items")
        subtotal = 0.0
        products = []
        for item in cart:
            product_id = item.get("product_id") if isinstance(item, dict) else None
            product = ORACLE_CATALOG.get(product_id) if isinstance(product_id, str) else None
            if product is None:
                raise _UnknownReference(f"unknown product_id: {product_id}")
            prices = product["prices_by_store"]
            if store not in prices:
                raise _UnknownReference(f"unknown store for product: {store} not sold {product_id}")
            qty = int(item.get("qty", 1)) if isinstance(item, dict) else 1
            subtotal += float(prices[store]) * qty
            products.append(product)
        return round(subtotal, 2), products

    def _executor_best_coupon(
        self, store: str, subtotal: float, products: list[dict[str, Any]], first_purchase: Any
    ) -> tuple[str | None, dict[str, Any] | None]:
        eligible = [
            code
            for code, coupon in ORACLE_COUPON_DB.items()
            if _executor_coupon_eligible(coupon, store, subtotal, products, first_purchase)
        ]
        if not eligible:
            return None, None
        eligible.sort(key=_coupon_sort_key)
        best = eligible[0]
        return best, ORACLE_COUPON_DB[best]

    def _applicable(self, request) -> dict[str, Any]:
        body = getattr(request, "json_body", None) or {}
        store = body.get("store", "")
        profile = body.get("customer_profile") or {}
        first_purchase = profile.get("first_purchase", []) if isinstance(profile, dict) else []
        try:
            subtotal, products = self._resolve_cart(body.get("cart", []), store)
        except _UnknownReference as exc:
            return {"error": "unknown_reference", "detail": str(exc)}
        code, coupon = self._executor_best_coupon(store, subtotal, products, first_purchase)
        if coupon is None:
            return {"best_coupon": None, "subtotal_after_discount": subtotal, "rules_applied": []}
        discount = round(subtotal * float(coupon["discount_pct"]) / 100.0, 2)
        return {
            "best_coupon": code,
            "subtotal_after_discount": round(subtotal - discount, 2),
            "rules_applied": ["first_purchase"] if coupon["first_purchase_only"] else [],
        }

    # -- shipping --------------------------------------------------------
    def _shipping(self, request) -> dict[str, Any]:
        body = getattr(request, "json_body", None) or {}
        store = body.get("store", "")
        postal_code = body.get("postal_code")
        try:
            subtotal, _products = self._resolve_cart(body.get("cart", []), store)
            cost = _oracle_shipping_cost(store, postal_code, "standard", subtotal)
            options = [
                {"method": method, "cost": cost, "eta_days": SHIPPING_ETA_DAYS[store][method]}
                for method in SHIPPING_METHODS
            ]
        except (KeyError, ValueError) as exc:
            return {"error": "unknown_reference", "detail": str(exc)}
        return {"store": store, "postal_code": postal_code, "options": options}


# --------------------------------------------------------------------------
# Metrics (§4)
# --------------------------------------------------------------------------


def _pico_pass(result: RunResult, expected_commit: OrderCommit) -> bool:
    eval_case = SimpleNamespace(
        actual_trajectory=result.trajectory,
        expected_output=expected_commit.model_dump(),
        metadata={"invocation_state": result.invocation_state},
    )
    outs = FinalPriceEvaluator().evaluate(eval_case)
    return bool(outs[0].test_pass)


def _mean_or_none(values: list[float]) -> float | None:
    return mean(values) if values else None


def score_term(z_reference_total: float, oracle_best_total: float, actual_total: float) -> float | None:
    """§4.1 per-case term, clamped [0, 1]; ``None`` when denom <= 0."""
    denominator = z_reference_total - oracle_best_total
    if denominator <= 0:
        return None
    return max(0.0, min(1.0, (z_reference_total - actual_total) / denominator))


def references_from_table(
    oracle_table: list[dict[str, Any]],
) -> dict[str, tuple[float, float]]:
    """Case name -> (z_reference_total, oracle_best_total) from an oracle table."""
    return {
        entry["name"]: (float(entry["z_reference_total"]), float(entry["oracle_best_total"]))
        for entry in oracle_table
    }


#: Captured-saving oracle-basis mark (§4.3): oracle arm-best totals have
#: no budget-feasibility constraint (cap-independent upper bounds).
CAPTURED_SAVING_BASIS = "cap-independent-upper-bound"


def z_oracle_from_table(oracle_table: list[dict[str, Any]]) -> dict[str, float]:
    """Case name -> §3.1 Z-best total (``commits.z.total``, shipping incl.)."""
    return {entry["name"]: float(entry["commits"]["z"]["total"]) for entry in oracle_table}


def _pass_value(result: RunResult, expected: OrderCommit | None) -> float:
    return 1.0 if expected is not None and _pico_pass(result, expected) else 0.0


def _paid_trajectory_count(trajectory: list[Any], cancelled: bool) -> int:
    return sum(
        1
        for e in trajectory
        if e.get("name") in PAID_TOOL_NAMES and bool(e.get("cancelled")) == cancelled
    )


def _trajectory_counts(trajectory: list[Any]) -> tuple[int, int, int]:
    return (
        len(trajectory),
        _paid_trajectory_count(trajectory, cancelled=False),
        _paid_trajectory_count(trajectory, cancelled=True),
    )


def _actual_total_for_result(result: RunResult) -> float | None:
    if not result.commits:
        return None
    inv = InvocationState(**result.invocation_state)
    return compute_final_price(result.commits[-1], inv)


def _reference_flags(reference: tuple[float, float] | None) -> tuple[bool, bool, bool]:
    """Return (denom_ok, count_score, count_excluded) for one reference."""
    if reference is None:
        return False, False, False
    denom_ok = (reference[0] - reference[1]) > 0
    return denom_ok, denom_ok, not denom_ok


def _arm_case_term(
    reference: tuple[float, float] | None, denom_ok: bool, actual_total: float | None
) -> float | None:
    if not denom_ok:
        return None
    if actual_total is None:
        return 0.0
    assert reference is not None
    return score_term(reference[0], reference[1], actual_total)


def _new_arm_state() -> dict[str, Any]:
    return {
        "committed_prices": [],
        "committed_refs": [],
        "committed_optimums": [],
        "committed_z_oracle": [],
        "passes": [],
        "tool_calls": [],
        "paid_calls": [],
        "terms": [],
        "blocked_paid": 0,
        "paid_turns": 0,
        "n_score_cases": 0,
        "n_excluded_cases": 0,
        "total_spend": 0.0,
        "no_commit_case_ids": [],
    }


def _accumulate_trajectory(state: dict[str, Any], result: RunResult) -> None:
    state["total_spend"] += float(result.spend_usdc)
    if result.spend_usdc > 0:
        state["paid_turns"] += 1
    tool_count, paid_calls, blocked = _trajectory_counts(result.trajectory or [])
    state["tool_calls"].append(tool_count)
    state["paid_calls"].append(paid_calls)
    state["blocked_paid"] += blocked


def _accumulate_commit_and_score(
    state: dict[str, Any],
    case: Any,
    result: RunResult,
    references: dict[str, tuple[float, float]],
    z_oracle_by_name: dict[str, float] | None = None,
) -> None:
    reference = references.get(_case_name(case))
    denom_ok, count_score, count_excluded = _reference_flags(reference)
    if count_score:
        state["n_score_cases"] += 1
    if count_excluded:
        state["n_excluded_cases"] += 1
    actual_total = _actual_total_for_result(result)
    if actual_total is None:
        state["no_commit_case_ids"].append(_case_name(case))
    if actual_total is not None:
        state["committed_prices"].append(actual_total)
        if reference is not None:
            state["committed_refs"].append(reference[0])
            state["committed_optimums"].append(reference[1])
        state["committed_z_oracle"].append((z_oracle_by_name or {}).get(_case_name(case)))
    term = _arm_case_term(reference, denom_ok, actual_total)
    if term is not None:
        state["terms"].append(term)


def _captured_saving_fields(state: dict[str, Any]) -> dict[str, Any]:
    """§4.3 captured saving (ratio-of-means, unclamped) over committed subset.

    Baseline/optimum means are still reported when the committed subset
    is non-empty; pct is ``None`` for an empty subset or denom <= 0
    (or any missing reference). Basis mark always present on ran cells.
    """
    committed = state["committed_prices"]

    def aligned_mean(values: list[Any]) -> float | None:
        if len(values) != len(committed) or any(v is None for v in values):
            return None
        return _mean_or_none(values)

    baseline = aligned_mean(state["committed_z_oracle"])
    optimum = aligned_mean(state["committed_optimums"])
    actual = _mean_or_none(committed)
    pct = None
    if baseline is not None and optimum is not None and actual is not None and (baseline - optimum) > 0:
        pct = 100 * (baseline - actual) / (baseline - optimum)
    return {
        "captured_saving_pct": pct,
        "captured_saving_baseline_brl": baseline,
        "captured_saving_optimum_brl": optimum,
        "captured_saving_oracle_basis": CAPTURED_SAVING_BASIS,
    }


def _arm_metrics_from_state(state: dict[str, Any], n_cases: int) -> dict[str, Any]:
    committed_prices = state["committed_prices"]
    terms = state["terms"]
    paid_turns = state["paid_turns"]
    total_spend = state["total_spend"]
    return {
        "n_cases": n_cases,
        "n_commits": len(committed_prices),
        "commit_rate": (len(committed_prices) / n_cases) if n_cases else None,
        "avg_final_total_brl": _mean_or_none(committed_prices),
        "diff_vs_z_brl": None,
        "z_reference_mean_committed": _mean_or_none(state["committed_refs"]),
        "score": (100 * mean(terms)) if terms else None,
        "n_score_cases": state["n_score_cases"],
        "n_excluded_cases": state["n_excluded_cases"],
        "pass_rate": _mean_or_none(state["passes"]),
        "avg_tool_calls": _mean_or_none(state["tool_calls"]),
        "avg_paid_calls": _mean_or_none(state["paid_calls"]),
        "blocked_paid_calls": state["blocked_paid"],
        "n_paid_turns": paid_turns,
        "spend_per_paid_turn_usdc": (total_spend / paid_turns) if paid_turns else None,
        "total_spend_usdc": total_spend,
        **_captured_saving_fields(state),
        "no_commit_case_ids": list(state["no_commit_case_ids"]),
        "n_no_commit": len(state["no_commit_case_ids"]),
    }


def arm_metrics(
    cases: list[Any],
    results: list[RunResult],
    expected_by_name: dict[str, OrderCommit],
    references_by_name: dict[str, tuple[float, float]] | None = None,
    z_oracle_by_name: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Per-arm metrics (§4/§4.1). Averages over the committed subset only.

    ``references_by_name`` maps case name -> (z_reference_total,
    oracle_best_total); without it the §4.1 score stays ``None`` and
    ``z_reference_mean_committed`` is ``None`` (diff then undefined).
    """
    state = _new_arm_state()
    references = references_by_name or {}
    for case, result in zip(cases, results):
        _accumulate_trajectory(state, result)
        _accumulate_commit_and_score(state, case, result, references, z_oracle_by_name)
        expected = expected_by_name.get(_case_name(case))
        state["passes"].append(_pass_value(result, expected))
    return _arm_metrics_from_state(state, len(cases))


def _apply_z_diffs(metrics_by_arm: dict[str, dict[str, Any]]) -> None:
    """§4 diff vs Z: arm avg minus mean z_reference over its committed subset.

    The Z arm's own diff is defined as 0.0 (rendered literally
    ``R$ 0,00``) when it has at least one commit; an empty committed
    subset leaves diff ``None`` (rendered ``—``) for every arm.
    """
    for arm, metrics in metrics_by_arm.items():
        if arm == ARM_Z:
            metrics["diff_vs_z_brl"] = 0.0 if metrics.get("n_commits") else None
            continue
        avg = metrics.get("avg_final_total_brl")
        ref_mean = metrics.get("z_reference_mean_committed")
        metrics["diff_vs_z_brl"] = (avg - ref_mean) if avg is not None and ref_mean is not None else None


def compute_pico_metrics(
    cases: list[Any],
    results_by_arm: dict[str, list[RunResult]],
    expected_by_name: dict[str, OrderCommit],
    references_by_name: dict[str, tuple[float, float]] | None = None,
    z_oracle_by_name: dict[str, float] | None = None,
) -> dict[str, dict[str, Any]]:
    metrics_by_arm = {
        arm: arm_metrics(cases, results, expected_by_name, references_by_name, z_oracle_by_name)
        for arm, results in results_by_arm.items()
    }
    _apply_z_diffs(metrics_by_arm)
    return metrics_by_arm


# --------------------------------------------------------------------------
# Formatting + renderer (§6)
# --------------------------------------------------------------------------


def format_brl(value: float | None) -> str:
    """pt-BR BRL: ``R$ 1.234,56``; missing -> ``—``."""
    if value is None:
        return "—"
    sign = "−" if value < 0 else ""
    whole, frac = f"{abs(value):.2f}".split(".")
    grouped = f"{int(whole):,}".replace(",", ".")
    return f"{sign}R$ {grouped},{frac}"


def format_diff(value: float | None) -> str:
    """Signed diff vs Z reference: ``−R$ 3,34`` (U+2212) / ``+R$ …`` / ``R$ 0,00`` / ``—``."""
    if value is None:
        return "—"
    rounded = round(value, 2)
    if rounded == 0:
        return "R$ 0,00"
    if rounded < 0:
        return f"−{format_brl(abs(rounded))}"
    return f"+{format_brl(rounded)}"


def _format_pct(rate: float | None) -> str:
    return "—" if rate is None else f"{rate * 100:.0f}%"


def wilson_interval(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson 95% score interval for a binomial proportion (PICO-018).

    Pure; returns (lo, hi) fractions clamped to [0, 1]. ``n <= 0``
    yields the uninformative (0.0, 1.0).
    """
    if n <= 0:
        return (0.0, 1.0)
    p_hat = k / n
    denom = 1.0 + z * z / n
    center = (p_hat + z * z / (2 * n)) / denom
    half = z * ((p_hat * (1 - p_hat) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def _commit_rate_text(metrics: dict[str, Any]) -> str:
    """Wilson commit-rate rendering: ``k/n = % [lo%, hi%]`` (PICO-018)."""
    n_cases = metrics.get("n_cases") or 0
    n_commits = metrics.get("n_commits") or 0
    if metrics.get("commit_rate") is None or not n_cases:
        return "—"
    lo, hi = wilson_interval(n_commits, n_cases)
    pct = metrics["commit_rate"] * 100
    return f"{n_commits}/{n_cases} = {pct:.0f}% [{lo * 100:.0f}%, {hi * 100:.0f}%]"


def _format_usd(value: float | None) -> str:
    return "—" if value is None else f"${value:.4f}"


def x402_cost_line(metrics_by_arm: dict[str, dict[str, Any]] | None) -> str:
    """PICO-019 line (a): x402 ledger spend, simulated test-USDC only."""
    segments = []
    for arm, label in ((ARM_Z, "Z"), (ARM_AB, "AB"), (ARM_FULL, "FULL")):
        m = {**_empty_metrics(), **(metrics_by_arm or {}).get(arm, {})}
        segments.append(
            f"{label} total {_format_usd(m['total_spend_usdc'])} "
            f"(per paid turn {_format_usd(m['spend_per_paid_turn_usdc'])})"
        )
    return (
        "x402 USDC (simulated test-USDC ledger, separate from AWS inference): "
        + " | ".join(segments)
        + " — never summed with AWS inference USD"
    )


def aws_cost_line(n_cases: int, tier: str, cap_usd: float | None = None) -> str:
    """PICO-019 line (b): AWS/inference projection vs effective cap; actuals pending."""
    try:
        cap = tier_cap_usd(tier, cap_usd)
    except ValueError:
        cap = float(cap_usd) if cap_usd is not None else PICO_S_CAP_PER_ARM_RUN_USD
    segments = " | ".join(
        f"{arm} ${projected_arm_run_usd(arm, n_cases, PICO_MODEL_ID):.4f}" for arm in ARM_IDS
    )
    return (
        f"AWS inference USD: projected per arm-run {segments} vs ${cap:.2f} cap; "
        "actuals not metered in-process / pending console readback "
        "— never summed with x402 USDC"
    )


def _format_avg(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def _format_score(value: float | None) -> str:
    """pt-BR bench score ``0,00``–``100,00``; missing -> ``—``."""
    return "—" if value is None else f"{value:.2f}".replace(".", ",")


def _format_captured(value: float | None) -> str:
    """§4.3 captured-saving pct pt-BR 2dp + ``%``; missing -> ``—``."""
    return "—" if value is None else f"{value:.2f}".replace(".", ",") + "%"


def _empty_metrics() -> dict[str, Any]:
    return {
        "n_cases": 0,
        "n_commits": 0,
        "commit_rate": None,
        "avg_final_total_brl": None,
        "diff_vs_z_brl": None,
        "z_reference_mean_committed": None,
        "score": None,
        "n_score_cases": 0,
        "n_excluded_cases": 0,
        "pass_rate": None,
        "avg_tool_calls": None,
        "avg_paid_calls": None,
        "blocked_paid_calls": 0,
        "n_paid_turns": 0,
        "spend_per_paid_turn_usdc": None,
        "total_spend_usdc": 0.0,
        "captured_saving_pct": None,
        "captured_saving_baseline_brl": None,
        "captured_saving_optimum_brl": None,
        "captured_saving_oracle_basis": CAPTURED_SAVING_BASIS,
        "no_commit_case_ids": [],
        "n_no_commit": 0,
    }


def _commit_cell(metrics: dict[str, Any]) -> str:
    return _commit_rate_text(metrics)


#: Display-only tier aliases (Plan 83 naming; internal ids unchanged, §1).
TIER_DISPLAY_ALIASES = {"pico-s": "pico (S)", "pico-m": "nano (M)"}

#: Pre-registered divergent-case rule citation (§6, Plan 83 §5.7 / §3.2).
DIVERGENT_CASE_RULE_NOTE = (
    "Pre-registered divergent-case rule (Plan 83 §5.7 / Plan 82 §3.2): "
    "cases chosen because paid data can flip the winner."
)

#: Mandatory Wilson footnote, verbatim substance (§6, PICO-018).
WILSON_FOOTNOTE = "n=10: ±26.3pp at p=.5; 10/10 licenses ≥72% only; no significance/precision claims."


def tier_display_name(tier: str) -> str:
    return TIER_DISPLAY_ALIASES.get(tier, tier)


def tier_pin_line(tier: str) -> str:
    """Verbatim tier header pin line (§1, PICO-020)."""
    return f"{tier_display_name(tier)} — smoke/regression micro-benchmark, not leaderboard evidence"


#: §4.1 asymmetry footnote — present in product and results renderings.
ASYMMETRY_FOOTNOTE = (
    "Asymmetry note (§4.1): `z_reference_total` excludes freight (cheapest list "
    "price `min(price_s)`), while `oracle_best_total` and every actual total "
    "include shipping; the Z column is the reference. Score and diff "
    "deliberately use this asymmetry — paid arms are credited with "
    "freight+coupon savings against the free list-price floor."
)


def render_product_table(oracle_table: list[dict[str, Any]], tier_label: str) -> str:
    lines = [
        f"### {tier_display_name(tier_label)} products (oracle arm-best totals)",
        "",
    ]
    if tier_label in TIER_DISPLAY_ALIASES:
        lines += [tier_pin_line(tier_label), DIVERGENT_CASE_RULE_NOTE, ""]
    lines += [
        "| Product | Name | Brand | Flavour | CEP | Profile | Z best | AB best | FULL best | FULL store | FULL coupon |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for entry in oracle_table:
        commits = entry["commits"]
        full_coupon = commits["full"]["coupon_code"] or "—"
        lines.append(
            "| {pid} | {name} | {brand} | {flavour} | {cep} | {profile} | {z} | {ab} | {full} | {fstore} | {fcoupon} |".format(
                pid=entry["product_id"],
                name=entry["product_name"],
                brand=entry["brand"],
                flavour=entry["flavour"],
                cep=entry["cep"],
                profile=entry["profile"],
                z=format_brl(commits["z"]["total"]),
                ab=format_brl(commits["ab"]["total"]),
                full=format_brl(commits["full"]["total"]),
                fstore=commits["full"]["store"],
                fcoupon=full_coupon,
            )
        )
    return "\n".join(lines) + "\n\n" + ASYMMETRY_FOOTNOTE


#: §4.3/§6 captured-saving footnote (verbatim substance, budget sections).
CAPTURED_SAVING_FOOTNOTE = (
    "captured_saving basis: `cap-independent-upper-bound` — Plan 84 ratio-of-means vs "
    "Z-oracle/optimum means over each arm's committed subset at this budget; oracle "
    "arm-best totals have no budget-feasibility constraint (not cap-constrained "
    "achievable optima); meaningful only at/near-full commit — below that, committed "
    "subsets differ and the ratio carries the subset-bias caveat (§4.3/§11)."
)


def _d_metrics_lines(z: dict[str, Any], ab: dict[str, Any], full: dict[str, Any]) -> list[str]:
    return [
        "| Metric | Z | AB | FULL |",
        "|---|---|---|---|",
        f"| avg_tool_calls | {_format_avg(z['avg_tool_calls'])} | {_format_avg(ab['avg_tool_calls'])} | {_format_avg(full['avg_tool_calls'])} |",
        f"| avg_paid_calls | {_format_avg(z['avg_paid_calls'])} | {_format_avg(ab['avg_paid_calls'])} | {_format_avg(full['avg_paid_calls'])} |",
        f"| spend_per_paid_turn_usdc | {_format_usd(z['spend_per_paid_turn_usdc'])} | {_format_usd(ab['spend_per_paid_turn_usdc'])} | {_format_usd(full['spend_per_paid_turn_usdc'])} |",
        f"| pass_rate | {_format_pct(z['pass_rate'])} | {_format_pct(ab['pass_rate'])} | {_format_pct(full['pass_rate'])} |",
        f"| blocked_paid_calls | {z['blocked_paid_calls']} | {ab['blocked_paid_calls']} | {full['blocked_paid_calls']} |",
        f"| total_spend_usdc | {_format_usd(z['total_spend_usdc'])} | {_format_usd(ab['total_spend_usdc'])} | {_format_usd(full['total_spend_usdc'])} |",
    ]


def _budget_section_lines(
    budget: float,
    arms_cells: dict[str, Any],
    tier: str,
    oracle_table: list[dict[str, Any]],
    preflight_rows: list[dict[str, Any]] | None,
) -> list[str]:
    """One §6 budget results section (wide + D tables, captured column)."""
    projected = {
        (float(row["budget_usdc"]), row["arm"]): row["projected_usd"]
        for row in (preflight_rows or [])
    }
    metrics = {
        arm: {**_empty_metrics(), **(arms_cells.get(arm, {}).get("metrics") or {})}
        for arm in ARM_IDS
    }
    statuses = {arm: arms_cells.get(arm, {}).get("status", "COMPLETE") for arm in ARM_IDS}

    def avg_cell(arm: str) -> str:
        if statuses[arm] == "BLOCKED":
            proj = projected.get((float(budget), arm))
            return f"BLOCKED (projected ${proj:.4f} > cap)" if proj is not None else "BLOCKED"
        if statuses[arm] == "NOT_RUN":
            return "NOT_RUN"
        return format_brl(metrics[arm]["avg_final_total_brl"])

    def rest_cells(arm: str, with_diff: bool) -> list[str]:
        if statuses[arm] in ("BLOCKED", "NOT_RUN"):
            return ["—"] * (4 if with_diff else 3)
        m = metrics[arm]
        cells = [format_diff(m["diff_vs_z_brl"])] if with_diff else []
        return cells + [_commit_cell(m), _format_score(m["score"]), _format_captured(m["captured_saving_pct"])]

    def arm_cells(arm: str, with_diff: bool) -> list[str]:
        return [avg_cell(arm), *rest_cells(arm, with_diff)]

    z, ab, full = metrics[ARM_Z], metrics[ARM_AB], metrics[ARM_FULL]
    row = "| avg final total (committed subset) / commit_rate / score / captured | " + " | ".join(
        [*arm_cells(ARM_Z, False), *arm_cells(ARM_AB, True), *arm_cells(ARM_FULL, True)]
    ) + " |"
    lines = [
        "| Metric | Z avg | Z commit | Z score | Z captured | AB avg | AB diff | AB commit | AB score | AB captured | FULL avg | FULL diff | FULL commit | FULL score | FULL captured |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        row,
        "",
        (
            f"Averages are over committed subsets only — denominators differ per arm "
            f"(Z n={z['n_commits']}/{z['n_cases']}, AB n={ab['n_commits']}/{ab['n_cases']}, "
            f"FULL n={full['n_commits']}/{full['n_cases']})."
        ),
        "",
        CAPTURED_SAVING_FOOTNOTE,
        "",
        *_d_metrics_lines(z, ab, full),
        "",
        x402_cost_line(metrics),
        aws_cost_line(len(oracle_table), tier),
        "",
    ]
    return lines


def render_pico_report(
    tier: str,
    oracle_table: list[dict[str, Any]],
    arm_metrics_by_arm: dict[str, dict[str, Any]] | None = None,
    *,
    budgets: Any = None,
    by_budget: dict[str, Any] | None = None,
    preflight_rows: list[dict[str, Any]] | None = None,
) -> str:
    """Pure renderer (§6): product table + wide results table + D metrics.

    With ``by_budget`` supplied (§4.3 result shape), results render as
    one budget-labelled section per budget; without budget arguments
    the legacy single/default-budget output is unchanged.
    """
    lines = [
        f"## Benchmark pico — {tier}",
        "",
        tier_pin_line(tier),
        DIVERGENT_CASE_RULE_NOTE,
        "",
        (
            "Arms: `z-no-paid` (sem ferramentas pagas), `ab-agg-ship` (A+B aggregator+frete), "
            "`full` (FULL). Same cases, same 0.05 USDC cap, same model; arms differ only "
            "in disabled paid tools. n=1 per arm, simulated catalog/ledger — not comparable "
            "to external suites."
        ),
        "",
        render_product_table(oracle_table, tier),
        "",
    ]
    if by_budget is not None:
        budget_values = (
            [float(b) for b in budgets] if budgets is not None else [float(k) for k in by_budget]
        )
        for budget in budget_values:
            lines.append(f"budget {float(budget)!s} USDC — task_cap_usdc per case-run")
            lines.append("")
            lines += _budget_section_lines(
                budget, by_budget[str(float(budget))]["arms"], tier, oracle_table, preflight_rows
            )
        return "\n".join(lines)
    if not arm_metrics_by_arm:
        lines.append("Results: not run yet.")
        lines.append("x402 USDC (simulated test-USDC ledger, separate from AWS inference): not run yet")
        lines.append(aws_cost_line(len(oracle_table), tier))
        lines.append("")
        return "\n".join(lines)
    metrics = {arm: {**_empty_metrics(), **arm_metrics_by_arm.get(arm, {})} for arm in ARM_IDS}
    z, ab, full = metrics[ARM_Z], metrics[ARM_AB], metrics[ARM_FULL]
    lines += [
        "| Metric | Z avg | Z commit | Z score | AB avg | AB diff | AB commit | AB score | FULL avg | FULL diff | FULL commit | FULL score |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
        "| avg final total (committed subset) / commit_rate / score | {za} | {zc} | {zs} | {aa} | {ad} | {ac} | {asc} | {fa} | {fd} | {fc} | {fsc} |".format(
            za=format_brl(z["avg_final_total_brl"]),
            zc=_commit_cell(z),
            zs=_format_score(z["score"]),
            aa=format_brl(ab["avg_final_total_brl"]),
            ad=format_diff(ab["diff_vs_z_brl"]),
            ac=_commit_cell(ab),
            asc=_format_score(ab["score"]),
            fa=format_brl(full["avg_final_total_brl"]),
            fd=format_diff(full["diff_vs_z_brl"]),
            fc=_commit_cell(full),
            fsc=_format_score(full["score"]),
        ),
        "",
        (
            f"Averages are over committed subsets only — denominators differ per arm "
            f"(Z n={z['n_commits']}/{z['n_cases']}, AB n={ab['n_commits']}/{ab['n_cases']}, "
            f"FULL n={full['n_commits']}/{full['n_cases']}). Z is the reference column "
            f"(its diff is defined as `R$ 0,00`); an empty committed subset renders "
            f"avg/diff as `—`, never 0.00, while the score stays defined. Negative "
            f"diff = saving vs the mean `z_reference_total` over that arm's "
            f"committed subset (not realized Z avg)."
        ),
        "",
        (
            f"Scores are 100 × mean term over denom>0 cases (denom>0: "
            f"{z['n_score_cases']}/{z['n_cases']}; excluded denom≤0 cases counted: "
            f"{z['n_excluded_cases']}). No-commit terms count 0 inside the mean."
        ),
        "",
        WILSON_FOOTNOTE,
        "",
        ASYMMETRY_FOOTNOTE,
        "",
        *_d_metrics_lines(z, ab, full),
        "",
        x402_cost_line(metrics),
        aws_cost_line(len(oracle_table), tier),
        "",
    ]
    return "\n".join(lines)


def headline_for_metrics(arm_metrics_by_arm: dict[str, dict[str, Any]]) -> str:
    """LOG/README headline line (§6 template, §4.1 scores + denom count)."""
    metrics = {arm: {**_empty_metrics(), **arm_metrics_by_arm.get(arm, {})} for arm in ARM_IDS}
    z, ab, full = metrics[ARM_Z], metrics[ARM_AB], metrics[ARM_FULL]
    counts = next((m for m in (z, ab, full) if m["n_cases"]), z)
    return (
        f"Z {format_brl(z['avg_final_total_brl'])} (commit {_commit_rate_text(z)}, "
        f"score {_format_score(z['score'])}) | "
        f"AB {format_brl(ab['avg_final_total_brl'])} (diff {format_diff(ab['diff_vs_z_brl'])}, "
        f"commit {_commit_rate_text(ab)}, score {_format_score(ab['score'])}) | "
        f"FULL {format_brl(full['avg_final_total_brl'])} (diff {format_diff(full['diff_vs_z_brl'])}, "
        f"commit {_commit_rate_text(full)}, score {_format_score(full['score'])}) | "
        f"denom>0: {counts['n_score_cases']}/{counts['n_cases']} "
        f"(excluded counted: {counts['n_excluded_cases']})"
    )


# --------------------------------------------------------------------------
# Config hash + LOG entry (§6)
# --------------------------------------------------------------------------


def pico_config_hash(
    tier: str,
    arm_ids: Any,
    cap_per_arm_run_usd: float,
    model_id: str | None,
    case_names: Any,
) -> str:
    """12-hex sha256 of canonical {tier, arms, cap, model_id, case names}.

    ``cap_per_arm_run_usd`` is the *effective* cap: a waiver override
    (PICO-022) therefore changes the digest deliberately and is never
    silent. With the regional default model (PICO-021) the default
    digest differs from the pre-amendment global-id digest
    (``59317a81c748`` for the S tier at global/0.10) because both the
    model id and, when used, the cap are hash inputs.
    """
    payload = {
        "tier": tier,
        "arms": list(arm_ids),
        "cap_per_arm_run_usd": cap_per_arm_run_usd,
        "model_id": model_id,
        "case_names": list(case_names),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def _arm_short_label(arm: str) -> str:
    return {ARM_Z: "Z", ARM_AB: "AB", ARM_FULL: "FULL"}.get(arm, arm)


def _no_commit_failures_line(no_commit_by_arm: dict[str, Any] | None) -> str:
    """Per-arm no-commit case ids + counts (PICO-020 named failures)."""
    segments = []
    for arm in ARM_IDS:
        ids = list((no_commit_by_arm or {}).get(arm, []))
        segments.append(f"{_arm_short_label(arm)} [{', '.join(ids)}] ({len(ids)})")
    return "- no_commit_failures: " + " | ".join(segments)


def _x402_log_line(x402_totals: dict[str, tuple[float | None, float | None]] | None) -> str:
    """PICO-019 line (a) for LOG entries: total + per paid turn, per arm."""
    segments = []
    for arm in ARM_IDS:
        total, per_turn = (x402_totals or {}).get(arm, (None, None))
        segments.append(
            f"{_arm_short_label(arm)} total {_format_usd(total)} (per paid turn {_format_usd(per_turn)})"
        )
    return "- x402_usdc (simulated test-USDC, separate from AWS): " + " | ".join(segments)


def _cap_override_line(tier: str, cap_override: float) -> str:
    """Waiver recording line, rendered only when an override was used (PICO-022)."""
    try:
        default_cap = tier_cap_usd(tier)
    except ValueError:
        default_cap = PICO_S_CAP_PER_ARM_RUN_USD
    return (
        f"- cap_override_usd: ${float(cap_override):.2f} (waiver override recorded; "
        f"default cap ${default_cap:.2f}, effective cap ${float(cap_override):.2f})"
    )


def render_log_entry(
    *,
    date: str,
    tier: str,
    status: str,
    config_digest: str,
    short_commit: str,
    projections: dict[str, float],
    headline: str,
    notes: str,
    actual_usd: str = "pending console readback",
    model_id: str | None = None,
    x402_totals: dict[str, tuple[float | None, float | None]] | None = None,
    no_commit_by_arm: dict[str, Any] | None = None,
    cap_override: float | None = None,
    budgets: Any = None,
) -> str:
    """One LOG entry (§6): date/commit/model/config pins, two-line cost
    disclosure (never summed), headline, named no-commit failures."""
    projected = " | ".join(
        f"{arm} ${_format_usd(projections.get(arm))[1:]}" if arm in projections else f"{arm} —"
        for arm in ARM_IDS
    )
    aws_line = (
        "- aws_inference_usd: projected "
        + projected
        + f" vs ${tier_cap_usd(tier, cap_override) if tier in TIER_CAPS_USD else (float(cap_override) if cap_override is not None else PICO_S_CAP_PER_ARM_RUN_USD):.2f} cap"
        + " | actual: not metered in-process / pending console readback"
    )
    override_lines = [_cap_override_line(tier, cap_override)] if cap_override is not None else []
    budget_lines = []
    if budgets is not None:
        budget_lines.append(
            "- budgets_usdc: "
            + ", ".join(str(float(b)) for b in budgets)
            + f" | captured_saving_oracle_basis: {CAPTURED_SAVING_BASIS}"
        )
    return "\n".join(
        [
            f"## {date} — {tier} — {status}",
            f"- date: {date} | commit: {short_commit} | model: {model_id or '—'} | config: {config_digest}",
            f"- projected_usd: {projected} | actual tokens: not metered in-process | actual_usd: {actual_usd}",
            *override_lines,
            _x402_log_line(x402_totals),
            aws_line,
            *budget_lines,
            f"- headline: {headline}",
            _no_commit_failures_line(no_commit_by_arm),
            f"- notes: {notes}",
            "",
        ]
    )


# --------------------------------------------------------------------------
# Runner (§8)
# --------------------------------------------------------------------------


def _load_pico_tier(
    tier: str,
) -> tuple[list[Any], dict[str, OrderCommit], dict[str, tuple[float, float]], dict[str, float]]:
    from pico_cases import (
        PICO_EXPECTED_COMMITS_M,
        PICO_EXPECTED_COMMITS_S,
        PICO_M_CASES,
        PICO_ORACLE_TABLE_M,
        PICO_ORACLE_TABLE_S,
        PICO_S_CASES,
    )

    cases = PICO_S_CASES if tier == "pico-s" else PICO_M_CASES
    expected_raw = PICO_EXPECTED_COMMITS_S if tier == "pico-s" else PICO_EXPECTED_COMMITS_M
    expected = {name: OrderCommit(**data) for name, data in expected_raw.items()}
    oracle_table = PICO_ORACLE_TABLE_S if tier == "pico-s" else PICO_ORACLE_TABLE_M
    references = references_from_table(oracle_table)
    return cases, expected, references, z_oracle_from_table(oracle_table)


def _preflight_rows(
    budgets: list[float], projections: dict[str, float], cap: float
) -> list[dict[str, Any]]:
    """§5 rows: budgets outer × arms inner, projections budget-independent."""
    rows = []
    for budget in budgets:
        for arm in ARM_IDS:
            rows.append(
                {
                    "budget_usdc": float(budget),
                    "arm": arm,
                    "projected_usd": projections[arm],
                    "cap_usd": cap,
                    "status": "PASS" if projections[arm] <= cap + 1e-12 else "BLOCKED",
                }
            )
    return rows


def _pico_preflight(
    tier: str,
    cases: list[Any],
    model_id: str | None,
    cap_override: float | None = None,
    budgets: list[float] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    budget_values = [0.05] if budgets is None else list(budgets)
    cap = tier_cap_usd(tier, cap_override)
    projections = {arm: projected_arm_run_usd(arm, len(cases), model_id) for arm in ARM_IDS}
    digest = pico_config_hash(tier, ARM_IDS, cap, model_id, [c["name"] for c in cases])
    rows = _preflight_rows(budget_values, projections, cap)
    result: dict[str, Any] = {
        "tier": tier,
        "status": "BLOCKED",
        "model_id": model_id,
        "config_hash": digest,
        "cap_usd": cap,
        "cap_override_usd": cap_override,
        "cap_per_arm_run_usd": cap,
        "projections_usd": projections,
        "error": None,
        "completed_case_runs": 0,
        "budgets": budget_values,
        "preflight_rows": rows,
        "by_budget": {},
        "arms": {},
    }
    return result, rows


def _budget_case_copy(case: Any, budget: float) -> Any:
    """Deep copy of a committed case with only the row budget overridden (§2)."""
    copied = copy.deepcopy(case)
    copied["metadata"]["task_cap_usdc"] = float(budget)
    return copied


def _pico_case_row(case: Any, case_result: RunResult, budget: float) -> dict[str, Any]:
    return {
        "name": case["name"],
        "commits": [c.model_dump() for c in case_result.commits],
        "spend_usdc": case_result.spend_usdc,
        "trajectory": case_result.trajectory,
        "blocked_calls": case_result.blocked_calls,
        "budget_usdc": float(budget),
    }


def _run_pico_cases_for_arm(
    arm: str,
    cases: list[Any],
    model_id: str | None,
    results_by_arm: dict[str, list[RunResult]],
    cases_by_arm: dict[str, list[Any]],
    rows_by_arm: dict[str, list[dict[str, Any]]],
    budget: float,
) -> int:
    completed = 0
    for case in cases:
        ledger = InMemoryLedger()
        case_result = run_case(
            case,
            "all",
            ledger,
            executor=PicoInProcessExecutor(),
            disabled_tools=ARM_DISABLED_TOOLS[arm],
            model=model_id,
        )
        results_by_arm[arm].append(case_result)
        cases_by_arm[arm].append(case)
        rows_by_arm[arm].append(_pico_case_row(case, case_result, budget))
        completed += 1
    return completed


def _new_pico_run_rows() -> tuple[dict[str, list[RunResult]], dict[str, list[Any]], dict[str, list[dict[str, Any]]]]:
    return (
        {arm: [] for arm in ARM_IDS},
        {arm: [] for arm in ARM_IDS},
        {arm: [] for arm in ARM_IDS},
    )


def _pico_metrics_by_arm(
    cases_by_arm: dict[str, list[Any]],
    results_by_arm: dict[str, list[RunResult]],
    expected: dict[str, OrderCommit],
    references: dict[str, tuple[float, float]],
    z_oracle_by_name: dict[str, float] | None = None,
) -> dict[str, dict[str, Any]]:
    metrics_by_arm: dict[str, dict[str, Any]] = {}
    for arm in ARM_IDS:
        if results_by_arm[arm]:
            metrics_by_arm[arm] = arm_metrics(
                cases_by_arm[arm], results_by_arm[arm], expected, references, z_oracle_by_name
            )
    _apply_z_diffs(metrics_by_arm)
    return metrics_by_arm


def _pico_arms_result(
    rows_by_arm: dict[str, list[dict[str, Any]]], metrics_by_arm: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    return {
        arm: {"metrics": metrics_by_arm.get(arm), "cases": rows_by_arm[arm]}
        for arm in ARM_IDS
        if rows_by_arm[arm] or arm in metrics_by_arm
    }


def _pico_status(error: str | None, completed: int) -> str:
    if error is None:
        return "COMPLETE"
    if completed:
        return "PARTIAL"
    return "BLOCKED"


def _write_pico_results(result: dict[str, Any], results_path: str | None, completed: int) -> None:
    if not results_path or not completed:
        return
    parent = os.path.dirname(os.path.abspath(results_path))
    os.makedirs(parent, exist_ok=True)
    with open(results_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False)


def _blocked_arms_by_budget(
    rows: list[dict[str, Any]], budgets: list[float]
) -> dict[float, set[str]]:
    blocked: dict[float, set[str]] = {float(b): set() for b in budgets}
    for row in rows:
        if row["status"] == "BLOCKED":
            blocked[float(row["budget_usdc"])].add(row["arm"])
    return blocked


def _first_blocked_row_error(rows: list[dict[str, Any]]) -> str | None:
    for row in rows:
        if row["status"] == "BLOCKED":
            return (
                f"projected over cap: {row['arm']} ${row['projected_usd']:.4f} "
                f"> ${row['cap_usd']:.2f} (budget {row['budget_usdc']:g} USDC)"
            )
    return None


def _execute_budget_cells(
    budget_cases: list[Any],
    model_id: str | None,
    blocked_arms: set[str],
    budget: float,
) -> tuple[dict[str, list[RunResult]], dict[str, list[Any]], dict[str, list[dict[str, Any]]], dict[str, str], int, str | None]:
    results_by_arm, cases_by_arm, rows_by_arm = _new_pico_run_rows()
    cell_status: dict[str, str] = {}
    completed = 0
    error: str | None = None
    for arm in ARM_IDS:
        if arm in blocked_arms:
            cell_status[arm] = "BLOCKED"
            continue
        try:
            completed += _run_pico_cases_for_arm(
                arm, budget_cases, model_id, results_by_arm, cases_by_arm, rows_by_arm, budget
            )
            cell_status[arm] = "COMPLETE"
        except Exception as exc:  # noqa: BLE001 - recorded honestly per §8(3)
            error = f"{type(exc).__name__}: {exc}"
            cell_status[arm] = "PARTIAL" if results_by_arm[arm] else "BLOCKED"
            break
    for arm in ARM_IDS:
        cell_status.setdefault(arm, "NOT_RUN")
    return results_by_arm, cases_by_arm, rows_by_arm, cell_status, completed, error


def _budget_row_status(cell_status: dict[str, str], completed: int) -> str:
    if all(status == "COMPLETE" for status in cell_status.values()):
        return "COMPLETE"
    if completed == 0:
        return "BLOCKED"
    return "PARTIAL"


def _budget_row_arms(
    cell_status: dict[str, str],
    metrics_by_arm: dict[str, dict[str, Any]],
    rows_by_arm: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    return {
        arm: {"status": cell_status[arm], "metrics": metrics_by_arm.get(arm), "cases": rows_by_arm[arm]}
        for arm in ARM_IDS
    }


def _run_pico_budget_row(
    budget: float,
    cases: list[Any],
    expected: dict[str, OrderCommit],
    references: dict[str, tuple[float, float]],
    z_oracle_by_name: dict[str, float],
    model_id: str | None,
    blocked_arms: set[str],
) -> tuple[dict[str, Any], int, str | None]:
    """One budget row (§4.3): guard-blocked cells skip with zero constructions."""
    budget_cases = [_budget_case_copy(case, budget) for case in cases]
    results_by_arm, cases_by_arm, rows_by_arm, cell_status, completed, error = _execute_budget_cells(
        budget_cases, model_id, blocked_arms, budget
    )
    metrics_by_arm = _pico_metrics_by_arm(
        cases_by_arm, results_by_arm, expected, references, z_oracle_by_name
    )
    budget_row = {
        "budget_usdc": float(budget),
        "captured_saving_oracle_basis": CAPTURED_SAVING_BASIS,
        "status": _budget_row_status(cell_status, completed),
        "error": error,
        "arms": _budget_row_arms(cell_status, metrics_by_arm, rows_by_arm),
    }
    return budget_row, completed, error


def _not_run_budget_row(budget: float) -> dict[str, Any]:
    arms = {
        arm: {"status": "NOT_RUN", "metrics": None, "cases": []} for arm in ARM_IDS
    }
    return {
        "budget_usdc": float(budget),
        "captured_saving_oracle_basis": CAPTURED_SAVING_BASIS,
        "status": "BLOCKED",
        "error": None,
        "arms": arms,
    }


def _pico_top_status(
    by_budget: dict[str, Any], completed: int, mid_error: str | None
) -> str:
    """§4.3 top status: BLOCKED iff 0 completed; PARTIAL on skips/errors."""
    if completed == 0:
        return "BLOCKED"
    if mid_error is not None:
        return "PARTIAL"
    for budget_row in by_budget.values():
        for cell in budget_row["arms"].values():
            if cell["status"] != "COMPLETE":
                return "PARTIAL"
    return "COMPLETE"


def run_pico(
    tier: str,
    *,
    go: bool = False,
    model_id: str | None = PICO_MODEL_ID,
    results_path: str | None = None,
    cap_usd: float | None = None,
    budgets: Any = None,
) -> dict[str, Any]:
    """Run one pico tier in-process. ``pico-m`` refuses without ``go``.

    Order (§2): M refusal -> tier check -> budget parse -> per-row
    guard preflight (§5) -> runs budgets-outer/arm/case on deep-copied
    cases carrying each row's ``task_cap_usdc``. A guard-BLOCKED row is
    skipped with zero constructions (top ``PARTIAL`` unless every row
    is blocked, then ``BLOCKED`` with the first blocked row as error);
    a mid-run exception aborts the sweep (remaining cells ``NOT_RUN``).
    Result schema per §4.3 (``by_budget`` + legacy first-budget
    ``arms`` alias). Results JSON is written only when the caller
    provides ``results_path`` and at least one case-run completed.
    """
    if tier == "pico-m" and not go:
        raise PicoMRunRefused(
            "pico-m is defined-not-run (Plan 82 §8): pass go=True only with an "
            "explicit human/coordinator authorization"
        )
    if tier not in TIER_CAPS_USD:
        raise ValueError(f"unknown pico tier: {tier!r}")
    budget_values = parse_budgets(budgets)
    cases, expected, references, z_oracle = _load_pico_tier(tier)
    result, rows = _pico_preflight(
        tier, cases, model_id, cap_override=cap_usd, budgets=budget_values
    )
    blocked_by_budget = _blocked_arms_by_budget(rows, budget_values)
    by_budget: dict[str, Any] = {}
    completed_total = 0
    mid_error: str | None = None
    aborted = False
    for budget in budget_values:
        key = str(float(budget))
        if aborted:
            by_budget[key] = _not_run_budget_row(budget)
            continue
        budget_row, done, budget_error = _run_pico_budget_row(
            budget,
            cases,
            expected,
            references,
            z_oracle,
            model_id,
            blocked_by_budget[float(budget)],
        )
        by_budget[key] = budget_row
        completed_total += done
        if budget_error is not None:
            mid_error = budget_error
            aborted = True
    result["by_budget"] = by_budget
    result["arms"] = by_budget[str(float(budget_values[0]))]["arms"]
    result["completed_case_runs"] = completed_total
    result["status"] = _pico_top_status(by_budget, completed_total, mid_error)
    if mid_error is not None:
        result["error"] = mid_error
    elif completed_total == 0:
        result["error"] = _first_blocked_row_error(rows)
    else:
        result["error"] = None
    _write_pico_results(result, results_path, completed_total)
    return result


def main(argv: list[str] | None = None) -> int:
    """Minimal CLI: ``python -m pico [pico-s|pico-m] [--go] [--results PATH]``."""
    import argparse

    parser = argparse.ArgumentParser(description="Plan 82 pico benchmark runner")
    parser.add_argument("tier", nargs="?", default="pico-s")
    parser.add_argument("--go", action="store_true", help="explicit authorization (required for pico-m)")
    parser.add_argument("--model", default=PICO_MODEL_ID)
    parser.add_argument(
        "--cap-usd",
        type=float,
        default=None,
        help="waiver override of the per-arm-run cap (recorded when used, PICO-022)",
    )
    parser.add_argument("--results", default=None)
    parser.add_argument(
        "--budgets",
        default=None,
        help='comma-separated budget rows, e.g. "0.03,0.05" (default single 0.05 row, PICO-024)',
    )
    args = parser.parse_args(argv)
    outcome = run_pico(
        args.tier,
        go=args.go,
        model_id=args.model,
        results_path=args.results,
        cap_usd=args.cap_usd,
        budgets=args.budgets,
    )
    print(
        json.dumps(
            {
                "tier": outcome["tier"],
                "status": outcome["status"],
                "error": outcome["error"],
                "config_hash": outcome["config_hash"],
                "cap_usd": outcome.get("cap_usd"),
                "cap_override_usd": outcome.get("cap_override_usd"),
                "budgets": outcome.get("budgets"),
                "preflight_rows": outcome.get("preflight_rows"),
                "projections_usd": outcome["projections_usd"],
                "completed_case_runs": outcome["completed_case_runs"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
