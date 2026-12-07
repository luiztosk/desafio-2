# Deterministic final-price evaluation (`commit_order` tool + checkout oracle)

This document describes how we score the agent's **final order price** with no LLM judge, using:

1. a `commit_order` tool that the agent calls to commit its order decision (`store`, `product_id`, `coupon_code` — **no prices, no shipping**);
2. a checkout oracle `compute_final_price(commit, invocation_state)` that computes the real final price from the commit + invocation state;
3. a custom deterministic `FinalPriceEvaluator` that compares the oracle's observed price against the expected price;
4. a programmatic benchmark runner that runs the same cases across different **tool profiles** and compares average final price and spend.

The goal is to keep the evaluation cheap, reproducible, and context-light for **Haiku 4.5**.

---

## Canonical spec (fonte da verdade)

A especificação executável do benchmark vive em `packages/shared-python/src/shared_python/` e `benchmarks/`:
- `schemas.py` — `OrderCommit`, `InvocationState`, `CaseMetadata`, `RunResult`
- `oracle.py` — `compute_final_price` (checkout oracle, single source of price truth)
- `prompts.py` — `SYSTEM_PROMPT`
- `profiles.py` — `PROFILES` (5 tool profiles)
- `cases.py` — `CASES` (7 casos mapeados aos perfis de loja do plano 01), `EXPECTED_COMMITS`
- `benchmarks/run.py` — `run_case` unificado e runner (`main`)

Este plano é o registro de decisão; o código acima é a especificação executável. Em caso de conflito, o código vence.

---

## 1. The `commit_order` tool (replaces `show_result`)

**`show_result` está aposentado.** O agente não reporta preços nem frete. O commit artifact é `commit_order`, que carrega apenas decisões de agente:

```python
from pydantic import BaseModel, Field
from strands import tool


class OrderCommit(BaseModel):
    store: str = Field(description="Store name, exactly as in the catalog")
    product_id: str = Field(description="Product SKU from the catalog")
    coupon_code: str | None = Field(
        default=None,
        description="Coupon code confirmed to apply to this cart, or null",
    )


@tool
def commit_order(commit: OrderCommit) -> str:
    """Commit the final purchase decision.

    Call this tool LAST, after you have decided which store and product to
    recommend. Include store, product_id, and coupon_code (or null). Never
    include shipping or prices — the checkout oracle computes them.
    Do not call it more than once.
    """
    return f"Committed: {commit.product_id} from {commit.store}{' with coupon ' + commit.coupon_code if commit.coupon_code else ''}"
```

**Por que sem preços:** o checkout oracle (`compute_final_price`) é a única fonte de verdade de preço. O agente comete decisões; o sistema calcula o preço. Isso impede o agente de "mentir" o preço para vencer a avaliação.

**Prompt discipline for Haiku 4.5:** one short system-prompt line (single-sourced in `packages/shared-python/src/shared_python/prompts.py`):

> After choosing the best offer, call `commit_order` with the store, product_id, and coupon_code (or null). Never include shipping or prices.

---

## 2. The deterministic evaluator

`FinalPriceEvaluator` lê a última chamada `commit_order` da trajetória, aplica o checkout oracle (`compute_final_price(commit, invocation_state)`) ao commit observado e compara com o preço esperado (também via oracle sobre o commit esperado + mesma `invocation_state`). Tolerância de 1 centavo.

**Oracle/test-orator link:** `FinalPriceEvaluator` é a instância operacional do conceito de test-oracle de `docs/references/oraculos-teste.md`: o oracle é `compute_final_price(commit, invocation_state)`, e o avaliador compara os valores observados e esperados produzidos por aquele oracle.

---

## 3. Wiring it into Strands Evals

### Case definitions

Cada carrinho é um `Case`. O `input` é a ordem em linguagem natural; `expected_output` é o `OrderCommit` esperado como dict. `metadata` segue `CaseMetadata` (chaves fechadas, validadoras).

Casos são definidos em `packages/shared-python/src/shared_python/cases.py` (7 casos, mapeados aos perfis `china_tienda_mara`, `tienda_libre`, `lojas_mara` do plano 01). Casos genéricos "Loja A/B" são mantidos apenas como smoke test, não como casos de benchmark.

### Task function (unificada)

A função `run_case` é única e definida em `benchmarks/run.py`. Ela:

1. Constrói `InvocationState` a partir de `case.metadata` (inclui `task_id`, `user_cep`, `shipping_method`, `customer_profile`, `usage_limits`).
2. Seta o cap no ledger via `ledger.set_cap(task_id, task_cap_usdc)`.
3. Constrói o `Agent` com `hooks=[BudgetGuard(ledger)]` e `tools=[get_checkout_context, commit_order, *PROFILES[profile]]`.
4. Executa o agente com `invocation_state=inv.model_dump()`.
5. Extrai a trajetória, coleta commits (`commit_order`), chamadas bloqueadas e gasta (`cap - remaining`).
6. Retorna `RunResult` com `output`, `trajectory`, `invocation_state`, `agent_state`, `commits`, `spend_usdc`, `blocked_calls`.

```python
def run_case(case: Case, profile: str, ledger: Ledger) -> RunResult:
    ...
```

As versões anteriores de `run_case` nos planos 02 e 04 estão supersedidas.

---

## 4. Comparing tool profiles programmatically

O ponto do benchmark: **mesmos casos, diferentes conjuntos de ferramentas, compara preço final médio e gasto**. Os perfis são definidos em `packages/shared-python/src/shared_python/profiles.py`:

```python
PROFILES = {
    "public_only": [],
    "plus_aggregator": [agregador_cupons],
    "plus_applicable": [loja_cupons_aplicaveis],
    "plus_shipping": [entregas_cotacoes],
    "all": [agregador_cupons, loja_cupons_aplicaveis, entregas_cotacoes],
}
```

O runner executa um `Experiment` por perfil e agrega `avg_final_price` (preço do agente, via oracle), `pass_rate`, `total_spend_usdc` (do ledger, não da trajetória), `blocked_call_count`, e `avg_expected_price` (ótimo, para diff/regret).

**Important detail:** `spend_usdc` é autoritativo porque vem do ledger (ajustado pelo hook `BudgetGuard`), não da trajetória. O `avg_final_price` agora é o preço do pedido comprometido pelo agente, não o ground truth. O delta entre `avg_final_price` e `avg_expected_price` é o "regret" que as ferramentas pagas deveriam reduzir.

### CLI alternative

`strands-evals run` suporta modo experiment-file; a API Python é preferível porque precisamos trocar conjuntos de ferramentas por perfil.

---

## 5. What the benchmark tells us

Para cada perfil reportamos:
- **avg_final_price** (preço do pedido do agente, KPI do desafio);
- **avg_expected_price** (ótimo, para diff);
- **pass_rate** no `FinalPriceComparor`;
- **total_spend_usdc** (do ledger);
- **blocked_call_count** (cenário "Teto insuficiente").

Comparações interessantes:
- `public_only` vs `all`: informação paga muda o preço escolhido?
- `plus_shipping` vs `all`: o frete é o dado que vira a decisão, ou é o cupom?
- pass rate alto e spend zero: "Dados gratuitos suficientes" (agente responde corretamente só com dados grátis).

Como o avaliador é determinístico, os mesmos casos e perfis sempre produzem a mesma tabela.

---

## 6. Context-efficiency notes for Haiku 4.5

- O schema do `commit_order` tem três campos curtos; é a única adição ao contexto.
- A trajetória passada ao avaliador é a lista extraída de chamadas de ferramenta, não o histórico completo de mensagens.
- Nenhum juiz LLM é invocado; não há credenciais de Bedrock Judge.
- Se o agente esquece de chamar `commit_order`, adiciona uma linha ao system prompt; o avaliador falha esses casos explicitamente.

---

## 7. References

(Same Strands documentation links as before, retained for the evaluator contract and trajectory extraction.)
