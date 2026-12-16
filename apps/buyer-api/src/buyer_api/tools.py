"""Agent-facing tools for the buyer agent.

- get_checkout_context: read-only access to user context (postal code CEP, shipping method, customer profile).
- commit_offer: records the best offer found (store, product_id, coupon); recording is not a purchase.
- clear_product_lock: clears the product lock so the user can compare again.
- PaidTools: the three paid tools (Plan 23 §2.3/§2.5), delegating to an
  injected ``PaidCallExecutor`` — tool bodies never construct KMS/HTTP
  clients; composition (executor + transport + signer + recorder + ledger
  core) is injected by the composition root.
- PaidTools.catalog_product / PaidTools.search_products: internal free
  (non-x402) presentation reads over the executor's transport, never spend
  (Plan 60 §4); their model-facing wrapper ``product_catalog`` is exposed
  via ``PaidTools.model_tools()``.
"""

from typing import Any

from shared_python.schemas import OrderCommit

from .paid import (
    AggregatorCouponsInput,
    ApplicableCouponsInput,
    CartItem,
    PaidCallExecutor,
    SellerTimeoutError,
    ShippingQuoteInput,
    aggregator_request,
    applicable_request,
    shipping_request,
)


def _is_invalid(value: Any) -> bool:
    return not isinstance(value, str) or not value.strip()


def get_checkout_context(tool_context: Any) -> dict[str, Any]:
    """Return the user's context from invocation_state: postal code (CEP), shipping method, and customer profile. Read-only.

    The agent reads postal_code, shipping_method, and customer_profile here; it never
    writes them. Postal code and shipping live in DynamoDB and are injected fresh per
    request via invocation_state — never in agent.state, never in the prompt.
    """
    inv = tool_context.invocation_state
    postal_code = inv.get("user_postal_code")
    shipping = inv.get("shipping_method")
    profile = inv.get("customer_profile", {})
    if not postal_code:
        return {
            "postal_code": None,
            "shipping_method": shipping,
            "error": "User has not configured a postal code yet.",
        }
    return {
        "postal_code": postal_code,
        "shipping_method": shipping,
        "customer_profile": profile,
    }


def _clear_draft(state: Any) -> None:
    state.set("draft_product_id", None)
    state.set("draft_store", None)
    state.set("draft_product_name", None)


# The strands loop may pass ``commit`` as a plain dict, so dict input is
# normalized to OrderCommit below; direct OrderCommit callers unaffected.
def commit_offer(tool_context: Any, commit: OrderCommit) -> str:
    """Call this when you are about to present the winning (best) offer —
    closing the offer-finding task, BEFORE your final text answer, not after
    it. Closing the offer is NOT a purchase: no payment to the store; it only
    records the best offer found. Buying is a later stage, not this agent's
    job. Call it exactly once, with values copied from your most recent tool
    results for this product/store (never from the example below). Example:
    commit={"store": "libre_store", "product_id": "fone-xyz",
    "coupon_code": "PRIMEIRA30"}. If your results confirm no applicable
    coupon, use coupon_code: null. Never include prices or shipping. Do not
    call it for price-only questions, greetings, clarification, or when you
    have no composed offer; after it returns, present the best offer
    declaratively in your final answer text and NEVER ask any confirmation
    question after closing.
    """
    if isinstance(commit, dict):
        commit = OrderCommit(**commit)
    state = tool_context.agent.state
    state.set("product_id", commit.product_id)
    state.set("locked_store", commit.store)
    state.set("coupon_code", commit.coupon_code)
    _clear_draft(state)
    return f"Best offer registered: {commit.product_id} from {commit.store}" + (
        f" with coupon {commit.coupon_code}" if commit.coupon_code else ""
    )


def clear_product_lock(tool_context: Any) -> str:
    """Clear the product lock so the user can compare other products."""
    state = tool_context.agent.state
    state.set("product_id", None)
    state.set("locked_store", None)
    state.set("coupon_code", None)
    _clear_draft(state)
    return "Product lock cleared."


def _invalid_optional_field(field: str, value: Any) -> dict[str, Any] | None:
    if value is not None and _is_invalid(value):
        return {"error": "validation_error", "field": field}
    return None


def _search_validation_error(
    name: Any, brand: Any, store: Any, category: Any = None
) -> dict[str, Any] | None:
    for field, value in (
        ("name", name),
        ("brand", brand),
        ("category", category),
        ("store", store),
    ):
        error = _invalid_optional_field(field, value)
        if error is not None:
            return error
    return None


def _stripped_name(result: Any) -> str | None:
    if not isinstance(result, dict):
        return None
    name = result.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    return None


def _should_lock_draft(result: Any, store: Any) -> bool:
    """Plan 77 §12.2 lock predicate: detail success only."""
    if not isinstance(result, dict):
        return False
    if "error" in result or "blocked" in result:
        return False
    prices = result.get("prices_by_store")
    if isinstance(prices, dict):
        return store is None or store in prices
    if store is not None:
        return False
    return _stripped_name(result) is not None


def _state_set(state: Any, key: str, value: Any) -> None:
    setter = getattr(state, "set", None)
    if callable(setter):
        setter(key, value)
    else:
        state[key] = value


def _maybe_lock_draft(
    tool_context: Any, result: Any, product_id: Any, store: Any
) -> None:
    """Best-effort draft lock: no agent/state -> skip silently."""
    if not _should_lock_draft(result, store):
        return
    agent = getattr(tool_context, "agent", None)
    if agent is None:
        return
    state = getattr(agent, "state", None)
    if state is None:
        return
    try:
        _state_set(state, "draft_product_id", product_id)
        _state_set(state, "draft_store", store)
        _state_set(state, "draft_product_name", _stripped_name(result))
    except Exception:  # noqa: BLE001  (best-effort lock; never raise)
        return


def _filter_prices_by_store(
    result: dict[str, Any], product_id: str, store: str
) -> dict[str, Any]:
    prices = result.get("prices_by_store")
    if not isinstance(prices, dict):
        return result
    if store not in prices:
        return {
            "error": "store_not_found",
            "product_id": product_id,
            "store": store,
            "available_stores": list(prices),
        }
    return {**result, "prices_by_store": {store: prices[store]}}


def _map_search_product(item: dict[str, Any]) -> dict[str, Any]:
    raw_stores = item.get("stores")
    stores = (
        [entry for entry in raw_stores if isinstance(entry, str)]
        if isinstance(raw_stores, list)
        else []
    )
    return {
        "product_id": item.get("product_id"),
        "name": item.get("name"),
        "brand": item.get("brand"),
        "category": item.get("category"),
        "stores": stores,
    }


def _map_search_result(result: Any) -> Any:
    if not isinstance(result, dict):
        return result
    products = result.get("products")
    if not isinstance(products, list):
        return result
    mapped = [_map_search_product(item) for item in products if isinstance(item, dict)]
    return {"products": mapped, "count": len(mapped)}


class PaidTools:
    """Paid tool entry points over an injected ``PaidCallExecutor``.

    Each method builds its ``TransportRequest`` from a typed input
    (Plan 05 C.4 shapes, see ``buyer_api.paid``) and delegates the whole
    reserve/402/sign/retry/settle flow to the executor. Returns the
    executor's structured result: the seller resource dict on success,
    or the exact ``blocked``/``price_mismatch``/``error`` dict.
    """

    def __init__(self, executor: PaidCallExecutor) -> None:
        self.executor = executor

    def aggregator_coupons(
        self, task_id: str, tool_use_id: str, inp: AggregatorCouponsInput
    ) -> dict[str, Any]:
        return self.executor.execute(
            "aggregator_coupons", task_id, tool_use_id, aggregator_request(inp)
        )

    def store_applicable_coupons(
        self, task_id: str, tool_use_id: str, inp: ApplicableCouponsInput
    ) -> dict[str, Any]:
        return self.executor.execute(
            "store_applicable_coupons",
            task_id,
            tool_use_id,
            applicable_request(inp),
        )

    def shipping_quotes(
        self, task_id: str, tool_use_id: str, inp: ShippingQuoteInput
    ) -> dict[str, Any]:
        return self.executor.execute(
            "shipping_quotes", task_id, tool_use_id, shipping_request(inp)
        )

    def catalog_product(self, product_id: str) -> dict[str, Any]:
        """Free per-store catalog read for presentation (internal read).

        Delegates to the executor's transport: ``GET /catalog/products/{id}``
        (positional like ``PaidCallExecutor._send``). Never reserves, signs,
        settles, or spends (no ``executor.execute``). On 200 returns the
        seller body (``product_id, name, brand, prices_by_store, weight_kg,
        category``). Honest structured failures; never raises and never
        fabricates a price.
        """
        transport = getattr(self.executor, "transport", None)
        if transport is None:
            return {"error": "catalog_unavailable", "product_id": product_id}
        try:
            response = transport.request(
                "GET", f"/catalog/products/{product_id}", None, None, None
            )
        except SellerTimeoutError:
            return {
                "blocked": "timeout",
                "tool": "product_catalog",
                "product_id": product_id,
            }
        if response.status_code != 200:
            return {
                "error": f"unexpected_status_{response.status_code}",
                "product_id": product_id,
                "status": response.status_code,
            }
        return response.json_body or {}

    def search_products(
        self,
        name: str | None = None,
        brand: str | None = None,
        category: str | None = None,
    ) -> dict[str, Any]:
        """Free fuzzy catalog search read for presentation (internal read).

        Delegates to the executor's transport: ``GET
        /catalog/products/search`` with provided-only query params in the
        third positional slot (``params``, mirroring
        ``PaidCallExecutor._send`` / ``aggregator_request``). Never reserves,
        signs, settles, or spends (no ``executor.execute``). On 200 returns
        the seller body. Honest structured failures; never raises.
        """
        params: dict[str, Any] = {}
        if name is not None:
            params["name"] = name
        if brand is not None:
            params["brand"] = brand
        if category is not None:
            params["category"] = category
        transport = getattr(self.executor, "transport", None)
        if transport is None:
            return {
                "error": "catalog_unavailable",
                "name": name,
                "brand": brand,
                "category": category,
            }
        try:
            response = transport.request(
                "GET", "/catalog/products/search", params, None, None
            )
        except SellerTimeoutError:
            return {
                "blocked": "timeout",
                "tool": "product_catalog",
                "name": name,
                "brand": brand,
                "category": category,
            }
        if response.status_code != 200:
            return {
                "error": f"unexpected_status_{response.status_code}",
                "name": name,
                "brand": brand,
                "category": category,
                "status": response.status_code,
            }
        return response.json_body or {}

    def _product_catalog_detail(
        self, product_id: str, store: str | None
    ) -> dict[str, Any]:
        if _is_invalid(product_id):
            return {"error": "validation_error", "field": "product_id"}
        store_error = _invalid_optional_field("store", store)
        if store_error is not None:
            return store_error
        result = self.catalog_product(product_id)
        if isinstance(result, dict) and result.get("status") == 404:
            return {
                "error": "not_found",
                "product_id": product_id,
                "status": 404,
            }
        if store is None or not isinstance(result, dict):
            return result
        return _filter_prices_by_store(result, product_id, store)

    def _product_catalog_search(
        self,
        name: str | None,
        brand: str | None,
        store: str | None,
        category: str | None = None,
    ) -> dict[str, Any]:
        validation_error = _search_validation_error(name, brand, store, category)
        if validation_error is not None:
            return validation_error
        return _map_search_result(
            self.search_products(name=name, brand=brand, category=category)
        )

    def model_tools(self) -> dict[str, Any]:
        """Return strands-decorated model-facing wrappers for the paid trio.

        Also exposes the free ``product_catalog`` wrapper (fourth key).
        ``strands`` is imported lazily here only (Plan 23 D7): importing
        this module never pulls the LLM framework. Each wrapper exposes
        only business parameters in its schema; ``task_id``/``tool_use_id``
        are sourced server-side from the tool context and the typed
        ``*Input`` dataclass is built here, then delegated to the plain
        internal method above.
        """
        from strands import tool  # lazy: LLM framework only in agent path

        paid = self

        @tool(context=True)
        def aggregator_coupons(
            tool_context: Any, product_id: str | None = None, limit: int = 20
        ) -> dict[str, Any]:
            """List coupons across stores, optionally filtered by product.

            Returns available coupons (code, store, discount) for the
            selected product, or all coupons when no product is given.
            Coupons are listed per store selling the selected product;
            each entry names its store.
            """
            return paid.aggregator_coupons(
                tool_context.invocation_state["task_id"],
                tool_context.tool_use["toolUseId"],
                AggregatorCouponsInput(product_id=product_id, limit=limit),
            )

        @tool(context=True)
        def store_applicable_coupons(
            tool_context: Any,
            store: str,
            cart: list[CartItem] | None = None,
            customer_profile: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            """Check which coupons apply to a cart at a specific store.

            Returns the best applicable coupon and the discounted subtotal
            for the given cart at the given store. The subtotal is computed
            from that store's own price for each cart item.
            """
            return paid.store_applicable_coupons(
                tool_context.invocation_state["task_id"],
                tool_context.tool_use["toolUseId"],
                ApplicableCouponsInput(
                    store=store,
                    cart=list(cart) if cart is not None else [],
                    customer_profile=customer_profile or {},
                ),
            )

        @tool(context=True)
        def shipping_quotes(
            tool_context: Any,
            store: str,
            postal_code: str,
            cart: list[CartItem] | None = None,
        ) -> dict[str, Any]:
            """Get shipping quotes for a cart delivered to a postal code.

            Returns available shipping options (method, cost, ETA) for the
            given store and destination postal code. The shipping cost is
            that store's quote for the cart.
            """
            invocation = getattr(tool_context, "invocation_state", None) or {}
            if isinstance(invocation, dict) and invocation.get("shipping_method") == "pickup":
                return {
                    "blocked": "pickup_selected",
                    "tool": "shipping_quotes",
                    "reason": "shipping_method_pickup",
                    "required": 0.0,
                    "remaining": None,
                    "remaining_usdc": None,
                    "price_usdc": 0.0,
                    "shipping_reserve_usdc": 0.0,
                    "guidance": "shipping_method is pickup: freight is R$ 0; do not call shipping_quotes; register the best offer with shipping 0.",
                }
            result = paid.shipping_quotes(
                tool_context.invocation_state["task_id"],
                tool_context.tool_use["toolUseId"],
                ShippingQuoteInput(
                    store=store,
                    postal_code=postal_code,
                    cart=list(cart) if cart is not None else [],
                ),
            )
            if isinstance(result, dict) and result.get("status") == 422:
                body = result.get("body") or {}
                detail = body.get("detail") if isinstance(body, dict) else None
                return {
                    **result,
                    "message": str(
                        detail
                        or "CEP inválido: informe 8 dígitos (ex.: 01310-000)"
                    ),
                }
            return result

        @tool(context=True)
        def product_catalog(tool_context: Any, product_id: str | None = None, name: str | None = None, brand: str | None = None, category: str | None = None, store: str | None = None) -> dict[str, Any]:
            """Call when the user asks product/price-detail questions or wants to find a
            product by name or brand.

            With product_id, returns free per-store catalog prices; pass store to get
            only that store's price. Without product_id, pass name and/or brand to
            search: returns a bounded match list (product_id, name, brand, stores),
            then call again with the matching product_id for prices. Triangulate
            in a single search call: pass category and brand together (for
            example category="phones" with brand="Samsung") to narrow by
            category plus brand. If the result
            reports not_found or an error, relay that honestly to the user and never
            invent prices.
            """
            if product_id is not None:
                result = paid._product_catalog_detail(product_id, store)
                _maybe_lock_draft(tool_context, result, product_id, store)
                return result
            if name is not None or brand is not None or category is not None:
                return paid._product_catalog_search(name, brand, store, category=category)
            return {"error": "validation_error", "field": "product_id"}

        return {
            "aggregator_coupons": aggregator_coupons,
            "store_applicable_coupons": store_applicable_coupons,
            "shipping_quotes": shipping_quotes,
            "product_catalog": product_catalog,
        }


def free_model_tools() -> list:
    """Return strands-decorated free trio (strands imported lazily here).

    The ``tool_context`` parameter is excluded from the model-facing
    schema by ``context=True``; the plain functions keep their direct
    call signatures for driver/tests.
    """
    from strands import tool  # lazy: LLM framework only in agent path

    return [
        tool(context=True)(get_checkout_context),
        tool(context=True)(commit_offer),
        tool(context=True)(clear_product_lock),
    ]
