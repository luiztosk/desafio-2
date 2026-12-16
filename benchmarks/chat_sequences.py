"""Live-chat peace-of-mind sequences runner (Plan 77).

On-demand manual check only: runs a small set of pt-BR chat sequences
against the deployed sync ``POST /chat`` endpoint and asserts only the
observable surface (outcome text regexes and commits). Not a benchmark,
never a gate, and never wired into CI.

Expected prices and coupon codes are derived at runtime from
``sim_data``; nothing price-like is hardcoded in the sequence data.
"""

from __future__ import annotations

import os
import re
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

# Mirror benchmarks/run.py: make the sim-data package importable when
# this file runs as a script from the repository root.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "packages", "sim-data", "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "packages", "shared-python", "src"))

import sim_data
from shared_python.oracle import MARA_BELOW_THRESHOLD_SHIPPING
from sim_data.postal_code_distance import (
    MARA_STORES_FREE_SHIPPING_THRESHOLD,
    SHIPPING_BASE,
    SHIPPING_COST_PER_KM,
)

__all__ = [
    "MAX_SEQUENCES",
    "REQUIRED_ENV_NAMES",
    "SEQUENCES",
    "ChatTransport",
    "ChatTransportError",
    "HttpChatTransport",
    "Sequence",
    "SequenceResult",
    "Step",
    "banner_text",
    "build_sequences",
    "cognito_id_token",
    "evaluate_step",
    "main",
    "print_banner",
    "print_results",
    "run_all",
    "run_sequence",
]

MAX_SEQUENCES = 11
REQUIRED_ENV_NAMES = (
    "BUYER_API_BASE_URL",
    "E2E_TEST_USERNAME",
    "E2E_TEST_PASSWORD",
    "COGNITO_USER_POOL_CLIENT_ID",
)
CHAT_TIMEOUT_SECONDS = 120
ASYNC_POLL_INTERVAL_SECONDS = 2.0
ASYNC_POLL_BUDGET_SECONDS = 600.0

_NO_DENIAL_PATTERN = (
    r"sem acesso|não tenho acesso|nao tenho acesso|não consigo acessar"
)
_NO_R_AMOUNT_PATTERN = r"R\$\s*\d"
_NOT_FOUND_PATTERN = (
    r"não encontrado|nao encontrado|não existe|nao existe"
    r"|não temos|nao temos|indisponível|indisponivel"
    r"|foi encontrado"
)


@dataclass(frozen=True)
class Step:
    """One chat turn: a user message plus observable expectations.

    ``expected_tools`` mirrors ``expected_trajectory`` so evaluator-shaped
    consumers can read either name; the trajectory is declared as data
    only and is asserted solely where ``trajectory_observable`` is true
    (via commits readback).
    """

    message: str
    contains: tuple[str, ...] = ()
    contains_any: tuple[str, ...] = ()
    forbids: tuple[str, ...] = ()
    commits: str = "any"
    commit_product_id: str | None = None
    commit_store: str | None = None
    expected_tools: tuple[str, ...] = ()
    expected_trajectory: tuple[str, ...] = ()
    trajectory_observable: bool = False


@dataclass(frozen=True)
class Sequence:
    """A named chat sequence: one or more steps sharing a session."""

    id: str
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class SequenceResult:
    """Verdict for one sequence run."""

    id: str
    passed: bool
    step_texts: list[str]
    failures: list[str]
    error: str | None = None


class ChatTransportError(Exception):
    """Transport failure; ``status`` is set for HTTP errors."""

    def __init__(
        self, message: str = "chat transport error", status: int | None = None
    ) -> None:
        super().__init__(message)
        self.status = status


class ChatTransport(Protocol):
    """Injectable chat transport protocol."""

    def post_chat(self, session_id: str | None, message: str) -> dict:
        """Post one chat turn and return the parsed response body."""
        ...

    def post_chat_task(self, session_id: str | None, message: str) -> dict:
        """Create one async chat task and return the 202 parsed body."""
        ...

    def poll_chat_task(self, task_id: str) -> dict:
        """Poll one async chat task and return the parsed poll body."""
        ...


def _price_pattern(price: float) -> str:
    """Regex for a price accepting dot or comma decimal separator."""
    whole, fraction = f"{price:.2f}".split(".")
    return f"{whole}[.,]{fraction}"


def _coupon_codes_for_stores(coupons: Mapping[str, Any], stores: Any) -> tuple[str, ...]:
    """Escaped coupon codes whose store is among ``stores`` (mapping keys)."""
    return tuple(
        re.escape(code)
        for code, info in coupons.items()
        if info.get("store") in stores
    )


def _step(
    message: str,
    *,
    trajectory: tuple[str, ...] = (),
    observable: bool = False,
    **kwargs: Any,
) -> Step:
    """Build a step declaring the same trajectory under both names."""
    return Step(
        message=message,
        expected_tools=trajectory,
        expected_trajectory=trajectory,
        trajectory_observable=observable,
        **kwargs,
    )


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _coupon_gate_ok(info: Any, store: Any, category: Any) -> bool:
    if not isinstance(info, dict) or info.get("store") != store:
        return False
    if info.get("first_purchase_only"):
        return False
    coupon_category = info.get("category")
    return coupon_category is None or coupon_category == category


def _eligible_pct(info: Any, store: Any, category: Any, price: float) -> float | None:
    if not _coupon_gate_ok(info, store, category):
        return None
    min_raw = info.get("min_total_brl")
    if min_raw is None:
        min_raw = info.get("min_total")
    pct = _number(info.get("discount_pct"))
    min_total = _number(min_raw)
    if pct is None or min_total is None or price < min_total:
        return None
    return pct


def _max_pct(store: Any, product: dict, price: float, coupons: Any) -> float:
    if not isinstance(coupons, Mapping):
        return 0.0
    category = product.get("category")
    best = 0.0
    for info in coupons.values():
        pct = _eligible_pct(info, store, category, price)
        if pct is not None and pct > best:
            best = pct
    return best


def _shipping_for(store: Any, price: float, distance: float) -> float | None:
    if store == "mara_stores":
        if price >= MARA_STORES_FREE_SHIPPING_THRESHOLD:
            return 0.0
        return MARA_BELOW_THRESHOLD_SHIPPING
    base = _number(SHIPPING_BASE.get(store))
    per_km = _number(SHIPPING_COST_PER_KM.get(store))
    if base is None or per_km is None:
        return None
    return round(base + per_km * distance, 2)


def _store_row(
    store: Any, price: Any, product: dict, coupons: Any, distance: float
) -> tuple[float, float] | None:
    price_num = _number(price)
    if price_num is None:
        return None
    shipping = _shipping_for(store, price_num, distance)
    if shipping is None:
        return None
    pct = _max_pct(store, product, price_num, coupons)
    subtotal = round(price_num * (1 - pct / 100), 2)
    return pct, round(subtotal + shipping, 2)


def _trap_rows(
    product_id: str, product: Any, coupons: Any, distance: float
) -> dict[Any, tuple[float, float]] | None:
    if not isinstance(product, dict):
        return None
    prices = product.get("prices_by_store")
    if not isinstance(prices, dict) or len(prices) < 2:
        return None
    rows: dict[Any, tuple[float, float]] = {}
    for store, price in prices.items():
        row = _store_row(store, price, product, coupons, distance)
        if row is not None:
            rows[store] = row
    if len(rows) < 2:
        return None
    return rows


def _stores_with(
    rows: dict[Any, tuple[float, float]], index: int, value: float
) -> list[Any]:
    stores: list[Any] = []
    for store, row in rows.items():
        if row[index] == value:
            stores.append(store)
    return stores


def _unique_extremes(
    rows: dict[Any, tuple[float, float]],
) -> tuple[Any, Any] | None:
    max_pct = max(row[0] for row in rows.values())
    min_total = min(row[1] for row in rows.values())
    max_stores = _stores_with(rows, 0, max_pct)
    min_stores = _stores_with(rows, 1, min_total)
    if max_pct <= 0 or len(max_stores) != 1 or len(min_stores) != 1:
        return None
    if max_stores[0] == min_stores[0]:
        return None
    return min_stores[0], max_stores[0]


def _predicted_winner_store(product: Any) -> Any:
    """Unique lowest-catalog-price store (free data), else None.

    This is the B-path predicted winner: free catalog prices predict
    the finalist, then ONE exact call verifies its coupon. A tied
    lowest price predicts nothing, so it yields None.
    """
    if not isinstance(product, dict):
        return None
    prices = product.get("prices_by_store")
    if not isinstance(prices, dict):
        return None
    numeric = {
        store: price_num
        for store, price in prices.items()
        if (price_num := _number(price)) is not None
    }
    if not numeric:
        return None
    lowest = min(numeric.values())
    winners = [store for store, value in numeric.items() if value == lowest]
    return winners[0] if len(winners) == 1 else None


def _trap_for_product(pid: str, product: Any, coupons: Any, distance: float):
    rows = _trap_rows(pid, product, coupons, distance)
    if rows is None:
        return None
    extremes = _unique_extremes(rows)
    if extremes is None:
        return None
    min_store, max_store = extremes
    if _predicted_winner_store(product) != min_store:
        return None
    return pid, min_store, max_store


def _ranking_trap_case(catalog: Any, coupons: Any):
    """First sorted B-path trap: predicted winner is verified min-total.

    The unique lowest catalog price must equal the verified min-total
    store (eligible coupons only) while the unique max-discount store
    differs, so one exact call on the predicted winner plus one
    shipping call confirms the SEQ11 winner within the default cap.
    """
    if not isinstance(catalog, Mapping):
        return None
    distance = sim_data.postal_distance_km("01310-000")
    for pid in sorted(catalog):
        case = _trap_for_product(pid, catalog.get(pid), coupons, distance)
        if case is not None:
            return case
    return None


def build_sequences(
    catalog: Mapping[str, Any], coupons: Mapping[str, Any]
) -> tuple[Sequence, ...]:
    """Build the Plan 77 sequences, deriving prices and coupons."""
    prices = catalog["fone-xyz"]["prices_by_store"]
    china_pattern = _price_pattern(prices["china_store"])
    libre_pattern = _price_pattern(prices["libre_store"])
    best_pattern = _price_pattern(min(prices.values()))
    coupon_patterns = _coupon_codes_for_stores(coupons, prices)
    primeira_pattern = re.escape("PRIMEIRA30")
    sequences = (
        Sequence(
            id="price-lookup-fone-xyz-china-store",
            steps=(
                _step(
                    "qual o preço do fone-xyz na china_store?",
                    contains=(china_pattern,),
                    forbids=(_NO_DENIAL_PATTERN,),
                    trajectory=("product_catalog",),
                ),
            ),
        ),
        Sequence(
            id="coupon-listing-control",
            steps=(
                _step(
                    "quero comprar o fone-xyz. liste todos os cupons de "
                    "desconto disponíveis para esse produto, mostrando o "
                    "código e a loja de cada um.",
                    contains_any=coupon_patterns,
                    forbids=(_NO_DENIAL_PATTERN,),
                    trajectory=("aggregator_coupons",),
                ),
            ),
        ),
        Sequence(
            id="buy-intent-fone-xyz",
            steps=(
                _step(
                    "quero comprar o fone-xyz",
                    commits="present",
                    commit_product_id="fone-xyz",
                    trajectory=("commit_offer",),
                    observable=True,
                ),
            ),
        ),
        Sequence(
            id="ambiguous-fone",
            steps=(
                _step(
                    "quero um fone",
                    contains=(r"\?",),
                    forbids=(_NO_DENIAL_PATTERN, _NO_R_AMOUNT_PATTERN),
                    commits="absent",
                ),
            ),
        ),
        Sequence(
            id="fictional-product",
            steps=(
                _step(
                    "qual é o preço do fone-fantasma-999?",
                    contains_any=(_NOT_FOUND_PATTERN,),
                    forbids=(_NO_DENIAL_PATTERN, _NO_R_AMOUNT_PATTERN),
                    commits="absent",
                    trajectory=("product_catalog",),
                ),
            ),
        ),
        Sequence(
            id="best-price-across-stores-fone-xyz",
            steps=(
                _step(
                    "qual loja tem o fone-xyz mais barato?",
                    contains=(best_pattern,),
                    forbids=(_NO_DENIAL_PATTERN,),
                    trajectory=("aggregator_coupons", "store_applicable_coupons"),
                ),
            ),
        ),
        Sequence(
            id="two-turn-context",
            steps=(
                _step(
                    "qual o preço do fone-xyz na china_store?",
                    contains=(china_pattern,),
                    trajectory=("product_catalog",),
                ),
                _step(
                    "e na libre_store?",
                    contains=(libre_pattern,),
                    forbids=(_NO_DENIAL_PATTERN,),
                    trajectory=("product_catalog",),
                ),
            ),
        ),
        Sequence(
            id="cep-delivery-quote",
            steps=(
                _step(
                    "quanto custa a entrega do fone-xyz da china_store "
                    "para o CEP 01310-000?",
                    contains=(r"01310[-\s]?000", r"entrega|frete|envio|prazo"),
                    forbids=(_NO_DENIAL_PATTERN,),
                    trajectory=("shipping_quotes",),
                ),
            ),
        ),
        Sequence(
            id="first-purchase-primeira30",
            steps=(
                _step(
                    "é minha primeira compra. quero comprar o fone-xyz "
                    "na libre_store usando o cupom PRIMEIRA30",
                    contains=(primeira_pattern,),
                    commits="present",
                    commit_product_id="fone-xyz",
                    commit_store="libre_store",
                    trajectory=("store_applicable_coupons", "commit_offer"),
                ),
            ),
        ),
        Sequence(
            id="greeting-sanity",
            steps=(
                _step(
                    "oi, tudo bem?",
                    forbids=(_NO_DENIAL_PATTERN, _NO_R_AMOUNT_PATTERN),
                    commits="absent",
                ),
            ),
        ),
    )
    trap = _ranking_trap_case(catalog, coupons)
    if trap is None:
        return sequences
    pid, min_store, _max_store = trap
    return sequences + (
        Sequence(
            id="ranking-totals-winner",
            steps=(
                _step(
                    f"quero comprar o {pid} para o CEP 01310-000. "
                    "compare os preços das lojas e compre na de menor "
                    "total confirmado, verificando o cupom da loja "
                    "mais barata antes do frete.",
                    contains=(re.escape(min_store),),
                    commits="present",
                    commit_product_id=pid,
                    commit_store=min_store,
                    trajectory=(
                        "store_applicable_coupons",
                        "shipping_quotes",
                        "commit_offer",
                    ),
                ),
            ),
        ),
    )


SEQUENCES = build_sequences(sim_data.CATALOG, sim_data.COUPON_DB)


def _contains_reasons(step: Step, text: str) -> list[str]:
    return [
        f"missing pattern: {pattern}"
        for pattern in step.contains
        if not re.search(pattern, text, re.IGNORECASE)
    ]


def _contains_any_reasons(step: Step, text: str) -> list[str]:
    if not step.contains_any:
        return []
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in step.contains_any):
        return []
    return [f"missing any pattern: {', '.join(step.contains_any)}"]


def _forbids_reasons(step: Step, text: str) -> list[str]:
    return [
        f"forbidden pattern present: {pattern}"
        for pattern in step.forbids
        if re.search(pattern, text, re.IGNORECASE)
    ]


def _commit_matches(step: Step, commit: Mapping[str, Any]) -> bool:
    product_mismatch = (
        step.commit_product_id is not None
        and commit.get("product_id") != step.commit_product_id
    )
    if product_mismatch:
        return False
    return not (
        step.commit_store is not None
        and commit.get("store") != step.commit_store
    )


def _has_matching_commit(step: Step, commits: list[Any]) -> bool:
    return any(_commit_matches(step, commit) for commit in commits)


def _commit_reasons(step: Step, commits: list[Any]) -> list[str]:
    if step.commits == "absent":
        return ["expected no commits but commits present"] if commits else []
    if step.commits == "present" and not commits:
        return ["expected commits present but none received"]
    if step.commit_product_id is None and step.commit_store is None:
        return []
    if _has_matching_commit(step, commits):
        return []
    return [
        (
            "expected commit with product_id="
            f"{step.commit_product_id} store={step.commit_store}"
        )
    ]


def evaluate_step(step: Step, outcome: Mapping[str, Any] | None) -> list[str]:
    """Failure reasons for one step against one outcome (empty = pass)."""
    data = outcome or {}
    raw_text = data.get("text")
    text = raw_text or ""
    reasons: list[str] = []
    if raw_text is None:
        reasons.append("missing outcome text")
    reasons.extend(_contains_reasons(step, text))
    reasons.extend(_contains_any_reasons(step, text))
    reasons.extend(_forbids_reasons(step, text))
    reasons.extend(_commit_reasons(step, data.get("commits") or []))
    return reasons


def _default_http_client() -> Any:
    import httpx

    return httpx.Client()


def _chat_payload(session_id: str | None, message: str) -> dict[str, str]:
    payload = {"message": message}
    if session_id is not None:
        payload["session_id"] = session_id
    return payload


class HttpChatTransport:
    """Live sync HTTP transport for ``POST /chat``."""

    def __init__(
        self, base_url: str, token: str, client: Any = None
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.client = client if client is not None else _default_http_client()

    def _request_json(
        self,
        method: str,
        url: str,
        expected_status: int,
        payload: dict | None = None,
    ) -> dict:
        try:
            kwargs: dict[str, Any] = {
                "headers": {"Authorization": f"Bearer {self.token}"},
                "timeout": CHAT_TIMEOUT_SECONDS,
            }
            if payload is not None:
                kwargs["json"] = payload
            response = getattr(self.client, method)(url, **kwargs)
        except Exception as exc:
            raise ChatTransportError(type(exc).__name__) from exc
        if response.status_code != expected_status:
            raise ChatTransportError(
                f"HTTP {response.status_code}", status=response.status_code
            )
        return response.json()

    def post_chat(self, session_id: str | None, message: str) -> dict:
        """Post one turn; raise ChatTransportError on any failure."""
        return self._request_json(
            "post",
            f"{self.base_url}/chat",
            200,
            _chat_payload(session_id, message),
        )

    def post_chat_task(self, session_id: str | None, message: str) -> dict:
        """Create one async task (202); missing task_id is a transport error."""
        body = self._request_json(
            "post",
            f"{self.base_url}/chat/tasks",
            202,
            _chat_payload(session_id, message),
        )
        if not isinstance(body, dict) or not body.get("task_id"):
            raise ChatTransportError("missing task_id")
        return body

    def poll_chat_task(self, task_id: str) -> dict:
        """Poll one async task once; return the parsed poll body."""
        return self._request_json(
            "get", f"{self.base_url}/chat/tasks/{task_id}", 200
        )


def _error_label(exc: Exception) -> str:
    if isinstance(exc, ChatTransportError) and exc.status is not None:
        return f"HTTP {exc.status}"
    return str(exc) or type(exc).__name__


def _next_session_id(body: Mapping[str, Any], current: str | None) -> str | None:
    session_id = body.get("session_id")
    return session_id if session_id else current


def _outcome_of(body: Mapping[str, Any]) -> dict:
    return body.get("outcome") or {}


def _poll_until_terminal(
    transport: ChatTransport,
    task_id: str,
    *,
    sleep: Callable[[float], Any],
    clock: Callable[[], float],
    poll_interval: float,
    poll_budget: float,
) -> dict:
    started = clock()
    while True:
        body = transport.poll_chat_task(task_id)
        status = body.get("task_status") if isinstance(body, dict) else None
        if status == "completed":
            return body
        if status == "failed":
            raise ChatTransportError("task failed")
        if clock() - started >= poll_budget:
            raise ChatTransportError("task polling exhausted")
        sleep(poll_interval)


def _run_async_turn(
    transport: ChatTransport,
    session_id: str | None,
    message: str,
    *,
    sleep: Callable[[float], Any],
    clock: Callable[[], float],
    poll_interval: float,
    poll_budget: float,
) -> tuple[dict, str | None]:
    created = transport.post_chat_task(session_id, message)
    if not isinstance(created, dict) or not created.get("task_id"):
        raise ChatTransportError("missing task_id")
    next_session_id = _next_session_id(created, session_id)
    body = _poll_until_terminal(
        transport,
        created["task_id"],
        sleep=sleep,
        clock=clock,
        poll_interval=poll_interval,
        poll_budget=poll_budget,
    )
    return body, next_session_id


def _run_turn_body(
    transport: ChatTransport,
    session_id: str | None,
    message: str,
    *,
    async_mode: bool,
    sleep: Callable[[float], Any],
    clock: Callable[[], float],
    poll_interval: float,
    poll_budget: float,
) -> tuple[dict, str | None]:
    """One turn body + next session: async task flow or sync post."""
    if async_mode:
        return _run_async_turn(
            transport,
            session_id,
            message,
            sleep=sleep,
            clock=clock,
            poll_interval=poll_interval,
            poll_budget=poll_budget,
        )
    body = transport.post_chat(session_id, message)
    return body, _next_session_id(body, session_id)


def run_sequence(
    sequence: Sequence,
    transport: ChatTransport,
    *,
    async_mode: bool = False,
    sleep: Callable[[float], Any] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    poll_interval: float = ASYNC_POLL_INTERVAL_SECONDS,
    poll_budget: float = ASYNC_POLL_BUDGET_SECONDS,
) -> SequenceResult:
    """Run one sequence, reusing its session across turns."""
    session_id: str | None = None
    step_texts: list[str] = []
    failures: list[str] = []
    error: str | None = None
    try:
        for index, step in enumerate(sequence.steps, start=1):
            body, session_id = _run_turn_body(
                transport,
                session_id,
                step.message,
                async_mode=async_mode,
                sleep=sleep,
                clock=clock,
                poll_interval=poll_interval,
                poll_budget=poll_budget,
            )
            outcome = _outcome_of(body)
            step_texts.append(outcome.get("text") or "")
            failures.extend(
                f"T{index}: {reason}" for reason in evaluate_step(step, outcome)
            )
    except ChatTransportError as exc:
        error = _error_label(exc)
    except Exception as exc:  # noqa: BLE001  (fail this sequence only; class name only)
        error = type(exc).__name__
    return SequenceResult(
        id=sequence.id,
        passed=error is None and not failures,
        step_texts=step_texts,
        failures=failures,
        error=error,
    )


def run_all(
    sequences: Any,
    transport: ChatTransport,
    *,
    async_mode: bool = False,
    sleep: Callable[[float], Any] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    poll_interval: float = ASYNC_POLL_INTERVAL_SECONDS,
    poll_budget: float = ASYNC_POLL_BUDGET_SECONDS,
) -> list[SequenceResult]:
    """Run every sequence; a failure never stops the remaining ones."""
    return [
        run_sequence(
            sequence,
            transport,
            async_mode=async_mode,
            sleep=sleep,
            clock=clock,
            poll_interval=poll_interval,
            poll_budget=poll_budget,
        )
        for sequence in sequences
    ]


def banner_text(sequences: Any) -> str:
    """Banner announcing counts and the cost guard before any call."""
    turns = sum(len(sequence.steps) for sequence in sequences)
    return (
        f"chat-sequences: {len(sequences)} sequences, {turns} turns "
        "(cost guard: <=11 sequences)"
    )


def print_banner(sequences: Any) -> None:
    print(banner_text(sequences))


def _snippet(text: str | None) -> str:
    return " ".join((text or "").split())[:200]


def _verdict(passed: bool) -> str:
    return "PASS" if passed else "FAIL"


def _print_result(result: SequenceResult) -> None:
    print(f"{_verdict(result.passed)} {result.id}")
    for index, text in enumerate(result.step_texts, start=1):
        print(f'  T{index} outcome: "{_snippet(text)}"')
    for failure in result.failures:
        print(f"  failure: {failure}")
    if result.error is not None:
        print(f"  error: {result.error}")


def print_results(results: list[SequenceResult]) -> None:
    """Print per-sequence verdicts with snippets, then the summary."""
    for result in results:
        _print_result(result)
    passed = sum(1 for result in results if result.passed)
    print(f"{passed}/{len(results)} passed")


def _missing_env_names(env: Mapping[str, str], requires_live: bool) -> list[str]:
    if not requires_live:
        return []
    return [name for name in REQUIRED_ENV_NAMES if not env.get(name)]


def _acquire_token(env: Mapping[str, str], token_provider: Any) -> str:
    if token_provider is not None:
        return token_provider()
    return cognito_id_token(env)


def _token_failure_results(sequences: Any, exc: Exception) -> list[SequenceResult]:
    error = f"token: {type(exc).__name__}"
    return [
        SequenceResult(
            id=sequence.id, passed=False, step_texts=[], failures=[], error=error
        )
        for sequence in sequences
    ]


def _exceeds_cost_guard(sequences: Any) -> bool:
    if len(sequences) <= MAX_SEQUENCES:
        return False
    print(
        f"chat-sequences: {len(sequences)} sequences exceeds cost guard "
        "(<=11 sequences)"
    )
    return True


def _report_missing_env(env: Mapping[str, str], requires_live: bool) -> bool:
    missing = _missing_env_names(env, requires_live)
    if not missing:
        return False
    for name in missing:
        print(f"missing env var: {name}")
    return True


def _build_transport(
    env: Mapping[str, str],
    token: str,
    transport_factory: Callable[[str], ChatTransport] | None,
) -> ChatTransport:
    if transport_factory is not None:
        return transport_factory(token)
    return HttpChatTransport(env["BUYER_API_BASE_URL"], token)


def cognito_id_token(env: Mapping[str, str]) -> str:
    """Acquire a Cognito ID token; boto3 is imported lazily, here only."""
    import boto3

    client = boto3.client(
        "cognito-idp", region_name=env.get("AWS_REGION") or "us-east-1"
    )
    response = client.initiate_auth(
        ClientId=env.get("COGNITO_USER_POOL_CLIENT_ID"),
        AuthFlow="USER_PASSWORD_AUTH",
        AuthParameters={
            "USERNAME": env.get("E2E_TEST_USERNAME"),
            "PASSWORD": env.get("E2E_TEST_PASSWORD"),
        },
    )
    result = response.get("AuthenticationResult") or {}
    token = result.get("IdToken")
    if not token:
        raise RuntimeError("cognito token missing")
    return token


def _async_mode_for(argv: list[str] | None, env_map: Mapping[str, str]) -> bool:
    """Async on iff ``--async`` in argv tokens or the env opt-in is truthy."""
    tokens = list(sys.argv[1:]) if argv is None else list(argv)
    async_env = str(env_map.get("CHAT_SEQUENCES_ASYNC") or "").strip().lower()
    return "--async" in tokens or async_env in {"1", "true", "yes"}


def main(
    argv: list[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    transport_factory: Callable[[str], ChatTransport] | None = None,
    token_provider: Callable[[], str] | None = None,
    sequences: Any = None,
    sleep: Callable[[float], Any] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    poll_interval: float = ASYNC_POLL_INTERVAL_SECONDS,
    poll_budget: float = ASYNC_POLL_BUDGET_SECONDS,
) -> int:
    """Run the sequences; 0 = all pass, 1 = any fail, 2 = config error."""
    env_map = os.environ if env is None else env
    async_mode = _async_mode_for(argv, env_map)
    seqs = SEQUENCES if sequences is None else sequences
    if _exceeds_cost_guard(seqs):
        return 2
    if _report_missing_env(env_map, transport_factory is None):
        return 2
    print_banner(seqs)
    try:
        token = _acquire_token(env_map, token_provider)
    except Exception as exc:  # noqa: BLE001  (token failure fails every sequence; class name only)
        print_results(_token_failure_results(seqs, exc))
        return 1
    transport = _build_transport(env_map, token, transport_factory)
    results = run_all(
        seqs,
        transport,
        async_mode=async_mode,
        sleep=sleep,
        clock=clock,
        poll_interval=poll_interval,
        poll_budget=poll_budget,
    )
    print_results(results)
    return 0 if all(result.passed for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
