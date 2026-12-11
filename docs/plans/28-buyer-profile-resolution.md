# 28 — Buyer profile resolution (working spec)

> **Status: APPROVED at human gate 2026-12-11 — D1–D6 as recommended**
> (D1 profile governs/extras dropped; D2 one ValueError listing all
> unresolved names before construction; D3 paid_tools=None + non-empty
> profile fails fast via D2; D4 non-string entries passthrough; D5
> signature-stable private helper; D6 zero Gherkin delta — see §7 gate
> record). No code before this freeze. Branch
> `slice/buyer-profile-resolution`, base `main` @ `a032619`
> (`HEAD == origin/main` verified).
> Authority: ADR 0005 (frozen human acceptance before coding; pinned gates;
> CRAP < 10; author ≠ reviewer), Plan 15 (loop caps), Plan 23 §2.6
> (PROFILES wiring intent), Plan 24 §2.4/§2.5 + §11 (StrandsTurnRunner
> contract), Plan 26 §3 D1 + §9/§10 (branch
> `origin/slice/4-7-benchmarks-wiring`, PR #13: name strings; "resolution
> belongs to buyer composition"; merge gate). This slice unblocks PR #13's
> merge; it does not land PR #13's data.

**Goal:** make `build_agent` resolve shared profile name strings to bound
paid callables from the injected `paid_tools` inventory, so a real strands
`Agent` is constructible under every profile once PR #13 populates
`PROFILES` — without ever passing a raw string to strands.

## 1. Problem and reproduction (probe-verified)

`build_agent(InMemoryLedger(), profile='all')` raises, once `PROFILES`
holds name strings:

```
ValueError: Failed to load tool aggregator_coupons:
Tool string "aggregator_coupons" is not a valid tool string
```

Strands treats string tools as module paths. Root cause:
`apps/buyer-api/src/buyer_api/agent.py:43` unpacks `*PROFILES[profile]`
raw, plus `*(paid_tools or [])` at `:44`. On `main` today every shared
profile is `[]` (`packages/shared-python/src/shared_python/profiles.py:8–14`,
verified), so the bug is latent; it fires the moment PR #13 lands
`public_only=[]`, `plus_aggregator=["aggregator_coupons"]`,
`plus_applicable=["store_applicable_coupons"]`,
`plus_shipping=["shipping_quotes"]`,
`all=[the three]` (Plan 26 §3 D1, read via
`git show origin/slice/4-7-benchmarks-wiring:...profiles.py`).
Reproduction on this branch (pre-PR13) is by monkeypatched profile names
(§4); PR #13's branch already confirmed the real-strands string rejection
by registry inspection (Plan 26 §10, architect).

Inventory anchors: `PaidTools` methods carry `__name__` (`tools.py:89–111`);
`StrandsTurnRunner` contract at `turn_runner.py:116–124` (free trio owned
by `build_agent`; `tools_factory` supplies paid tools only; no factory ⇒
`paid_tools=[]`; profile default `"all"`); fake-`Agent` construction tests
at `apps/buyer-api/tests/test_agent.py:277–306` and hardening mirrors
`tests/test_buyer_hardening.py:1507–1553`, `:3874–3889`. PR #13 restated
the `:1547`-area mirror to expect raw name strings; **this spec
supersedes that expectation** (free trio + bound callables, never raw
strings — §4 M2, §5).

## 2. Decisions D1–D6 (recommendation-first)

### D1 — Resolution; the profile governs; extras dropped

**Recommend:** index `paid_tools` by `__name__`; resolve each string
profile entry to the indexed callable. Tools list order: free trio
(`get_checkout_context`, `commit_order`, `clear_product_lock`, unchanged)
+ resolved paid callables **in profile order**. `paid_tools` entries not
named by the profile (extras, named or not) are **dropped**.

Rationale: profiles are the single-sourced experimental factor
(ACC-051). Blanket-appending the inventory would enable paid tools under
`public_only` and duplicate profile-named tools. The
`turn_runner.py:116–124` substantive pin — `tools_factory` supplies *paid
tools only*, never the free trio — is preserved: the factory supplies the
inventory, the profile selects from it (gating tests pin only fake-factory
kwargs forwarding). The docstring phrase "and appends `paid_tools`"
describes today's mechanics and goes stale — follow-up in §5 (read-only
here). *Rejected alternative:* blanket-append preserved (resolved +
remaining inventory) — defeats profile governance under a superset
inventory, needs dedup branches, makes `public_only` honesty depend on
caller curation.

### D2 — Unknown/missing name: one `ValueError`, before construction

**Recommend:** collect **all** unresolved names across the profile
entries, then raise before any `Agent` construction (no partial agent;
no string ever reaches strands):

```
ValueError: unresolved profile tools for profile '<profile>': <name>, <name>
```

Names joined `", "` in profile order, one entry per profile occurrence.
Tests assert substrings (`unresolved profile tools`, quoted profile, each
missing name), one exact-message equality, and construction-never-reached
proof (fake `Agent` count == 0); a raise-on-first-miss mutant dies on a
two-missing-names case.

### D3 — `paid_tools=None`/empty with a non-empty name profile: `ValueError`

**Recommend:** fail fast through the same D2 path (empty inventory ⇒
every name unresolved, all listed) — silently omitting paid tools would
build an agent claiming profile `all` while lacking its tools, corrupting
the benchmark factor invisibly. *Rejected:* silent omit (today's effective
behavior under empty profiles). `public_only` + `paid_tools=None` keeps
working exactly as today (tools = free trio). Consequences in §5.

### D4 — Non-string profile entries: passthrough-as-is

**Recommend:** a non-string profile entry passes through unchanged, in
profile position. Post-PR13 production data is strings, but the callable
list shape is the live pre-PR13 contract (`profiles.py` docstring today:
"list of tool callables"; the `:1507` mirror's sentinel entry) and strands
accepts non-string tool specs — only strings take the module-path path,
so resolving strings + passing the rest restores the invariant with one
`isinstance` branch, killed by the hit/passthrough test pair.
*Rejected alternative:* reject non-strings with `ValueError`. Rejected:
same branch cost, but breaks the exercised callable-list shape, forces
extra mirror churn, and enforces a tolerance the shared `dict[str, list]`
typing never promised. Coherent restatements under passthrough: §4 M1–M4.

### D5 — API surface unchanged; private helper; indexing pins

**Recommend:** keep `build_agent(ledger, model, profile, state,
paid_tools)` signature and defaults byte-stable (the `turn_runner` kwargs
contract is hardening-pinned, Plan 24 §11). Resolution is a private helper
in `agent.py`, e.g. `_resolve_profile_tools(profile, paid_tools) -> list`,
called before `Agent(...)`; update the `build_agent` docstring
(`agent.py:32–33` "lists stay empty" goes stale) in the same file. Pins:
**duplicate names in `paid_tools`: first wins**; entries without a string
`__name__` are skipped while indexing (never appended, never an error on
their own — a needed-but-absent name raises via D2); raw strings inside
`paid_tools` are not indexed; unknown profile name still raises `KeyError`
from the `PROFILES` lookup, unchanged.

```
entries = PROFILES[profile]
index: first entry per string __name__ over (paid_tools or [])
per entry: non-string -> passthrough | string in index -> callable
           | else collect missing
missing non-empty -> ValueError (D2) | else resolved list in profile order
tools = [free trio, *resolved]
```

### D6 — Zero Gherkin delta

Profile names are Plan 26 / ACC-051 territory (`features/006:152`).
This slice changes no frozen text and binds no new ACC: ACC-051 asserts
`PROFILES` data (PR #13's slice, untouched here) and ACC-005's
`public_only` leg is unchanged because `[]` resolves to nothing (tools =
free trio, as today). Resolution mechanics and D2 error text are internal
composition contract, pinned by package tests. *Rejected optional
delta:* freezing fail-fast wording into ACC text — widens the frozen
suite for an unfrozen mechanism.

## 3. Scope guards (verbatim)

- **Allowed:** `apps/buyer-api/src/buyer_api/agent.py`,
  `apps/buyer-api/tests/test_agent.py`,
  `tests/test_buyer_hardening.py` (owned hunks only),
  `docs/plans/28*`.
- **Read-only:** `paid.py`, `tools.py` `PaidTools` registry,
  `turn_runner.py`, shared `profiles.py` contents (PR #13 owns; do NOT
  populate here), `benchmarks/**`.
- **Forbidden:** `features/**` text, seller/sim-data/oracle, root configs
  (`pyproject.toml`/`uv.lock`), `scripts/gates/**`.
- Offline only: no network, live LLM, KMS, or seller call in any test.

## 4. Test plan (exit criteria)

Direct logic, no PR #13 needed: monkeypatched `PROFILES` entries
(precedent `:1513`) × fake paid callables with correct `__name__`s, fake
`strands.Agent` capturing kwargs; one leg uses real bound
`PaidTools(...).aggregator_coupons` identity to pin `__name__` indexing
against the live registry shape.

| Case | Setup | Expect |
|---|---|---|
| Hit + order | profile `["shipping_quotes", "aggregator_coupons"]`, inventory reversed | trio + `[fake_shipping, fake_agg]` (profile order, not inventory order); no `str` in tools |
| Subset governs | `plus_shipping` names, inventory = all three fakes | trio + `[fake_shipping]` only (extras dropped) |
| `public_only` + full inventory / + `None` | empty names | trio only, no error (today's behavior byte-stable) |
| Unknown name | profile names `nope_tool`, inventory lacks it | `ValueError` substrings + quoted profile; fake-`Agent` instances == 0 |
| Two missing | profile names two absent tools | message lists **both**, profile order; one exact-message equality |
| `None`/empty inventory + names | `paid_tools=None`, then `[]` | same `ValueError` listing all names; construction count 0 |
| Duplicate inventory names | two fakes, same `__name__` | first identity in tools, second absent |
| Unnamed entries | `object()` in inventory; needed name absent → error; + `public_only` → dropped, trio only | per D5 |
| String in inventory | `paid_tools=["shipping_quotes"]`, profile names it | `ValueError` unresolved (strings never indexed) |
| Non-string entry (D4) | profile `[sentinel_object, "shipping_quotes"]` | `[sentinel_object, fake_shipping]` identities in position |

Real-strands leg (construction only): profile `all` with monkeypatched
names + injected fakes + the probed fake-model pattern, and `public_only`
unchanged. No repo precedent exists for real-`Agent` construction in
tests (all current construction tests monkeypatch `strands.Agent` —
grep-verified); the coder probes strands in scratch first (ADR 0005
probe method: ephemeral, no repo files) and records the offline
construction-only pattern + observable outcome in the handoff. No
invocation, no network/LLM call.

Restated mirrors (exact expectations; everything not listed unchanged):

- **M1** `tests/test_buyer_hardening.py:1507–1536`
  (`test_build_agent_wiring_via_fake_agent`): `custom_profile` :=
  `[sentinel_profile_tool, "shipping_quotes"]`; `paid_tools` :=
  `[fake_shipping (``__name__=="shipping_quotes"``), sentinel_paid_a,
  sentinel_paid_b]` (A/B stay bare `object()` — unnamed extras, dropped).
  Expect `tools == [get_checkout_context, commit_order,
  clear_product_lock, sentinel_profile_tool, fake_shipping]`;
  model/prompt/state/hooks asserts unchanged.
- **M2** `:1539–1553` (`test_build_agent_model_state_and_paid_defaults`):
  leg 1 gains explicit `profile="public_only"` (model/state asserts
  unchanged). Leg 2 restated: monkeypatch `PROFILES["all"]` := the three
  PR #13 names, pass three named fakes; expect trio + the three fake
  identities, no strings; `state={}` fallback asserts unchanged. New
  leg 3: `profile="public_only"`, `paid_tools=None` ⇒ trio only.
  **This supersedes PR #13's raw-string restatement at the same site.**
- **M3** `:3874–3889` state-identity leg: both real-`build_agent` calls
  gain explicit `profile="public_only"` (merge-proofing; identical
  behavior today since `public_only == []`); identity/fallback asserts
  unchanged.
- **M4** `apps/buyer-api/tests/test_agent.py:277–306`: `sentinel_paid`
  `object()` replaced by a named fake function; monkeypatch
  `PROFILES["all"] := ["aggregator_coupons"]` matching its `__name__`;
  exact `tools == [trio…, fake]` (was membership) + no-`str` assert;
  model/prompt/hooks/state and PROFILES-immutability snapshot unchanged.
- Untouched: `StrandsTurnRunner` mirrors (`:3550+`) and
  `apps/buyer-api/tests/test_turn_runner.py` — fake `agent_factory`
  pins kwargs forwarding only (`paid_tools == []` forwarded), which D1
  does not change.

Mutation (buyer_api in mutmut scope): every helper branch needs a killing
test — hit (incl. reversed-inventory order), single miss, multi-miss
message completeness, `None` inventory, empty inventory, named extras
dropped, unnamed skip, string-in-inventory skip, non-string passthrough,
duplicate-first-wins, trio-prefix order. CRAP < 10 on touched functions;
the gauntlet_hardender owns the repo-wide clean-cache `0/0` run.

## 5. Integration note

Merge order: **this slice → `main` first, then PR #13 rebases** (Plan 26
§3/§10 gate). Expected conflict confined to M2: PR #13 expects
`[trio, "aggregator_coupons", …]` raw strings; this slice expects bound
fake identities — **this spec wins** (no raw strings ever reach `Agent`);
coordinator-owned (report, don't force). M1–M4 are monkeypatch-based, so
they pass pre- and post-PR13. Post-merge, intended fail-fast (D3):
`benchmarks/run.py:89` (no `paid_tools`) raises on non-empty profiles —
injecting `PaidTools` there is PR #13 follow-up territory; a default
`StrandsTurnRunner` (profile `all`, no factory) likewise raises until
composition injects the inventory or selects `public_only`;
`turn_runner.py:116–119` docstring needs a follow-up edit (read-only
here). This slice's diff shows no `profiles.py` data change.

## 6. Handoff (principal collects; coder starts only after D1–D6 freeze)

```
goal: slice/buyer-profile-resolution (Plan 28, D1-D6 as gated)
acceptance: none newly bound; ACC-005 public_only leg non-regression;
  ACC-051 data untouched (read-only, PR #13 owns)
diff: <stat + paths; allowed scope only per §3>
gates: <verbatim scoped pytest/mutation output; builder probe record>
loops: <n>/<cause>    pending: <text>
risks: <text>
```

## 7. Human gate record (2026-12-11, via `question` tool, principal)

- **D1 — extras:** profile governs, extras dropped. `paid_tools` is the
  inventory; tools = free trio + profile-resolved callables in profile
  order. Rejected: blanket-append.
- **D2 — unknown name:** one `ValueError` listing all unresolved names
  (profile order, `", "`-joined), raised before `Agent` construction.
- **D3 — missing inventory:** `paid_tools=None`/empty + non-empty name
  profile fails fast via D2. Rejected: silent omit. `public_only` + `None`
  unchanged.
- **D4 — non-string entries:** passthrough-as-is in profile position.
  Rejected: reject-with-ValueError.
- **D5 — API surface:** signature-stable; private resolver helper;
  duplicate names first-wins; no-string-`__name__` entries skipped while
  indexing; strings inside `paid_tools` never indexed; unknown profile
  still `KeyError`.
- **D6 — Gherkin:** zero delta.

Loop ledger so far: specifier 1/step-cap (delivered complete on resume —
spec file verified by principal); no cause looped twice.

## 8. Exit record (2026-12-11, gauntlet complete; delivery by PR)

Sequence: specifier → human gate (§7) → coder → cleaner → architect →
hardender → qa (clean context, diff + raw gates only) → PASS first-pass.
Loops per cause: specifier 1/step-cap (closed on delivery); coder
1/step-cap (closed on resume; TDD red 15 → green 296 scoped); cleaner
1/step-cap (closed on resume; format-only delta on agent.py/test_agent.py,
CRAP 9.00 no-split per Plan 24 Phase 0 precedent); architect PASS 0
(deps 4 KEPT, `git diff -- packages/` empty); hardender 1 round
(clean-cache run 1: 6 survivors, all `_resolve_profile_tools`, killed by
9 additions-only root mirrors → run 2 clean); qa PASS 0 (independent
offline probes incl. raw-string negative control). No cause exceeded
1 loop-back; no threshold renegotiated.

Principal aggregate gates (`./scripts/gates/check.sh`, `mutants/` cache
removed first; `origin/main` re-fetched @ `a032619`, unchanged — no merge
needed):

```
1304 passed, 14 skipped, 1 xfailed        (test gate: PASS)
Found 28 errors.                          (lint gate: FAIL — unchanged pre-existing count, outside slice scope)
functions checked: 219; at/over CRAP 10: 4 (complexity gate: FAIL — same 4 benchmarks/ functions only)
Analyzed 43 files, 97 dependencies.       (deps gate: PASS)
Contracts: 4 kept, 0 broken.
Found 3 clones.                           (duplication gate: PASS)
2260/2260 killed                          (mutation gate: PASS)
mutation gate: survived=0 unchecked=0 (detail: scripts/gates/artifacts/mutation.txt)
===== gate summary =====
PASS test
FAIL lint (exit 1)
FAIL complexity (exit 1)
PASS deps
PASS duplication
PASS mutation
```

Lint/complexity FAILs are byte-identical in kind/count to the Plan 24 §11
baseline (28 errors; 4 benchmarks/ functions) — aggregate exit nonzero
exactly as at baseline; this slice adds zero findings (scoped ruff on the
3 touched files stays at its 9-error pre-existing baseline, none in hunks).

Diff: `apps/buyer-api/src/buyer_api/agent.py` (+47: `_resolve_profile_tools`
+ rewired `build_agent`, signature byte-stable),
`apps/buyer-api/tests/test_agent.py` (+322: M4 restated + §4 legs + real-
strands construction leg), `tests/test_buyer_hardening.py` (+304: M1–M3
restated + 9 hardender root mirrors), `docs/plans/28*` (this spec).

Residual (documented, out of slice): `_resolve_profile_tools` CRAP 9.00
passes only while coverage stays high (100% scoped; full-suite coverage
is the standing arbiter); post-merge intended fail-fast at
`benchmarks/run.py:89` and default `StrandsTurnRunner` until composition
injects the inventory (PR #13 follow-up); `turn_runner.py:116–119`
docstring follow-up edit (read-only here); PR #13 rebase conflict confined
to the M2 mirror hunk — this spec wins (bound identities, never raw
strings), coordinator-owned per §5.
