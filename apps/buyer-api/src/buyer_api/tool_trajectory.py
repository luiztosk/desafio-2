"""Per-turn tool trajectory collector (Plan 80 BE-1, ACC-117/ACC-121).

Strands-free core plus a lazy strands adapter, mirroring
``progress.py``: importing this module imports no ``strands`` and
constructs nothing (no boto3 at top level).

The collector records one bounded entry per tool call (allowlisted
scalar params only, bounded result, ``customer_profile`` and the
``get_checkout_context`` result never recorded) for the additive
TRACE ``tool_calls`` field. Observation is purely additive: it never
cancels, reserves, settles, or alters any tool result, and its
callbacks never raise.
"""

import copy
import json
from typing import Any

from .hooks import TOOL_PRICES_USDC

MAX_TOOL_CALLS = 64
MAX_RESULT_CHARS = 500
MAX_PARAMS_CHARS = 250

_COMPACT_DUMPS_KWARGS: dict[str, Any] = {
    "ensure_ascii": False,
    "separators": (",", ":"),
}

_SCALAR_KEYS: dict[str, tuple[str, ...]] = {
    "product_catalog": ("product_id", "name", "brand", "store"),
    "aggregator_coupons": ("product_id", "limit"),
    "store_applicable_coupons": ("store",),
    "shipping_quotes": ("store", "postal_code"),
}
_CART_TOOLS = ("store_applicable_coupons", "shipping_quotes")
_CART_ITEM_KEYS = ("product_id", "qty")
_COMMIT_KEYS = ("store", "product_id", "coupon_code")
_MISSING = object()


def _compact_len(value: Any) -> int | None:
    """Compact serialized length, or ``None`` when dumps fails."""
    try:
        return len(json.dumps(value, **_COMPACT_DUMPS_KWARGS))
    except Exception:  # noqa: BLE001  (bound check degrades to omit)
        return None


def _fits(value: Any) -> bool:
    """True when the compact serialization fits the params bound."""
    length = _compact_len(value)
    return length is not None and length <= MAX_PARAMS_CHARS


def _is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _scalar_subset(source: dict, keys: tuple[str, ...]) -> dict:
    """Scalar-valued keys present in ``source``, in ``keys`` order."""
    subset: dict[str, Any] = {}
    for key in keys:
        if key in source and _is_scalar(source[key]):
            subset[key] = source[key]
    return subset


def _admit_scalars(params: dict, source: dict, keys: tuple[str, ...]) -> dict:
    """Sequentially admit scalar keys while the bound holds."""
    admitted = dict(params)
    for key in keys:
        if key not in source or not _is_scalar(source[key]):
            continue
        trial = dict(admitted)
        trial[key] = source[key]
        if _fits(trial):
            admitted = trial
    return admitted


def _commit_value(tool_input: dict) -> Any:
    """Reduced nested commit dict, or ``_MISSING`` when not a dict."""
    commit = tool_input.get("commit")
    if not isinstance(commit, dict):
        return _MISSING
    return _scalar_subset(commit, _COMMIT_KEYS)


def _cart_items(value: Any) -> list[dict] | None:
    """Reduced cart items, or ``None`` when ``value`` is not a list."""
    if not isinstance(value, list):
        return None
    items: list[dict] = []
    for item in value:
        if isinstance(item, dict):
            items.append(_scalar_subset(item, _CART_ITEM_KEYS))
    return items


def _admit_cart(params: dict, tool_input: dict) -> dict:
    """Admit cart items one by one under the params bound."""
    if "cart" not in tool_input:
        return params
    items = _cart_items(tool_input["cart"])
    if items is None:
        return params
    if not items:
        trial = dict(params)
        trial["cart"] = []
        return trial if _fits(trial) else params
    admitted_items: list[dict] = []
    admitted = params
    for item in items:
        trial = dict(admitted)
        trial["cart"] = [*admitted_items, item]
        if _fits(trial):
            admitted_items.append(item)
            admitted = trial
    if admitted_items:
        admitted["cart"] = admitted_items
    return admitted


def _bounded_params(tool_name: str, tool_input: Any) -> dict:
    """Allowlisted params for one call, serialized within the bound."""
    if not isinstance(tool_input, dict):
        return {}
    if tool_name == "commit_order":
        commit = _commit_value(tool_input)
        if commit is _MISSING:
            return {}
        trial = {"commit": commit}
        return trial if _fits(trial) else {}
    keys = _SCALAR_KEYS.get(tool_name)
    if keys is None:
        return {}
    params = _admit_scalars({}, tool_input, keys)
    if tool_name in _CART_TOOLS:
        params = _admit_cart(params, tool_input)
    return params


def _bounded_result(tool_name: Any, result: Any) -> str | None:
    """Bounded result text; always ``None`` for the profile-bearing tool."""
    if tool_name == "get_checkout_context" or result is None:
        return None
    if isinstance(result, str):
        return result[:MAX_RESULT_CHARS]
    try:
        dumped = json.dumps(result, **_COMPACT_DUMPS_KWARGS)
    except Exception:  # noqa: BLE001  (serialization degrades to null)
        return None
    return dumped[:MAX_RESULT_CHARS]


def _usable_id(tool_use_id: Any) -> bool:
    return isinstance(tool_use_id, str) and bool(tool_use_id)


def _prices_from(source: Any) -> dict[str, float]:
    """Defensive ``{str: float}`` price map; unconvertible entries drop."""
    prices: dict[str, float] = {}
    try:
        items = source.items()
    except Exception:  # noqa: BLE001  (non-mapping prices degrade to free)
        return prices
    for tool, price in items:
        try:
            prices[str(tool)] = float(price)
        except Exception:  # noqa: BLE001, S112  (unconvertible -> tool is free)
            continue
    return prices


def _valid_store(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _unwrap_payload(result: Any, key: str) -> dict | None:
    if not isinstance(result, dict):
        return None
    if key in result:
        return result
    content = result.get("content")
    if not isinstance(content, list):
        return result
    for item in content:
        if isinstance(item, dict) and isinstance(item.get("json"), dict):
            return item["json"]
    return result


def _entry_store(entry: Any) -> str | None:
    params = entry.get("params") if isinstance(entry, dict) else None
    if not isinstance(params, dict):
        return None
    return _valid_store(params.get("store"))


def _standard_shipping_cost(payload: dict) -> float | None:
    options = payload.get("options")
    if not isinstance(options, list):
        return None
    for option in options:
        if isinstance(option, dict) and option.get("method") == "standard":
            return _numeric(option.get("cost"))
    return None


def _joined_total(store: Any, exact: Any, shipping_by_store: dict) -> dict | None:
    valid = _valid_store(store)
    if valid is None or store not in shipping_by_store:
        return None
    exact_num = _numeric(exact)
    shipping_num = _numeric(shipping_by_store.get(store))
    if exact_num is None or shipping_num is None:
        return None
    return {"store": valid, "total": round(exact_num + shipping_num, 2)}


def _joined_totals(exact_by_store: Any, shipping_by_store: Any) -> list[dict]:
    if not isinstance(exact_by_store, dict) or not isinstance(shipping_by_store, dict):
        return []
    joined: list[dict] = []
    for store, exact in exact_by_store.items():
        total = _joined_total(store, exact, shipping_by_store)
        if total is not None:
            joined.append(total)
    return joined


def build_comparison(
    exact_by_store: Any,
    shipping_by_store: Any,
    committed_store: Any = None,
) -> dict | None:
    """Joined per-store totals, or ``None`` when fewer than two join."""
    stores = _joined_totals(exact_by_store, shipping_by_store)
    if len(stores) < 2:
        return None
    stores.sort(key=lambda entry: (entry["total"], entry["store"]))
    best = stores[0]
    committed = _valid_store(committed_store)
    return {
        "stores": stores,
        "best_store": best["store"],
        "best_total": best["total"],
        "winner_mismatch": committed is not None and committed != best["store"],
    }


class ToolTrajectoryCollector:
    """Strands-free per-turn collector of bounded tool-call entries."""

    def __init__(self, prices: Any = None) -> None:
        source = TOOL_PRICES_USDC if prices is None else prices
        self._prices = _prices_from(source)
        self._entries: list[dict] = []
        self._pending_by_id: dict[str, list[tuple[dict, bool]]] = {}
        self._pending_by_name: dict[str, list[tuple[dict, bool]]] = {}
        self._exact_by_store: dict[str, float] = {}
        self._shipping_by_store: dict[str, float] = {}

    def before_tool_call(
        self,
        tool_name: Any,
        tool_use_id: Any = None,
        tool_input: Any = None,
        *,
        cancelled: Any = False,
    ) -> None:
        """Append one provisional entry (``blocked`` until a clean after)."""
        try:
            if not isinstance(tool_name, str) or not tool_name:
                return
            if len(self._entries) >= MAX_TOOL_CALLS:
                return
            cancelled_bool = bool(cancelled)
            try:
                params = _bounded_params(tool_name, tool_input)
            except Exception:  # noqa: BLE001  (params degrade to {})
                params = {}
            entry = {
                "seq": len(self._entries) + 1,
                "tool": tool_name,
                "kind": "paid" if tool_name in self._prices else "free",
                "outcome": "blocked",
                "spend_usdc": 0.0,
                "params": params,
                "result": None,
            }
            self._entries.append(entry)
            pending = (entry, cancelled_bool)
            if _usable_id(tool_use_id):
                self._pending_by_id.setdefault(tool_use_id, []).append(pending)
            else:
                self._pending_by_name.setdefault(tool_name, []).append(pending)
        except Exception:  # noqa: BLE001  (callbacks never raise)
            return

    def after_tool_call(
        self,
        tool_name: Any,
        tool_use_id: Any = None,
        *,
        exception: Any = None,
        duration: Any = None,
        result: Any = None,
    ) -> None:
        """Pair with the pending entry and finalize outcome/spend/result."""
        try:
            paired = self._pop_pending(tool_name, tool_use_id)
            if paired is None:
                return
            entry, cancelled_before = paired
            done = (
                exception is None and duration is not None and not cancelled_before
            )
            if done:
                entry["outcome"] = "done"
                if entry["kind"] == "paid":
                    entry["spend_usdc"] = self._prices.get(entry["tool"], 0.0)
                try:
                    self._capture_comparison(entry, result)
                except Exception:  # noqa: BLE001, S110  (capture never fails entry)
                    pass
            entry["result"] = _bounded_result(entry["tool"], result)
        except Exception:  # noqa: BLE001  (callbacks never raise)
            return

    def _pop_pending(
        self, tool_name: Any, tool_use_id: Any
    ) -> tuple[dict, bool] | None:
        """Next pending pair by id or FIFO-per-name; ``None`` when orphan."""
        if _usable_id(tool_use_id):
            queue = self._pending_by_id.get(tool_use_id)
            if not queue:
                return None
            paired = queue.pop(0)
            if not queue:
                del self._pending_by_id[tool_use_id]
            return paired
        if not isinstance(tool_name, str):
            return None
        queue = self._pending_by_name.get(tool_name)
        if not queue:
            return None
        paired = queue.pop(0)
        if not queue:
            del self._pending_by_name[tool_name]
        return paired

    def _capture_comparison(self, entry: dict, result: Any) -> None:
        tool = entry.get("tool")
        if tool == "store_applicable_coupons":
            self._capture_exact(entry, result)
        elif tool == "shipping_quotes":
            self._capture_shipping(entry, result)

    def _capture_exact(self, entry: dict, result: Any) -> None:
        payload = _unwrap_payload(result, "subtotal_after_discount")
        if payload is None:
            return
        store = _entry_store(entry)
        value = _numeric(payload.get("subtotal_after_discount"))
        if store is None or value is None:
            return
        self._exact_by_store[store] = value

    def _capture_shipping(self, entry: dict, result: Any) -> None:
        payload = _unwrap_payload(result, "options")
        if payload is None:
            return
        store = _valid_store(payload.get("store")) or _entry_store(entry)
        cost = _standard_shipping_cost(payload)
        if store is None or cost is None:
            return
        self._shipping_by_store[store] = cost

    def comparison(self, committed_store: Any = None) -> dict | None:
        """Joined exact+shipping comparison for captured stores."""
        return build_comparison(
            dict(self._exact_by_store),
            dict(self._shipping_by_store),
            committed_store,
        )

    def entries(self) -> list[dict]:
        """Deep copy of the retained entries in call order."""
        return copy.deepcopy(self._entries)


# ---------------------------------------------------------------------------
# Strands adapter (lazy): importing this module never imports strands.
# The adapter class lives at module level in ``tool_trajectory_hook``
# (loaded here on first use only), so mutmut can trampoline it.
# ---------------------------------------------------------------------------
def create_tool_trajectory_hook(collector: Any) -> Any:
    """Build the strands trajectory adapter (imports strands lazily)."""
    from .tool_trajectory_hook import ToolTrajectoryHook  # lazy

    return ToolTrajectoryHook(collector)


def __getattr__(name: str) -> Any:
    # PEP 562 lazy export: `from buyer_api.tool_trajectory import
    # ToolTrajectoryHook` imports strands only when actually accessed.
    if name == "ToolTrajectoryHook":
        from .tool_trajectory_hook import ToolTrajectoryHook  # lazy

        return ToolTrajectoryHook
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
