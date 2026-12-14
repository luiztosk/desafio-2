# 75 — Mutation testing for presentation: distilled slide notes

> **Status: presentation notes, 2026-12-14.** Condensed bullet points
> intended for slides, each followed by the speaker text that explains
> it and pointers to the evidence. Numbers are recorded gate/PR/session
> figures (same sourcing rule as Plan 74); derived arithmetic is labelled
> "≈" and computed from those figures. Companion docs:
> `docs/plans/74-mutation-metrics.md` (metrics + worked examples, incl.
> §3.2 in PR #109), ADR 0005 (`docs/adr/0005-locked-agent-directives.md`),
> Plan 41 §4 (blind spot), Plan 65 §4 (carry-forward caveats).

## Slide 1 — Coverage says tests ran. Mutation says tests noticed.

**On slide:**

- mutmut rewrites one operator/constant/default at a time and re-runs the tests
- Surviving mutant = a test that ran the line but asserted nothing about it
- Our gate is binary: `survived=0 unchecked=0` — no score negotiation
- 100% coverage coexisted with 25 surviving mutants in the payment signer

**Say:** "Coverage answers *did the test execute this line?* Mutation
testing answers the harder question: *would the test notice if this line
were wrong?* Flip `>` to `>=`, `==` to `!=`, a bound, a constant — if the
suite stays green, the assertion wasn't pinning the behavior. In our KMS
signer, coverage was complete while the payer comparison could be
inverted (`==`→`!=`) with every collected test still passing. That is
the gap mutation testing closes, and why we gate on it instead of
watching a coverage percentage."

**Evidence:** Plan 74 §3.2/PR #109 (signer), Plan 61 §12; ADR 0005 item 2.

## Slide 1b — Anatomy of one mutation test (the vocabulary, with mutant `_18`)

**On slide:**

- Mutation point/site: the one AST/CST node mutmut rewrites (`>`→`>=`, `//`→`/`, `1`→`2`, a string→`None`)
- Mutant: the whole function copied with exactly that one rewrite applied
- Mutant id (`x__signature_from_der__mutmut_18`): sequential per function, in mutmut's visitor creation order — gaps in a survivor list are mutants already killed
- Status per mutant: killed / survived / no tests / timeout
- Pinning a survivor: write the assertion that distinguishes mutant behavior, then re-run

**Say:** "Four words carry the whole technique. A *mutation point* —
the literature also says *mutation site*; both names are correct — is
the single syntax node mutmut rewrites. A *mutant* is a copy of the
function with exactly that one change. mutmut builds these by walking
the function's concrete syntax tree and, at each node, applying its
catalogue of rewrites — operator swaps, constant tweaks, string
replacements, argument deletions — numbering them in creation order,
which is roughly source order, parents before children. You can read
that order in the ids: `_17`, `_18`, `_19` cluster on one line, `_39`
and `_40` on a line far below it, `_44` to `_49` on the final error
message. And the gaps in a survivor list — say `_4, _6–_19, _27…` with
no `_5` or `_20` — are mutants that already died; only survivors get
listed. Each mutant then gets a status from one test run: *killed*
(a test failed under it — good), *survived* (all tests passed — a blind
assertion), *no tests* (nothing collected reached it), or *timeout*.
'Pinning a survivor' means writing the assertion that observes the
difference, in the root-collected suite, and re-running to watch that
mutant die."

**Worked anatomy — mutant `_18` (the most instructive in the signer):**

```python
# mutation point: signer.py:377, inside _signature_from_der
    if s > _SECP256K1_N // 2:        # low-s normalisation threshold
        s = _SECP256K1_N - s
```

```diff
-    if s > _SECP256K1_N // 2:
+    if s > _SECP256K1_N / 2:         # _mutmut_18: floor-divide → float divide
```

**Say (anatomy):** "`_18` swaps integer floor-division for float
division. `n` is just below 2²⁵⁶, so `n / 2` rounds to exactly 2²⁵⁵
as a float — a *different threshold* than `n // 2`, but only at one
input in 2⁵³-ish: `s = n//2 + 1` sits below the float threshold, so
the mutant wrongly keeps a high-s signature that the original flips
to low-s. No random signing run finds that input; the pin had to
construct a genuine signature algebraically at exactly that `s`
(`tests/test_buyer_hardening.py:701-741`). One character changed in
the source (`//`→`/`), one integer of difference at exactly one
input, one targeted test — that is a mutation test end to end.
Mechanically, mutmut replaces the original function with a trampoline
that dispatches to the selected mutant variant per run, which is why
a survivor's diff is always read with `mutmut show <id>` before
writing its pin."

**Evidence:** `signer.py:375-388`;
`tests/test_buyer_hardening.py:701-741` (helper + threshold pin);
mutmut 3.10 source `mutation/file_mutation.py` (`MutationVisitor`
walk + `enumerate` naming at line 716); Plan 61 §12 kill table
(session `ses_d8aef48e6ffeu34ZevNzMvYsf0`).

## Slide 2 — Where we run it: all Python business logic, nothing else

**On slide:**

- Scope: 4 packages — shared ledger/oracle, sim-data, seller (x402 gate), buyer (signer/chat/stores)
- Today: 32 Python files, ≈8.2k LOC → ≈3,944 mutants (≈123 per file)
- Excluded on purpose: benchmarks, web/TS, infra — pins or manual mutants there
- Blind spot we engineer around: mutmut collects root `tests/` only → root `*_hardening.py` mirrors are mandatory

**Say:** "We do not mutate the whole repository, and we do not hand-pick
a few critical functions either. The gate's scope is exactly the Python
foundation packages — which happen to *be* the critical business logic:
the ledger where money moves, the pricing oracle, the seller's payment
gate, and the buyer's signer and stores. Everything else — benchmarks,
the web UI, infrastructure-as-code — is deliberately out of mutmut's
scope; benchmarks get semantic truth-table pins, TypeScript gets manual
mutants on synth pins. And one collection blind spot shapes our test
layout: mutmut's runner only executes root `tests/`, so package tests
alone cannot kill mutants. That's why we maintain ten
`*_hardening.py` mirror files — 845 test functions — whose only job is
to be the suite mutmut actually runs."

**Evidence:** `pyproject.toml` `[tool.mutmut]` (lines 73–80); Plan 41 §4;
Plan 74 §1 (estate counts), §4.1–4.2.

## Slide 3 — When we run it: scoped while building, full before merge, never in CI

**On slide:**

- During a slice: scoped runs on touched functions — seconds
- At the hardender gate: kill every survivor with tests only, then re-run
- Before QA: principal runs the full clean-cache local gate (minutes)
- Hosted CI: lint + tests + web build only — mutation deliberately excluded as slow

**Say:** "Timing is a deliberate design decision, not an accident. A full
run costs minutes, so we pay it exactly twice per slice and in the
cheapest place: scoped mutmut on just the changed functions while
iterating — that is seconds — and one full clean-cache gate locally
before QA. Hosted CI never runs it: the workflow header says so
explicitly, because CI minutes on every push would buy the same signal
much more expensively. The local aggregate, `./scripts/gates/check.sh`,
remains the merge truth; CI is the fast smoke layer. If this codebase
were ten times larger, the full run would stop fitting that pattern —
that's the growth limit to watch."

**Evidence:** `.github/workflows/ci.yml:2-4`; `scripts/gates/mutation.sh`;
Plan 74 §4.5 (stats-abort fallback to scoped/manual runs).

## Slide 4 — The economics: ≈22 mutants/second, ≈3 minutes full, 900s cap

**On slide:**

- Recorded throughput: 22.39 mutations/sec (3,067 mutants) — 22.50/s in a second run
- Full scope today: ≈3,944 mutants ÷ 22.4/s ≈ 176s of mutant execution + stats overhead
- Hard cap in the gate script: 900s (`MUTATION_TIMEOUT_SECONDS`)
- Scoped single-mutant proof run: ~6s including stats regeneration

**Say:** "Here is the cost curve in one division. At the recorded
throughput of about twenty-two mutants per second, our current
three-thousand-nine-hundred mutants are roughly three minutes of
execution, inside a fifteen-minute hard cap — comfortable headroom, and
the reason a whole-scope gate is feasible *here* and would not be in a
large legacy codebase, exactly as the literature warns. The scoped runs
change the economics completely: proving one mutant dead took about six
seconds including regenerating statistics. So the workflow spends
seconds in the inner loop and minutes once per slice — incremental
where it matters, exhaustive where it's affordable."

**Evidence:** session `ses_d8e406f87ffehGHKVc5XR1gcN8` (22.39/s at
3,067); Plan 56 session `ses_d922dc67fffeRSP9rF0zt0MiDV` (22.50/s);
`scripts/gates/mutation.sh:5,10` (900s); byteorder targeted run in
Plan 74 §3 (6,351ms). Arithmetic labelled ≈ is derived here.

## Slide 5 — The loop: survivor → tests-only pins → re-run → (equivalent?) → refactor → re-trigger

**On slide:**

- Hardender owns mutation; may edit tests only, never production, never weaken
- Kill path: pin the observable difference → scoped re-run → full gate
- Equivalent mutant: prove it → coder refactors structure → **hardender re-runs to verify**
- Max 2 loops per cause, then escalate to a human with raw gate output
- Evidence runs always delete the `mutants/` cache first (stale-status trap)

**Say:** "The re-trigger is the part people skip, so we made it a rule.
When a survivor is killed, the hardender re-runs mutation — PASS comes
from the re-run, never from the change description. When a survivor is
a provable equivalent — behavior genuinely indistinguishable — it loops
to the coder for a behavior-identical refactor that removes the hiding
place, and then the hardender re-runs scoped mutation on the
restructured code to prove the mutant class is gone: the signer went to
59 of 59 killed that way, and the trace backend's `main` scope to 405
killed. Two loops maximum per cause; a third failure escalates to a
human with the raw gate output attached. And because mutmut 3.10 reuses
stale per-mutant status on unchanged hashes, evidence runs delete the
cache first — a PASS quoted without a clean-cache note is treated as
unverified."

**Evidence:** Plan 15 role protocol; Plan 20 §6–7 (ledger bounce →
refactor → 764/764); Plan 61 §12 (signer `_27` loop → 59/59); Plan 59
session `ses_d8e4b539affetf5ECnwnPBxFuM` (loop-1 verification, 405
killed); Plan 74 §4.4, §4.6.

## Slide 6 — What it caught (headline numbers)

**On slide:**

- Ledger: 110 unchecked mutants → 75 tests → 0/0 (repo 764/764)
- Mutant surface: 764 → 3,944 recorded kills in three days of slices
- Biggest single hauls: session store 51 survived + 256 unchecked; seller-Dynamo 70 + 120; S3 41 survivors in one collectable run
- Signer: inverting the payer compare would mint proofs for the wrong key — no collected test noticed (Plan 74 §3.2)

**Say:** "Three numbers carry the story. First, the ledger started with
a hundred and ten mutants no collected test even reached; seventy-five
tests later the gate was green — and the five that remained turned out
to be provably equivalent, which escalated to a human decision and a
structural refactor rather than a test contortion. Second, the surface
we now hold at zero survivors grew five-fold, 764 mutants to nearly
four thousand, without a single threshold being renegotiated. Third,
the signer case: one inverted comparison in the only code path that
creates payment authorization, invisible to every test the gate ran.
That is what 'mutation testing strengthened our tests' concretely
means here — hundreds of named survivors, each with a written
disposition."

**Evidence:** Plan 74 §1 (26-episode table), §2 (trend), §3.2 (signer).

## Slide 6b — The castle wall: 49 mutants, 7 gates, 1 survivor (`_signature_from_der`)

**On slide:**

- Left: 49 mutants generated for one function · Right: the inner castle
- New test functions are castle gates — each mutant dies at exactly one gate
- Before hardening: 25 mutants reached the inner castle · After: 1 (proven equivalent `_27`), then refactor removes the passage → 59/59

```
BEFORE hardening (gate-collected suite)          AFTER hardening (7 pin functions added)
                                                       
49 mutants ─┬─ 24 die at outer wall ──────────►  49 mutants ─┬─ Outer wall (pre-existing) ──── 24
            │   (pre-existing root pins)                   ├─ Gate: garbage-DER exact msg ──── 1  (_4)
            │   (pre-existing root pins)                   ├─ Gate: single-bound range ─────── 7  (_6,_9,_12,_13–_16)
            └─ 25 reach INNER CASTLE ───────►              ├─ Gate: inclusive bounds ───────── 4  (_7,_8,_10,_11)
                 _4 _6–_19 _27 _29 _39 _40 _44–_49        ├─ Gate: low-s threshold ────────── 3  (_17,_18,_19)
                                                            ├─ Gate: wrong-key / payer ──────── 7  (_29,_44–_49)
                                                            ├─ Gate: recovery loop v∈{27,28} ─ 2  (_39,_40)
                                                            └─ INNER CASTLE: _27 equivalent ── 1  → refactor → 0 reach
```

| Castle gate (pin function) | Mutants killed there | Test (clickable) |
|---|---|---|
| Garbage-DER exact message | `_4` | [`test_signature_garbage_der_error_message_and_no_header`](../../tests/test_buyer_hardening.py#L597) |
| Single-bound out-of-range (r/s = 0 or n, exact message) | `_6, _9, _12, _13–_16` (7) | [`test_signature_rs_single_bound_out_of_range_exact_message`](../../tests/test_buyer_hardening.py#L611) |
| Inclusive bounds (1 and n−1 pass range, fail payer) | `_7, _8, _10, _11` (4) | [`test_signature_rs_inclusive_bounds_pass_range_then_payer_mismatch`](../../tests/test_buyer_hardening.py#L629) |
| Low-s threshold at `n//2` | `_17, _18, _19` (3) | [`test_signature_low_s_threshold_at_half_n`](../../tests/test_buyer_hardening.py#L735) |
| Wrong-key payer compare + exact message | `_29, _44–_49` (7) | [`test_signature_wrong_key_exact_payer_message_and_no_header`](../../tests/test_buyer_hardening.py#L645) |
| Recovery every build (v, low-s, ecrecover) | `_39, _40` (2) | [`test_signature_recovers_to_payer_every_build_low_s_both_v`](../../tests/test_buyer_hardening.py#L665) |
| Inner castle (survivor) | `_27` equivalent — looped to coder refactor | scoped re-run after restructure: 59/59 killed |

Optional Sankey rendering of the same flows (renderers without sankey
support should use the ASCII wall above — it is the canonical version;
links live in the table, since Sankey nodes are not reliably clickable):

```mermaid
sankey-beta
Mutants49,OuterWallPreExisting,24
Mutants49,GarbageGate,1
Mutants49,SingleBoundGate,7
Mutants49,InclusiveGate,4
Mutants49,ThresholdGate,3
Mutants49,WrongKeyGate,7
Mutants49,RecoveryGate,2
Mutants49,InnerCastle,1
```

**Say (condensation):** "Raw mutation output is unusable at presentation
scale — thousands of numbered mutants. We condense it in four steps.
First, scope: one function, 49 mutants. Second, read each survivor's
diff with `mutmut show` and group by *observable family* — range
bounds, error messages, the payer comparison, the `v` byte, the low-s
threshold. Third, write one pin per family, not per mutant: a
four-case parametrized range test kills seven mutants; a sixty-build
recovery loop kills the `v` mutants and re-proves the payer compare on
every build. Fourth, re-run scoped and watch the gates close: twenty-five
survivors compressed into six gates plus one equivalent that reached
the castle — and that last one wasn't killed by a test at all, but by
a refactor that removed its hiding place, after which the re-trigger
run showed zero reaching the castle. Before hardening, imagine the
same wall with only the outer ring: twenty-five mutants strolling
into the keep, including inverting the payer check. The diagram is
the whole method in one picture: mutants stream in from the left,
tests are gates on the wall, and the only acceptable count on the
right is zero — or a written proof of why the one that got in
cannot hurt anyone."

**Evidence:** Plan 61 §12 kill table (session
`ses_d8aef48e6ffeu34ZevNzMvYsf0`): survivors `_4, _6–_19, _27, _29,
_39, _40, _44–_49` (25 of 49), per-mutant killing tests as tabulated
above (primary attribution; some pins reinforce others, e.g. the
recovery loop also exercises the payer compare); scoped 59/59 after
the `_27` restructure loop (PR #91). Counts cross-foot: gates
1+7+4+3+7+2 = 24 kills + 1 castle survivor = 25; +24 pre-existing
kills = 49 generated. Honest imperfection: before-state attribution
of the 24 outer-wall kills to specific pre-existing tests is not in
the record — only the 24/49 totals are.

## Slide 7 — Honest limits (say these before the audience finds them)

**On slide:**

- Root-`tests/`-only collection → mirrors are load-bearing, not duplication
- Nested endpoint closures generate no mutants in this mutmut version (admin gate included)
- Timeout mutants don't fail the gate — "0/0" ≠ "every mutant died"
- Equivalent mutants recur; one AST pin guards intent, not behavior (byteorder case)
- String/log-line mutants are accepted noise inside critical packages

**Say:** "Four limits, stated plainly. The runner only sees root tests,
so the mirror files are structural, not copy-paste waste. This mutmut
version does not generate mutants inside nested endpoint functions —
we learned that from the trace backend, whose admin gate therefore has
behavioral pins but no mutant evidence, and we say so rather than
claiming coverage we don't have. Timeout mutants sit outside the gate's
pass/fail greps. And equivalent mutants — changes with no observable
effect, like removing a library-default argument — get a written
disposition; the one place we killed such a mutant with an AST source
pin, we disclose that it guards explicitness of a frozen formula, not
behavior. A gate whose limits are documented is one you can trust
inside those limits."

**Evidence:** Plan 74 §4.1–4.4, §3 reframe; Plan 59 session
`ses_d8e4b539affetf5ECnwnPBxFuM` (nested closures unmutated);
`scripts/gates/mutation.sh:14-17` (survived/unchecked greps only).

## Slide 8 — Why this shape (external reading agrees, with one local twist)

**On slide:**

- Literature: mutation testing pays on critical logic + refactoring; full-repo-per-commit is slow/noisy
- Our data agrees — and adds the collection blind spot as the dominant real-world cost
- Local twist: small, critical scope (≈31 files) makes a strict whole-scope local gate affordable
- If scope grows 10×: switch full gate to changed-files + scheduled full run

**Say:** "The external material on mutation testing — Stack Overflow
practitioners, Uncle Bob's mutation-testing argument, the negated
experience reports — converges on the same advice we arrived at
independently: target critical business logic and refactors, expect
equivalent-mutant noise, and don't run the whole repo every commit.
Our twist is scale: thirty-two files and four thousand mutants make a
strict zero-survivor gate affordable locally at about three minutes,
so we keep the strict version and pay for it outside CI. The honest
forward note is the growth condition — at ten times the scope,
twenty-two mutants a second becomes half an hour, and the right move
is the literature's: changed-scope runs in the loop, full runs on a
schedule."

**Evidence:** human-supplied reading list (references below); Plan 74
§4; throughput arithmetic on Slide 4.

## References

- This project: `docs/plans/74-mutation-metrics.md` (per-slice metrics,
  trend, both worked examples — §3.2 via PR #109),
  `docs/adr/0005-locked-agent-directives.md` items 2–4,
  `docs/plans/41-wrap-up-status.md` §4, `docs/plans/65-overnight-wrapup-2026-12-14.md` §4,
  `scripts/gates/mutation.sh`, `.github/workflows/ci.yml`.
- Sessions cited: `ses_d8e406f87ffehGHKVc5XR1gcN8` (22.39 mut/s),
  `ses_d922dc67fffeRSP9rF0zt0MiDV` (22.50 mut/s),
  `ses_d8aef48e6ffeu34ZevNzMvYsf0` (signer kill table),
  `ses_d8e4b539affetf5ECnwnPBxFuM` (trace nested-closure finding,
  loop-1 re-verification).
- Human-supplied external reading (2026-12-14): Stack Overflow,
  "Is mutation testing useful in practice?" (question 242650);
  Uncle Bob, "MutationTesting" (blog.cleancoder.com, 2016);
  arXiv:2103.07189; Richard Seidl mutation-testing podcast/page;
  Medium/nexocode, "Mutation testing — too good to be true?";
  r/PHP discussion on mutation testing. Used for Slide 8 framing only;
  no claim in Slides 1–7 depends on them.
