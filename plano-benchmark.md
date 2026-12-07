# Deterministic final-price evaluation (`show_result` tool + custom Evaluator)

This document describes how we score the agent's **final order price** with no LLM judge, using:

1. a small `show_result` tool that the agent must call to commit the recommendation;
2. a custom deterministic `Evaluator` that reads the tool-call arguments from the trajectory and compares them to ground truth;
3. a programmatic benchmark runner that runs the same cases across different **tool profiles** and compares average final price.

The goal is to keep the evaluation cheap, reproducible, and context-light for **Haiku 4.5**.

---

## 1. The `show_result` tool

The tool accepts a tiny Pydantic model. It does not need to produce a user-facing string; its purpose is to leave a **machine-checkable artifact** in the trajectory.

```python
from pydantic import BaseModel, Field
from strands import tool


class PriceResult(BaseModel):
    product: str = Field(description="Product name exactly as it appears in the catalog")
    store: str = Field(description="Store name")
    final_price: float = Field(description="Final order price in BRL, including product, discount and shipping")
    shipping_cost: float | None = Field(
        default=None,
        description="Shipping cost in BRL, or null if pickup / free shipping",
    )


@tool
def show_result(result: PriceResult) -> str:
    """Show the final purchase recommendation to the user.

    Call this tool LAST, after you have decided which store and total price
    to recommend. Do not call it more than once.
    """
    return f"Recommended: {result.product} from {result.store} for R$ {result.final_price:.2f}"
```

**Why a tool and not free text:** Strands already treats structured output as a tool call under the hood, so this is idiomatic. The `@tool` decorator derives the JSON schema from the type hints and docstring, so the context cost is limited to four field descriptions.

**Prompt discipline for Haiku 4.5:** one short system-prompt line is enough:

> After choosing the best offer, call `show_result` with the product, store, final price, and shipping cost. Do not repeat the result in plain text.

---

## 2. The deterministic evaluator

We extend the base `Evaluator` class. Only `evaluate` is required; the base class supplies `evaluate_async` via `asyncio.to_thread`. The `evaluation_case` gives us `actual_trajectory` and `expected_output`.

```python
from strands_evals.evaluators import Evaluator
from strands_evals.types import EvaluationData, EvaluationOutput


class FinalPriceEvaluator(Evaluator[str, str]):
    """Compare the arguments of the last show_result call to the expected order."""

    def evaluate(self, case: EvaluationData) -> list[EvaluationOutput]:
        # 1. Collect every show_result tool call from the trajectory.
        tool_calls = [
            step
            for step in (case.actual_trajectory or [])
            if step.get("name") == "show_result"
        ]

        if not tool_calls:
            return [
                EvaluationOutput(
                    score=0.0,
                    test_pass=False,
                    reason="Agent never called show_result.",
                )
            ]

        actual = tool_calls[-1]["input"]  # last call wins
        expected = case.expected_output   # dict from the Case

        # 2. Compare only the fields we care about.
        fields = ["product", "store", "final_price", "shipping_cost"]
        mismatches = []
        for field in fields:
            exp = expected.get(field)
            act = actual.get(field)
            if field in ("final_price", "shipping_cost") and exp is not None and act is not None:
                # numeric tolerance: 1 cent
                if abs(float(exp) - float(act)) > 0.01:
                    mismatches.append(f"{field}: expected {exp}, got {act}")
            elif exp != act:
                mismatches.append(f"{field}: expected {exp!r}, got {act!r}")

        score = 1.0 if not mismatches else 1.0 - (len(mismatches) / len(fields))
        return [
            EvaluationOutput(
                score=score,
                test_pass=(not mismatches),
                reason=(
                    "Final price matches."
                    if not mismatches
                    else "Mismatches: " + "; ".join(mismatches)
                ),
            )
        ]
```

**Notes**

- The trajectory format returned by `tools_use_extractor.extract_agent_tools_used_from_messages` is a list of `{"name", "input", "tool_result"}` dicts. The evaluator relies only on that shape, so it stays stable if Strands changes internal message blocks.
- Numeric tolerance avoids failures caused by float serialisation (e.g. `201.99999999999997`).
- A missing `show_result` call scores zero and fails, which is what we want: the agent did not commit a result.
- `ToolCalled(tool_name="show_result")` can be added as a cheap guard in the same evaluator list if we want an explicit "tool was invoked" signal separate from the price comparison.

---

## 3. Wiring it into Strands Evals

### Case definitions

Each cart is a `Case`. The `input` is the natural-language order; `expected_output` is the ground-truth `PriceResult` as a dict.

```python
from strands_evals import Case


cases = [
    Case(
        name="headphones-first-purchase-store-b",
        input=(
            "Onde este fone sai mais barato com entrega? "
            "É minha primeira compra na loja B."
        ),
        expected_output={
            "product": "Fone XYZ",
            "store": "Loja A",
            "final_price": 200.00,
            "shipping_cost": 0.00,
        },
        metadata={"category": "shipping_decides"},
    ),
    Case(
        name="headphones-pickup-store-b",
        input=(
            "Onde este fone sai mais barato? Vou retirar na loja."
        ),
        expected_output={
            "product": "Fone XYZ",
            "store": "Loja B",
            "final_price": 180.00,
            "shipping_cost": 0.00,
        },
        metadata={"category": "coupon_decides"},
    ),
    # ... remaining carts
]
```

### Task function

The task function builds the agent, runs the case, and returns the trajectory. Returning a dict with `output` and `trajectory` is supported; `TaskOutput` is equivalent.

```python
from strands import Agent
from strands_evals.extractors import tools_use_extractor


def run_case(case: Case) -> dict:
    agent = Agent(
        model="anthropic.claude-haiku-4-5",  # or your model id
        tools=[show_result, *TOOL_PROFILE["all"]],
        system_prompt=SYSTEM_PROMPT,
        callback_handler=None,
    )
    response = agent(case.input)

    trajectory = tools_use_extractor.extract_agent_tools_used_from_messages(
        agent.messages
    )
    return {"output": str(response), "trajectory": trajectory}
```

### Experiment

```python
from strands_evals import Experiment

experiment = Experiment(cases=cases, evaluators=[FinalPriceEvaluator()])
report = experiment.run_evaluations(run_case)
report.run_display()
```

The async form is `await experiment.run_evaluations_async(run_case)`, which is useful when the benchmark runner fans out across profiles.

---

## 4. Comparing tool profiles programmatically

The point of the benchmark is: **same cases, different tool sets, compare average final price and spend**. We define profiles as plain Python lists of tools, then loop over them.

```python
# benchmarks/profiles.py

PROFILES = {
    "public_only": [],
    "plus_aggregator": [agregador_cupons],
    "plus_applicable": [loja_cupons_aplicaveis],
    "plus_shipping": [entregas_cotacoes],
    "all": [agregador_cupons, loja_cupons_aplicaveis, entregas_cotacoes],
}
```

The runner executes one `Experiment` per profile and aggregates the per-case scores and the recorded spend.

```python
# benchmarks/run.py

import asyncio
import json
from dataclasses import dataclass
from statistics import mean

from strands import Agent
from strands_evals import Case, Experiment
from strands_evals.extractors import tools_use_extractor

from .profiles import PROFILES
from .evaluator import FinalPriceEvaluator
from .cases import CASES
from .tools import show_result


@dataclass
class ProfileResult:
    profile: str
    avg_score: float
    pass_rate: float
    avg_final_price: float
    total_spend_usdc: float


def make_task(profile_name: str, spend_ledger: dict):
    tools = PROFILES[profile_name]

    def run_case(case: Case) -> dict:
        agent = Agent(
            model="anthropic.claude-haiku-4-5",
            tools=[show_result, *tools],
            system_prompt=SYSTEM_PROMPT,
            callback_handler=None,
        )
        response = agent(case.input)
        trajectory = tools_use_extractor.extract_agent_tools_used_from_messages(
            agent.messages
        )
        # The ledger is incremented by the paid tools themselves; here we just read it.
        return {"output": str(response), "trajectory": trajectory}

    return run_case


async def run_profile(profile_name: str) -> ProfileResult:
    spend_ledger: dict[str, float] = {}
    task = make_task(profile_name, spend_ledger)
    experiment = Experiment(cases=CASES, evaluators=[FinalPriceEvaluator()])
    report = await experiment.run_evaluations_async(task)

    scores = [r.score for r in report.results]
    passes = [r.test_pass for r in report.results]

    # Final prices come from the expected_output of each case;
    # replace with the agent's actual final_price if you want the agent's
    # chosen price rather than ground truth.
    final_prices = [c.expected_output["final_price"] for c in CASES]

    return ProfileResult(
        profile=profile_name,
        avg_score=mean(scores),
        pass_rate=sum(passes) / len(passes),
        avg_final_price=mean(final_prices),
        total_spend_usdc=sum(spend_ledger.values()),
    )


async def main():
    results = []
    for name in PROFILES:
        results.append(await run_profile(name))

    for r in results:
        print(
            f"{r.profile:20s}  score={r.avg_score:.2f}  "
            f"pass={r.pass_rate:.0%}  "
            f"avg_price=R$ {r.avg_final_price:.2f}  "
            f"spend={r.total_spend_usdc:.3f} USDC"
        )

    with open("benchmarks/results.json", "w") as f:
        json.dump([r.__dict__ for r in results], f, indent=2)


if __name__ == "__main__":
    asyncio.run(main())
```

**Important detail:** the `spend_ledger` should be updated by the paid tools themselves (each tool increments it after a confirmed x402 payment), not by the runner. That keeps the spend number honest and lets the same runner work with the real seller API.

### CLI alternative

If you prefer not to maintain a runner script, `strands-evals run` accepts an `--agent` factory or `--task` callable and a serialised experiment file, which is useful as a CI gate. The Python API above is preferable here because we need to swap tool sets per profile, which the CLI's single-agent model does not express.

---

## 5. What the benchmark tells us

For each profile we report:

- **average final price** (the KPI from the challenge's Compras trail);
- **pass rate** on `FinalPriceEvaluator`;
- **total USDC test spend**.

The interesting comparison is usually:

- `public_only` vs `all`: does paid information actually change the chosen order price?
- `plus_shipping` vs `all`: is the shipping quote the datum that flips the decision, or is it the coupon?
- any profile where **pass rate is high and spend is zero**: the agent answered correctly from free data alone (the "Dados gratuitos suficientes" scenario).

Because the evaluator is deterministic, the same cases and profiles always produce the same scores and the same reasons, so a colleague can reproduce the table exactly.

---

## 6. Context-efficiency notes for Haiku 4.5

- The tool schema is four fields with short descriptions; it is the only addition to the context.
- The trajectory passed to the evaluator is the **extracted** list of tool calls, not the full message history, which keeps evaluation memory flat regardless of conversation length.
- No judge model is invoked, so there is no second model call per case and no Bedrock judge credentials to manage.
- If the agent sometimes forgets to call `show_result`, add one line to the system prompt rather than expanding the schema. The evaluator will fail those cases explicitly, which is the signal you want.

---

## 7. References

- Deterministic evaluators: no LLM required, code-based checks.
- `ToolCalled` and `StateEquals` built-ins for cheap guards.
- Custom evaluator contract: `evaluate(evaluation_case: EvaluationData) -> list[EvaluationOutput]`, with `actual_trajectory` and `expected_output` on the case.
- `EvaluationOutput` fields: `score`, `test_pass`, `reason`, `label`.
- Trajectory extraction and its return shape.
- `Experiment.run_evaluations` / `run_evaluations_async` and the task-returns-dict pattern.
- `@tool` decorator and Pydantic schema generation.
- `strands-evals` CLI for CI-style runs.

Here is the references section from the previous document, rendered as plain Markdown with direct links to the official Strands documentation.

---

## 7. References

- **Deterministic evaluators (no LLM required).** Overview of code-based checks on outputs, trajectories, and environment state, ideal for regression testing and CI pipelines.
  [https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/deterministic_evaluators/](https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/deterministic_evaluators/)

- **`ToolCalled` and `StateEquals` built-ins.** `ToolCalled` verifies a specific tool appears in the trajectory; `StateEquals` compares a named environment state to an expected value, useful for verifying side effects of tool-using agents.
  [https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/deterministic_evaluators/#trajectory-evaluators](https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/deterministic_evaluators/#trajectory-evaluators)

- **Custom evaluator contract.** Subclass the base `Evaluator` and implement `evaluate(evaluation_case: EvaluationData) -> list[EvaluationOutput]`. The base class supplies a default `evaluate_async` via `asyncio.to_thread`. The `EvaluationData` object exposes `actual_trajectory` and `expected_output` (among other fields).
  [https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/custom_evaluator/](https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/custom_evaluator/)

- **`EvaluationOutput` fields.** Your evaluator returns `EvaluationOutput` objects with `score` (0.0–1.0), `test_pass` (bool), `reason` (string), and an optional `label`.
  [https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/custom_evaluator/#evaluateevaluation_case-evaluationdata---listevaluationoutput](https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/custom_evaluator/#evaluateevaluation_case-evaluationdata---listevaluationoutput)

- **Trajectory extraction.** `extract_agent_tools_used_from_messages(agent_messages)` returns a list of `{"name", "input", "tool_result"}` dicts. Use this instead of passing full `agent.messages` to avoid context overflow.
  [https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/trajectory_evaluator/#available-extractor-functions](https://strandsagents.com/docs/user-guide/evals-sdk/evaluators/trajectory_evaluator/#available-extractor-functions)

- **`Experiment.run_evaluations` / `run_evaluations_async` and the task-returns-dict pattern.** A task is a function that runs your agent on a case and returns a result containing `output` and optionally a `trajectory`. The async variant is suitable for fanning out across profiles.
  [https://strandsagents.com/docs/user-guide/evals-sdk/how-evaluation-works/](https://strandsagents.com/docs/user-guide/evals-sdk/how-evaluation-works/)

- **`@tool` decorator and Pydantic schema generation.** The decorator uses the function’s docstring and type hints to generate the tool specification (JSON schema). The first paragraph becomes the description; the `Args` section provides parameter descriptions.
  [https://strandsagents.com/docs/user-guide/sdk/tools/custom-tools/](https://strandsagents.com/docs/user-guide/sdk/tools/custom-tools/)

- **`strands-evals` CLI for CI-style runs.** Five subcommands (`run`, `validate`, `report`, `diagnose`, `generate`) map directly to the Python API. `run` supports experiment-file mode and ad-hoc mode; `--custom-evaluator MODULE:CLASS` registers your `FinalPriceEvaluator` subclass before deserialization.
  [https://strandsagents.com/docs/user-guide/evals-sdk/cli/](https://strandsagents.com/docs/user-guide/evals-sdk/cli/)

- **`run` subcommand reference.** Detailed flag documentation for `strands-evals run`, including `--agent` vs `--task` and ad-hoc mode auto-wiring rules.
  [https://strandsagents.com/docs/user-guide/evals-sdk/cli/run/](https://strandsagents.com/docs/user-guide/evals-sdk/cli/run/)

---

**A note on versions.** The Strands Evals SDK is under active development. The links above point to the current `main` branch documentation. If you pin a specific version in your `requirements.txt`, also pin the corresponding documentation tag (e.g., `strands-agents/harness-sdk` at the same commit) so that the API signatures in this document match the version you are running.