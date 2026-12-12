# 32 — DynamoDB ledger consumption in buyer-api composition (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1–D6/Q1–Q7 as
> recommended (§11 gate record); delivery pre-authorized (commit
> `slice/dynamo-consumption`, push branch only, PR to `main`, no
> merge). The coder may start.** Loops: 0. Authority: ADR 0005 (frozen human acceptance before
> coding; author ≠ reviewer, clean-context QA), Plan 12 Phase 4.6 (infra +
> consuming slices), Plan 05 §C.6 (`Ledger` protocol, both implementations
> against the same interface), Plan 08 §2.1 (`DYNAMODB_TASK_LEDGER_TABLE`
> env name; `DynamoLedger` consumes env-derived table name at composition),
> Plan 19 §2 (parallel-slice safety; one human gate at a time), Plan 25 D1
> (synthesized `task-ledger` table this slice consumes), Plan 27
> (gate-approved `DynamoLedger` adapter + fake seam, landed), Plan 28
> (buyer `build_agent` `paid_tools` resolution, landed — untouched here).
> Provenance: `gauntlet_specifier`, 2026-12-11; branch
> `slice/dynamo-consumption`, base `main` @ `802049f`
> (`HEAD == origin/main` verified by principal).
>
> **Frozen-acceptance statement:** this spec proposes **no** `features/**`
> delta. The Dynamo legs of ACC-015…ACC-019 already landed in Plan 27
> (fake-backed, §4/§6 there); the buyer legs (ACC-005, ACC-016, ACC-019,
> ACC-021, ACC-023, ACC-024) are non-regression targets only — the default
> composition path is byte-identical in behavior to today (`InMemoryLedger`,
> `main.py:211`). QA's verdict is on §8 of this spec, clean-context
> (diff + raw gate output + this spec only, ADR 0005 item 4).

**Goal.** Wire the landed `DynamoLedger` (Plan 27) into buyer-api
composition: `create_app` selects the ledger implementation from
environment (`LEDGER_BACKEND`), constructing a real `boto3` DynamoDB client
only on the `dynamo` path — or consuming an injected client on the test
seam — with explicit-`ledger=` injection still winning over everything.
The whole downstream identity flow (`set_cap` → `TurnRequest.ledger` →
`StrandsTurnRunner` → `build_agent` → `BudgetGuardCore`) already carries
whichever instance composition resolves (§0), so **one production file
changes** and the agent/hooks/runner files are expected to need **zero**
edits.

## 0. Verified inventory (2026-12-11, this worktree)

| Source | Verified fact this spec builds on |
|---|---|
| `apps/buyer-api/src/buyer_api/main.py:195-211` | `create_app(*, verify_fn=None, … ledger=None …)`; sole production ledger construction at `:211`: `resolved_ledger = ledger if ledger is not None else InMemoryLedger()`. |
| `main.py:227, 243, 248` | `resolved_ledger.set_cap(task_id, …)` runs before the turn; `TurnRequest(…, ledger=resolved_ledger)`; `_release_unsettled(resolved_ledger, …)` wraps `BudgetGuardCore(resolved_ledger)` (`main.py:167-172`). |
| `turn_runner.py:116-124, 145`; `agent.py:23-93, 86` | `StrandsTurnRunner.run` forwards `request.ledger` to `build_agent`; `build_agent` calls `create_budget_guard(ledger)` → `BudgetGuardCore`. Plan 28 `paid_tools` resolution (`agent.py:23-93`) must keep working untouched — it is ledger-agnostic. |
| `packages/shared-python/src/shared_python/dynamo_ledger.py` | `DynamoLedger(client, table_name="task-ledger")`; imports `botocore.exceptions` only, never constructs a client. Composition root (this slice) is its only production client constructor. |
| `tests/test_dynamo_ledger_hardening.py:60+` and `packages/shared-python/tests/test_dynamo_ledger.py` (byte-identical pair, Plan 27 §6) | `FakeDynamoClient` — the offline fake pattern this slice's tests copy (§7). Tests must not import test modules across packages. |
| Declared deps (Plan 27 S0 landed) | `boto3>=1.35,<2` declared by both `apps/buyer-api/pyproject.toml` and `packages/shared-python/pyproject.toml`. **No dep change in this slice.** Root `pyproject.toml` importlinter: `buyer_api → shared_python.dynamo_ledger` is the allowed direction; `shared_python` must not import `buyer_api`. |
| `apps/buyer-api/src/buyer_api/signer.py:130-135` (precedent) | Lazy-`boto3` adapter: `import boto3` inside the production method only (verified: no top-level `boto3`/`botocore`/`dynamo_ledger` import exists anywhere in `buyer_api` today). This slice mirrors it, but at composition time, not per-call (§3 D4). Do **not** copy signer.py's module-level `os.getenv` reads — env is read inside the helper at `create_app` call time (§3 D3). |
| Import pins today | `apps/buyer-api/tests/test_chat.py:661` (`test_main_and_turn_runner_import_without_strands`): `'strands' not in sys.modules` after importing `buyer_api.main`. `test_hooks.py:236` / `tests/test_buyer_hardening.py:1612`: `'boto3' not in sys.modules` for hooks/signer/paid imports. No `boto3`/`botocore` pin exists for `buyer_api.main` yet (§3 D6). |
| Existing buyer tests | Inject ledgers explicitly (`conftest.py`, `test_chat.py` `CountingLedger(InMemoryLedger)`, hardening mirrors). Explicit injection must keep winning over env (§3 D2). |
| Root `pyproject.toml` mutmut `source_paths` | Includes `src/buyer_api` (symlink dir) — `main.py` edits are already in mutation scope; no config change needed. Repo mutation baseline: PASS 0/0 (Plan 28 §8 exit: 2260/2260 killed). |
| Gates baseline (Plan 28 §8, unchanged on `main`) | test PASS (1304 passed); lint FAIL 28 pre-existing errors; complexity FAIL 4 `benchmarks/` functions at/over CRAP 10; deps PASS; duplication PASS. This slice must add zero new findings (§8). |

## 1. Goal-restated scope boundary

This slice is **consumption wiring only**: env-selected construction at the
buyer composition root. The adapter (Plan 27), the table (Plan 25 infra
synth), and the downstream ledger identity flow already exist and are
**read-only** here. Real-table/deployment smoke is out of scope (§6, §9 R3).

## 2. Identity flow — zero-change expectation (pinned)

**Recommendation: `agent.py`, `hooks.py`, `turn_runner.py` receive zero
edits.** The verified chain (`main.py:211` → `:227` `set_cap` → `:243`
`TurnRequest.ledger` → `turn_runner.py:145` → `agent.py:86`
`create_budget_guard(ledger)` → `BudgetGuardCore`; plus
`_release_unsettled` wrapping `BudgetGuardCore(resolved_ledger)`) carries
any `Ledger` instance opaquely. Composition resolving a `DynamoLedger` at
`main.py:211` therefore reaches the guard, the runner, and
`_release_unsettled` with no downstream change — exactly as Plan 27's
"buyer composition switch is a later slice" intended.

**Gate question (flag, not silently edit):** if the coder concludes any of
`agent.py`/`hooks.py`/`turn_runner.py` *must* change, that is STOP +
report to the specifier with cause (expected cause: none) — a must-change
contradicts this verified inventory and reopens the slice via loop-back,
per ADR 0005 item 2. *Rejected:* pre-authorizing "small" downstream edits
— the identity flow is the slice's reason to be one-file; loosening it
invites scope creep into Plan 28's pinned surface.

## 3. Decisions D1–D6 (recommendation-first; human-gate questions in §9)

### D1 — Configuration seam: `LEDGER_BACKEND`, exact literals (Q1)

**Recommend:**

| Env var | Accepted values (exact, case-sensitive, no stripping) | Unset or empty (`""`) |
|---|---|---|
| `LEDGER_BACKEND` | `"memory"` → `InMemoryLedger`; `"dynamo"` → `DynamoLedger` | `"memory"` (today's default) |
| `DYNAMODB_TASK_LEDGER_TABLE` | any non-empty string → that table name | `"task-ledger"` (`DynamoLedger` ctor default, Plan 25 D1) |
| `AWS_REGION` | any non-empty string → `region_name=` | `None` |
| `DYNAMODB_ENDPOINT_URL` | any non-empty string → `endpoint_url=` | `None` |

Any other non-empty `LEDGER_BACKEND` value — including `"Dynamo"`,
`" dynamo"`, `"dynamodb"`, `"postgres"` — raises `ValueError` at
`create_app` (§4). **Never** a silent fallback to memory: a typo silently
downgrading to per-process storage is the multi-instance divergence hazard
(R4), and env values are operator-controlled literals, not user input to
be liberal about. `DYNAMODB_TASK_LEDGER_TABLE=""` defaults rather than
errors: empty env is the idiomatic "unset" artifact of templated deploys,
and the ctor default is already pinned; asymmetry with unknown-backend
erroring is deliberate (unknown *selector* = wrong kind of ledger;
empty *parameter* = use the default parameter).

*Rejected:* strip+casefold tolerance (`" Dynamo "` accepted) — hides
config drift, adds mutation surface for zero operator benefit, and makes
the accepted set fuzzy. *Rejected:* erroring on empty table var — punishes
harmless templating artifacts; the `or "task-ledger"` branch is
mutation-pinned either way (§7).

### D2 — Precedence: explicit `ledger=` > injected client > env > memory (Q2)

**Recommend** this total order, owned by one helper (§3 D3):

1. `create_app(ledger=<instance>)` — wins over everything, **including**
   `LEDGER_BACKEND=dynamo` and including an unknown backend value (env is
   not even read for selection when an explicit ledger is passed — pinned
   by test §7 (f)). The `dynamo_client` seam is likewise ignored.
2. `ledger=None` + `LEDGER_BACKEND=dynamo` + `dynamo_client` injected →
   `DynamoLedger(dynamo_client, table)`; **no `boto3` import or factory
   call at all** (§4).
3. `ledger=None` + `LEDGER_BACKEND=dynamo` + no injected client → real
   client constructed (§3 D4), then `DynamoLedger(client, table)`.
4. Otherwise (`memory`/unset) → `InMemoryLedger()`; a `dynamo_client`
   passed alongside is **ignored quietly** (not an error).

*Rejected:* erroring when `dynamo_client` is provided but backend ≠
`dynamo` — the mismatched-client case cannot occur in production wiring
(only tests pass the seam), and erroring would force every hermetic case
to double-set env against the helper's total-order simplicity. Symmetry
with rule 1 (explicit things quietly override) is the point. The
ignore-branch is mutation-pinned (test §7 (f) second leg).

### D3 — Construction site + seams: one helper in `main.py` (Q3)

**Recommend:**

```python
def _resolve_ledger(ledger=None, *, dynamo_client=None, environ=None):
    if ledger is not None:
        return ledger
    env = os.environ if environ is None else environ
    backend = env.get("LEDGER_BACKEND") or "memory"
    if backend == "memory":
        return InMemoryLedger()
    if backend != "dynamo":
        raise ValueError(f"unknown LEDGER_BACKEND {backend!r}: expected 'memory' or 'dynamo'")
    table_name = env.get("DYNAMODB_TASK_LEDGER_TABLE") or "task-ledger"
    if dynamo_client is not None:
        client = dynamo_client
    else:
        import boto3  # lazy: production dynamo path only (signer.py precedent)
        client = boto3.client(
            "dynamodb",
            region_name=env.get("AWS_REGION") or None,
            endpoint_url=env.get("DYNAMODB_ENDPOINT_URL") or None,
        )
    from shared_python.dynamo_ledger import DynamoLedger  # lazy, dynamo branch only
    return DynamoLedger(client, table_name)
```

- `create_app` gains keyword-only `dynamo_client=None` (after the existing
  `ledger` param; signature otherwise byte-stable) and its body replaces
  `main.py:211` with `resolved_ledger = _resolve_ledger(ledger,
  dynamo_client=dynamo_client)`. Helper name `_resolve_ledger` is pinned.
- **Environ source:** injected mapping with `None` → live `os.environ`
  read inside the helper at `create_app` call time. Tests pass explicit
  dicts (hermetic, no ambient leakage) plus `monkeypatch.setenv` legs for
  the `environ=None` ambient path. *Rejected:* required-mapping-only
  (production caller must remember to pass `os.environ` — a second
  forgotten-wire hazard of exactly the R4 kind). *Rejected:*
  module-level env reads (signer.py anti-pattern for this slice — env
  must be read at composition time, never import time).
- **Import discipline inside the helper:** `import boto3` only in the
  else-branch (no-injected-client); `DynamoLedger` imported only on the
  dynamo branch. The default/memory path constructs **no** boto3 client
  and imports **no** boto3/`botocore`/`dynamo_ledger` (pinned, §3 D6/§7 (h)).
- `create_budget_guard`/`BudgetGuardCore` construction sites
  (`agent.py:86`, `main.py:167-172`) are **not** touched — they receive
  the resolved instance via the existing identity flow (§2).

*Rejected:* monkeypatching `boto3.client` as the *only* test seam — makes
every dynamo test depend on the real `boto3` import + factory patching
plumbing, and cannot assert the "injected-client ⇒ zero boto3 import"
property (§4). The factory-patch seam is still used for leg (g) (§7).

### D4 — Production client construction: eager, lazy-import, no probe (Q4)

**Recommend (production path only — backend `dynamo`, no injected client):**

- Lazy `import boto3` inside the helper (D3 sketch), then
  `boto3.client("dynamodb", region_name=<AWS_REGION or None>,
  endpoint_url=<DYNAMODB_ENDPOINT_URL or None>)` — exact env names pinned
  in D1. `AWS_REGION` (not `AWS_DEFAULT_REGION`) is the one pinned name;
  `DYNAMODB_ENDPOINT_URL` (not the `AWS_ENDPOINT_URL_*` family) for
  local-endpoint deployments.
- **No credentials read in code.** No `aws_access_key_id`/`aws_secret_*`
  kwargs, no env reads for credential vars — boto3's default chain only.
- **Eager at composition:** the factory call runs inside `create_app`;
  any exception it raises propagates out of `create_app` (no app object,
  no fallback — §4). Honest boundary, stated plainly: `boto3.client(...)`
  construction makes no network call and may not itself raise
  `NoRegionError`/credential errors (lazy signing) — those surface at the
  first ledger operation (first `set_cap` in `/chat`). Eagerness still
  buys: factory-level config errors fail at startup, the import happens
  exactly once at composition, and leg (g) can pin "factory raising ⇒
  `create_app` raises, no memory fallback".
- **No table-existence probe.** No `describe_table` (or any API call) at
  composition. A missing table surfaces at first `set_cap` as a
  service `ClientError` — accepted boundary. *Rejected:* describe-table
  probe — network I/O at composition breaks offline-import/composition
  symmetry, needs its own error taxonomy (missing vs. denied vs.
  throttled), and races table creation; a deployed-table smoke is a
  deployment/operator act (Plan 12 4.6 note, §6), not a composition
  precondition.

*Rejected:* signer-style lazy-on-first-use client (defer factory call
until first ledger op) — the signer defers because it is constructed
standalone and signs per-call; here the brief's rule is explicit error
at composition, not silent fallback: an app that starts and then 500s on
first `/chat` is strictly worse than one that refuses to start. The
composition/tests also stay uniform (one construction site, one time).

### D5 — Failure behavior matrix (Q5)

All failures occur **before** any app object is returned (the helper runs
at the top of `create_app`, replacing `main.py:211`); no route ever
serves with a half-resolved ledger.

| Condition | Behavior (pinned) |
|---|---|
| Unknown non-empty `LEDGER_BACKEND` | `ValueError` from `create_app`; message exactly `unknown LEDGER_BACKEND '<value>': expected 'memory' or 'dynamo'` (value via `!r`). No fallback. |
| Backend `dynamo`, factory raises (any exception from `boto3.client(...)`) | Propagates unchanged out of `create_app`. No `InMemoryLedger` fallback, no app. |
| Backend `dynamo`, injected `dynamo_client` | `DynamoLedger` over the fake; **zero** `boto3` import/factory call (import statement is in the untaken branch). |
| Backend `dynamo`, no region anywhere (env + boto3 chain) | Factory called with `region_name=None` (pinned kwargs, leg (g)); real-service failure (e.g. `NoRegionError`) surfaces at first operation — accepted boundary (D4). |
| Explicit `ledger=` + any env (incl. unknown backend, incl. `dynamo`) | Explicit instance returned; env unread for selection; injected client ignored; zero boto3. |
| Backend unset/`""`/`memory` | `InMemoryLedger()`; injected client (if any) ignored; zero boto3 import/construction. |

*Rejected:* broad `except Exception → InMemoryLedger` anywhere in the
helper — that is precisely the silent-degradation this slice exists to
prevent (ADR 0005: failure = loop back, never a quiet substitute).

### D6 — Import discipline (Q6)

**Recommend:** importing `buyer_api.main` imports neither `strands`
(existing pin, byte-stable) nor `boto3`, nor `botocore`, nor
`shared_python.dynamo_ledger` — all AWS surface enters lazily inside the
helper's dynamo branch only (D3). Test additions (§7 (h)):

- A **sibling** subprocess pin next to `test_chat.py:661`
  (`test_main_imports_without_boto3_botocore_or_dynamo_ledger`): import
  `buyer_api.main`, assert `'strands'`, `'boto3'`, `'botocore'`, and
  `'shared_python.dynamo_ledger'` all absent from `sys.modules`. Sibling,
  not an edit to the existing test — the strands pin stays byte-identical.
- A stronger composition pin (same subprocess style): stripped env,
  `create_app(...)` default path, assert boto3-family still absent after
  composition.

Coder probes in scratch first (ADR 0005 probe method): `botocore` absence
after `import buyer_api.main` is expected clean (verified today: no
top-level botocore/boto3 import in `buyer_api`; `signer.py` top level is
stdlib + `x402` only). If the probe contradicts this (an imported
third-party module pulls `botocore` today), assert `boto3` +
`dynamo_ledger` only, record the probe + cause in the handoff — never
weaken the strands pin. Existing pins `test_hooks.py:236` /
`tests/test_buyer_hardening.py:1612` stay **byte-identical** (their
modules are untouched by this slice; restating them would be churn).

## 4. (reserved — failure matrix is D5 above; numbering kept contiguous)

## 5. Frozen-acceptance statement

Zero `features/**` delta (see header). ACC-015…019 Dynamo legs landed in
Plan 27; this slice provides their production construction path only.
Buyer legs ACC-005/016/019/021/023/024 are non-regression: with env unset
the app composes exactly as today. Any expectation that composition
*text* (new env names, error wording) belongs in frozen Gherkin is a gate
question (§9 Q7) — recommendation: no, composition mechanics are internal
contract pinned by package tests, mirroring Plan 28 D6.

## 6. Scope guards (verbatim)

- **Allowed (coder diff):**
  - `apps/buyer-api/src/buyer_api/main.py` — **the only production file**
    (`_resolve_ledger` + `create_app` keyword-only `dynamo_client=None` +
    `:211` rewiring).
  - `apps/buyer-api/tests/test_ledger_composition.py` (**new file** —
    recommendation over additions to `test_chat.py`: the (a)–(i) matrix
    is a coherent composition suite; `test_chat.py` stays untouched
    except the D6 sibling pin, which the coder may place in the new file
    instead — either way additions-only there).
  - `tests/test_buyer_hardening.py` — **appended composition mirror
    section, additions-only** (mutation-facing root mirror, Plan 27 §6 /
    Plan 28 hardender precedent; the branch-killing legs land here so the
    root-focused mutation run sees them).
  - `docs/plans/32*` (this spec; coder does not edit it — gate record is
    coordinator/specifier territory).
- **Read-only (zero edits expected; §2 flag procedure if violated):**
  `apps/buyer-api/src/buyer_api/agent.py`, `hooks.py`, `turn_runner.py`,
  `signer.py`, `tools.py`, `paid.py`; Plan 28 `build_agent` resolution
  surface.
- **Forbidden:** `packages/shared-python/src/shared_python/dynamo_ledger.py`
  (and all `packages/**`), `infra/**`, `features/**`, seller/sim-data/
  oracle sources, `benchmarks/**`, root `pyproject.toml`/`uv.lock`,
  `scripts/gates/**`, `apps/buyer-api/pyproject.toml` (deps already
  declared — no change), `shared_python/__init__.py` exports.
- Offline only: no network, live LLM, KMS, seller call, or real AWS in
  any test. All dynamo legs run against the copied fake (§7) or a
  monkeypatched factory.

**Plan 12 Phase 4.6 note.** This slice is the *consumption* step of 4.6:
the `task-ledger` table was already synthesized (Plan 25 D1), the adapter
landed (Plan 27), and buyer composition now selects it by env. Deployment
wiring (task definition env, IAM, live-table smoke) remains operator/
later-slice territory — explicitly not this slice (§6 forbidden list
includes `infra/**` for exactly this reason).

## 7. Test plan (exit criteria detail)

**Fake reuse (decided):** copy `FakeDynamoClient` verbatim from
`tests/test_dynamo_ledger_hardening.py:60+` into the new test file, with a
header comment citing the source (Plan 27 §4/§6 fake: PINNED-expression
dispatch, genuine `ClientError`s, `Decimal` asserts). Do **not** import
test modules across packages. The root hardening mirror imports the fake
from the sibling root test module (`from test_dynamo_ledger_hardening
import FakeDynamoClient` — same directory, prepend import mode, Plan 27
loop-2/2 lesson respected); if collection proves fragile in practice, the
coder copies instead and records it in the handoff (duplication-gate
monitor, R5).

| # | Case | Setup | Expect |
|---|---|---|---|
| (a) | Default memory identity | env unset (explicit `environ={}` + one `monkeypatch.delenv` ambient leg); scripted runner capturing `TurnRequest` | `request.ledger` is an `InMemoryLedger`; `set_cap` recorded on it before runner ran (shared call-order log) |
| (b) | `LEDGER_BACKEND=memory` | as (a) legs | `InMemoryLedger`, identical observable path |
| (b′) | `LEDGER_BACKEND=""` | empty string | treated as unset → memory (mutation kill: `or "memory"` branch) |
| (c) | Dynamo end-to-end via fake | `dynamo` + injected fake + scripted runner reserving through the real guard (`create_budget_guard(request.ledger)` / `BudgetGuardCore`) | `DynamoLedger` instance is `request.ledger`; cap copied **before** runner invocation (fake recorded the `set_cap` `update_item` first); ACC-016/017 numbers: cap 0.03, reserve 0.02 ok / second 0.02 blocked; settle success → spent 0.02, remaining 0.01 — all through the fake, offline |
| (d) | Custom table | `dynamo` + fake + `DYNAMODB_TASK_LEDGER_TABLE=custom-ledger` | fake's recorded calls carry `TableName == "custom-ledger"`; unset **and** `""` legs see `"task-ledger"` |
| (e) | Unknown backend | `LEDGER_BACKEND=postgres` (and a case-variant leg `"Dynamo"`) | `ValueError` from `create_app`, exact D5 message (one equality pin + substring pins); no app returned; runner never invoked |
| (f) | Explicit wins | explicit ledger (e.g. `CountingLedger`) + `LEDGER_BACKEND=dynamo` + injected fake; second leg: explicit + `LEDGER_BACKEND="garbage"`; third leg: no explicit + `LEDGER_BACKEND=memory` + injected fake | explicit instance is `request.ledger` in legs 1–2 (no error, fake untouched, zero boto3 factory calls); leg 3 → `InMemoryLedger`, fake untouched (D2 ignore-branch kill) |
| (g) | Production factory path | `dynamo`, no injected client, `boto3.client` monkeypatched with a recording fake factory: legs (i) env region+endpoint set, (ii) both unset → `None`, (iii) both `""` → `None`; (iv) factory raises `RuntimeError` | factory called once with exactly `("dynamodb", region_name=…, endpoint_url=…)`; returned fake client feeds `DynamoLedger`; leg (iv): exception propagates out of `create_app`, no app, **no** memory fallback |
| (h) | Import isolation | subprocess pins per D6 | `strands`/`boto3`/`botocore`/`shared_python.dynamo_ledger` absent after main import; boto3-family still absent after default `create_app()` composition |
| (i) | `build_agent` identity + Plan 28 non-regression | fake+`dynamo` composition; monkeypatched fake `strands.Agent` (pattern `apps/buyer-api/tests/test_agent.py:277+`); named fake in `paid_tools` inventory, profile naming it | captured `hooks[0].ledger is` the resolved `DynamoLedger`; tools == free trio + the bound fake identity (no raw strings) — Plan 28 resolution untouched |

**Hermeticity (binding):** every in-process leg passes an explicit
`environ` mapping or uses `monkeypatch.setenv/delenv`; the ambient
`environ=None` path gets exactly its legs (a)/(g) via monkeypatch. No leg
may depend on the runner shell's env (R1).

**Mutation obligations (every helper branch killed):** ledger-not-None
(early return); `environ=None` → `os.environ`; backend unset / `""` /
`memory` / `dynamo` / unknown (message value pinned); table unset / `""`
→ default, custom; client injected vs. factory; `AWS_REGION` set / unset /
`""`; `DYNAMODB_ENDPOINT_URL` set / unset / `""`; factory-raise
propagation (no-fallback assert); ignore-branch (f) leg 3; import pins
(h). CRAP < 10 on `_resolve_ledger`/`create_app` (branch count is small;
cognitive-complexity gate watches the helper). The gauntlet_hardender
owns the repo-wide clean-cache `0/0` run; root mirror additions above are
what make helper mutants die under the root-focused runner.

## 8. Exit criteria (binary; QA re-runs clean-context)

```bash
uv run pytest apps/buyer-api/tests/test_ledger_composition.py apps/buyer-api/tests/test_chat.py apps/buyer-api/tests/test_agent.py tests/test_buyer_hardening.py -q   # offline, env-hermetic (§7)
./scripts/gates/test.sh        # PASS; main.py at 100% branch coverage (helper fully exercised)
rm -rf mutants/ && ./scripts/gates/mutation.sh   # PASS: survived=0 unchecked=0; _resolve_ledger mutants listed and killed
./scripts/gates/deps.sh        # PASS; buyer_api -> shared_python.dynamo_ledger only (no new edges, contracts kept)
./scripts/gates/check.sh       # no new failures vs §0 baseline: lint 28 pre-existing / complexity 4 benchmarks-only functions IDENTICAL counts; duplication PASS (fake-copy monitor, R5 — adjudicate, never silent)
```

Plus QA PASS on diff + raw gate output (clean context, ADR 0005 item 4).
Diff-shape check (QA greps): `git diff --stat` touches only §6-allowed
files; `git diff -- apps/buyer-api/src/buyer_api/agent.py
apps/buyer-api/src/buyer_api/hooks.py
apps/buyer-api/src/buyer_api/turn_runner.py packages/ infra/ features/`
is **empty**. Any surviving mutant claimed equivalent goes through the
Plan 20 adjudication path (documented proof, human decision); 2 failed
loops per cause → escalate (§9).

## 9. Human gate questions (recommendation-first)

Approving the spec = approving D1–D6 + §2 + §6/§7 as written (human freeze
act, ADR 0005 item 3). The coder starts only after the freeze is recorded
here (§10).

- **Q1 — Config seam (D1):** exact literals `"memory"`/`"dynamo"`,
  case-sensitive, no stripping; unset/`""` → memory; unknown → `ValueError`
  `unknown LEDGER_BACKEND '<v>': expected 'memory' or 'dynamo'`. Table var
  unset/`""` → `"task-ledger"`. Region/endpoint vars `AWS_REGION` /
  `DYNAMODB_ENDPOINT_URL`, empty → `None`. *Recommend: approve.*
  Rejected: strip+casefold tolerance (drift-hiding); empty-table-var
  error (punishes templating artifacts).
- **Q2 — Precedence (D2):** explicit `ledger=` > injected `dynamo_client`
  (dynamo path only) > env > memory; `dynamo_client` with backend ≠
  `dynamo` ignored quietly. *Recommend: approve.* Rejected: error on
  mismatched injection (impossible in prod wiring; buys nothing, costs a
  second failure surface).
- **Q3 — Helper + seams (D3):** single `_resolve_ledger` in `main.py`;
  keyword-only `create_app(dynamo_client=None)`; `environ=None` →
  `os.environ` read at call time; lazy `boto3`/`DynamoLedger` imports on
  the dynamo branch only. *Recommend: approve.* Rejected:
  monkeypatched-`boto3.client`-only testing (cannot pin zero-import);
  module-level env reads.
- **Q4 — Client construction (D4):** eager factory call at `create_app`;
  default credential chain only; **no** table probe (missing-table
  failure at first `set_cap` — accepted boundary). *Recommend: approve.*
  Rejected: lazy-on-first-use (starts-then-500s); `describe_table` probe
  (composition network I/O + error taxonomy for a deployment-time smoke).
- **Q5 — Failure matrix (D5):** composition-time errors only; factory
  exceptions propagate; never a memory fallback. *Recommend: approve.*
- **Q6 — Import pins (D6):** new sibling pin asserts
  strands/boto3/botocore/`dynamo_ledger` absent after main import +
  default composition; existing pins byte-identical; botocore leg
  conditional on the scratch probe (fallback recorded, never silently
  dropped). *Recommend: approve.*
- **Q7 — Frozen acceptance (§5) + zero-change files (§2/§6):** no
  Gherkin delta; `agent.py`/`hooks.py`/`turn_runner.py` read-only with
  the STOP-and-report flag procedure. *Recommend: approve.* Alternative:
  freeze composition-error wording into ACC text — rejected (widens the
  frozen suite for unfrozen mechanism, Plan 28 D6 precedent).

**Residual risks (accepted, recorded):** R1 ambient-env leakage — a test
runner exporting `LEDGER_BACKEND`/`AWS_*` can flip default-path legs;
mitigated by §7 hermeticity binding (explicit mappings / monkeypatch /
stripped subprocess env). R2 `NoRegionError`/credential failures surfacing
at first operation rather than composition (D4 boundary — accepted,
honestly stated). R3 fake-vs-service fidelity for the consumption legs —
Plan 27 R1 already recorded; real-table smoke is deployment territory
(§6 note). R4 operator forgets `LEDGER_BACKEND=dynamo` in a multi-instance
deploy → silent per-process ledger divergence; mitigated by D1's
explicit-error rule (typos fail loud) + this spec; the memory **default**
itself is accepted for dev/single-instance (today's behavior, unchanged).
R5 duplication gate vs. the copied `FakeDynamoClient` (§7 monitor +
import-first mitigation). R6 `boto3` import cost paid once, only on the
dynamo path — accepted.

## 10. Handoff (principal collects; coder starts only after §9 freeze)

```
goal: slice/dynamo-consumption (Plan 32, D1-D6 as gated; Q1-Q7 in §9)
acceptance: none newly bound; ACC-015…019 dynamo legs (Plan 27) gain
  production construction path; ACC-005/016/019/021/023/024 buyer legs
  non-regression (default path byte-identical behavior)
diff: <stat + paths; §6-allowed only; agent/hooks/turn_runner diff empty>
gates: <verbatim §8 output; scratch-probe record for D6 botocore leg>
loops: <n>/<cause>    pending: <text>
risks: R1 ambient env · R2 first-op failures · R4 forgotten env (see §9)
```

## 11. Gate record (human freeze, 2026-12-11, via `question` tool, principal)

- **Q1 — Config seam (D1):** Approved as recommended. `LEDGER_BACKEND`
  exact literals `"memory"`/`"dynamo"` (case-sensitive, no stripping);
  unset/`""` → memory; unknown → `ValueError`
  `unknown LEDGER_BACKEND '<v>': expected 'memory' or 'dynamo'`.
  `DYNAMODB_TASK_LEDGER_TABLE` unset/`""` → `"task-ledger"`;
  `AWS_REGION`/`DYNAMODB_ENDPOINT_URL` empty → `None`.
- **Q2 — Precedence (D2):** Approved as recommended. Explicit `ledger=` >
  injected `dynamo_client` (dynamo path only) > env > memory;
  `dynamo_client` with backend ≠ `dynamo` ignored quietly.
- **Q3 — Helper + seams (D3):** Approved as recommended. Single
  `_resolve_ledger` in `main.py`; keyword-only
  `create_app(dynamo_client=None)`; `environ=None` → `os.environ` at call
  time; lazy `boto3`/`DynamoLedger` imports on the dynamo branch only.
- **Q4 — Client construction (D4):** Approved as recommended. Eager
  factory call at `create_app`; default credential chain only; no table
  probe (missing-table failure at first `set_cap` — accepted boundary).
- **Q5 — Failure matrix (D5):** Approved as recommended. Composition-time
  errors only; factory exceptions propagate; never a memory fallback.
- **Q6 — Import pins (D6):** Approved as recommended. Principal scratch
  probe 2026-12-11 (`import buyer_api.main` in a fresh interpreter):
  `strands`, `boto3`, `botocore`, `shared_python.dynamo_ledger` all
  absent from `sys.modules` — the botocore leg is therefore
  **unconditional** (the §3 D6 fallback is not expected to trigger; if
  the coder's probe contradicts, record + report, never weaken silently).
- **Q7 — Frozen acceptance + zero-change files (§5/§2/§6):** Approved as
  recommended. Zero Gherkin delta; `agent.py`/`hooks.py`/`turn_runner.py`
  read-only with the STOP-and-report flag procedure.
- **Delivery:** pre-authorized at the same gate — commit on
  `slice/dynamo-consumption`, push branch only, open PR to `main` with
  verbatim gates + loops; never merge, never push `main`; merge
  `origin/main` + re-run gates if main advanced.

Loop ledger: specifier 0 loops. No cause looped.

## 12. Exit record (2026-12-11, gauntlet complete; delivery by PR)

Sequence: specifier → human gate (§11) → coder → cleaner → architect →
hardender → qa (clean context, diff + raw gates + frozen ids only) →
PASS. Loops per cause: coder 1/step-cap (closed on delivery; principal
re-ran the pending post-format scoped suite: 74 passed + 14 mirror,
ruff clean); cleaner 1/step-cap + 1 real finding (CRAP: pre-split
`_resolve_ledger` measured CRAP 10.0 at cc=10 — at the <10 ceiling
regardless of coverage — fixed behavior-preserving in-role by splitting
client acquisition into `_dynamo_client_for`; pinned `_resolve_ledger`
name/signature/behavior retained; principal verified post-edit: CRAP
7.0 / 4.0 / `create_app` 3.0, all 100% coverage); architect PASS 0
(deps 4 KEPT, forbidden-path diff empty); hardender 0 (clean-cache run
1 PASS: 2313/2313 killed, 0 survivors to kill, helpers actually mutated
— 52 mutants across the two helpers); qa PASS 0 (independent frozen
suite re-run: 64 passed, 14 skipped; lint/complexity baseline drift
adjudicated pre-existing — intervening merges after the a032619
baseline, zero slice hunks). No cause exceeded 1 loop-back; no
threshold renegotiated.

Principal aggregate gates (`./scripts/gates/check.sh`, `mutants/`
cache removed first; branch merged with `origin/main` twice during
delivery — PR #17/#18, then PR #19 web + PR #20 duplication-S0, both
path-disjoint from this slice — and gates re-ran after each merge;
final numbers on merged HEAD, `HEAD` current with `origin/main`):

```
1351 passed, 14 skipped        (test gate: PASS)
Found 7 errors.                (lint gate: FAIL — pre-existing only; scoped ruff on slice files clean)
functions checked: 238; at/over CRAP 10: 3   (complexity gate: FAIL — benchmarks/ rows only: run.py main 17.18, aggregate 13.05, evaluator.py FinalPriceEvaluator 10.0)
Analyzed 43 files, 100 dependencies.         (deps gate: PASS)
Contracts: 4 kept, 0 broken.
Found 10 clones.               (duplication gate: PASS — 88 duplicated lines, 0.79% vs 0.8% threshold; margin thin, recorded)
mutation gate: survived=0 unchecked=0       (mutation gate: PASS)
===== gate summary =====
PASS test
FAIL lint (exit 1)
FAIL complexity (exit 1)
PASS deps
PASS duplication
PASS mutation
```

QA's clean-context PASS was recorded pre-merge on the slice diff;
both merges touched zero slice files and the full aggregate re-ran
green-as-baseline after each (above) — coordinator re-review of diff +
this raw output at PR stage per Plan 19.

Diff (vs `origin/main`): `apps/buyer-api/src/buyer_api/main.py`
(+34/−1: `_resolve_ledger` + `_dynamo_client_for`, keyword-only
`create_app(dynamo_client=None)`),
`apps/buyer-api/tests/test_ledger_composition.py` (new, 597 lines:
Plan 32 §7 (a)–(i) incl. copied `FakeDynamoClient`, offline end-to-end
spend-cap flow, subprocess import pins, Plan 28 `build_agent`
identity leg), `tests/test_buyer_hardening.py` (+181 appended mirror,
sibling-imports the fake), `docs/plans/32*` (this spec). Zero diff on
`agent.py`/`hooks.py`/`turn_runner.py`/`packages/`/`infra/`/
`features/`/`benchmarks/`.

Residual (documented, out of slice): duplication PASS margin is thin
(0.79% vs 0.8%) — a future clone source can flip it; kept verbatim fake
per §7 decision (cleaner measured, no restructure authorized by a PASS).
D4 boundary stands: `NoRegionError`/credential/missing-table failures
surface at first ledger operation, never silently at composition.
Default-memory multi-instance divergence if an operator forgets
`LEDGER_BACKEND=dynamo` — typos fail loud; the default itself is
today's accepted dev behavior (R4).
