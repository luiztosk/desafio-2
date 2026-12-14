# 74 — Mutation-testing metrics: how mutmut hardened our tests (presentation)

> **Status: research-only record, 2026-12-14.** No mutmut was run for this
> doc and no code was changed. Every number below is a recorded gate/PR
> figure from `docs/plans/*.md`, merged PR bodies (#1–#105 sampled via
> `gh`), or session transcripts (`kilo_local_recall`, session ids cited).
> Authority: ADR 0005 items 2–4 (pinned deterministic gates are the only
> truth; model-written tests must kill mutants; author ≠ reviewer).
> Gate mechanics: `scripts/gates/mutation.sh` runs `mutmut run` over the
> four foundation packages in root `pyproject.toml [tool.mutmut]`
> (`shared_python`, `sim_data`, `seller_api`, `buyer_api`) with runner
> `python -m pytest -q`, then fails iff `survived > 0` (`: survived`) or
> `unchecked > 0` (`: no tests`).

## 0. The 30-second version (say this first)

> "Coverage tells you a line *ran*. Mutation testing tells you a test
> would *notice if the line were wrong*. We pin mutmut 3.10 as a gate:
> it rewrites operators, constants, and defaults one at a time and
> re-runs the suite — a mutant that still passes is a test that wasn't
> actually asserting anything. Across the project those survivors were
> the hardender role's worklist: **hundreds of surviving or unchecked
> mutants found and killed slice by slice, ending merged slices
> at `survived=0 unchecked=0` (one documented human-accepted
> exception, PR #6's two equivalents, retired by the next slice),
> while the mutant surface itself grew
> from 764 to 3,944 recorded kills.** §3 shows the loop on a single
> line of code, including an equivalent mutant no behavioral test
> *can* kill — and §3.2 is the headline case: a surviving mutant in
> the payment signer where inverting one comparison would have
> minted payment proofs for the wrong key, with no gate-collected
> test noticing."

## 1. Headline metrics by slice (found → killed → remaining)

Each row is one documented hardening episode. "Tests added" is the
count recorded at the time (root-mirror pins unless stated); rows
without a recorded count mean the source record gives none — not zero.

| # | Slice (source) | Found (survived / unchecked) | Hardening move | Remaining |
|---|---|---|---|---|
| 1 | Oracle category branch, Plan 17 §11 (4.2b) | 9 survived | +14 tests in `tests/test_oracle_hardening.py` | 0 in scope |
| 2 | Seller resources/gate, Plan 18 §10 (4.3b) | 28 survived (round 1) | root mirror `test_seller_hardening.py` created (131 tests) | seller 0/0 (799 mutants repo-wide at that point) |
| 3 | **Ledger, Plan 20 §6–7 / PR #1** | **110 unchecked** (0 survived — no tests reached them) | 75 tests in `test_ledger_hardening.py` killed 105; 5 proved equivalent → human chose behavior-identical refactor (direct indexing) that retired them structurally | **0/0; repo 764/764** |
| 4 | Buyer core, Plan 23 §10 (4.4a) | 119 → 5 survived | root mirror `test_buyer_hardening.py` (169 tests); rounds 1–3 | 2 proved-equivalent (accepted at the time, row 5) |
| 5 | Buyer equivalents retired, Plan 24 §0 / PR #15 | 2 survived of 1,739 mutants | behavior-identical refactor: single `_dict_json_body` normalization point; lambda replaced by explicit per-branch reads (+1 buyer test + mirror pins) | **0/0; 1,766/1,766** |
| 6 | Buyer chat front door, Plan 24 §10–11 (4.4c-a/b) | 1 survivor, then 4 survivors (explicit-default equivalents) | root-mirror chat/runner sections (58 tests, then +34); redundant kwargs removed by coder on loop-back | **0/0; 1,963/1,963 → 2,023/2,023** |
| 7 | Profile-name resolution, Plan 28 §8 / PR #16 | 6 survived, all in `_resolve_profile_tools` | 9 additions-only root mirrors | **0/0; 2,260/2,260** |
| 8 | Dynamo ledger consumption, Plan 32 §12 / PR #22 | 0 survived to kill (52 mutants across the two new helpers were actually generated and died) | — (coder's tests already killed them; hardender verified, 0 loops) | **0/0; 2,313/2,313** |
| 9 | Seller Dynamo reads, Plan 34 / PR #26 | **70 survived + 120 unchecked** in `seller_api` | root mirror `test_dynamo_catalog_hardening.py` (mutmut collects only root `tests/` — session `ses_d9878ecd8ffeHLtU4cYFJk1zBd`) | seller 0/0, repo 0/0 |
| 10 | Dynamo dialect fix, Plan 37 / PR #27 | 11 survived (initial run) | test-only kills: exact contention-message pin, OCC kwargs pins, env legs | **0/0; 2,602 killed** |
| 11 | Facilitator wiring, Plan 40 / PR #30 | 9 in-scope survivors | killed by named tests (hardender, test-side) | **0/0; 2,646/2,646** |
| 12 | CDP facilitator select, Plan 42 / PR #34 | 4 string survivors on the partial-env message | exact-text pin in root mirror + seller mirror | **0/0; 2,682/2,682** |
| 13 | Cognito invites, Plan 55-A / PR #54 | equivalent mutant(s) (1 loop-back) | 2-line behavior-preserving `invites.py` restructure looped to coder | **0/0; 3,067/3,067** |
| 14 | Trace backend, Plan 59 §9 / PR #68 | traces + stores survivors; 2 equivalents (`_19/_23` dead kwarg) | mirror/buyer pins (traces 152/152, stores 10/10 killed); dead `dynamo_client=` kwarg removed by coder | `buyer_api.main` 405 killed / 0 survived; repo 0/0, exit 0 |
| 15 | Per-store S1, Plan 60 §S1 / PR #69 | 26 manual mutants (whole-suite run blocked by S2/S3 legs) | 4 hardender tests; oracle at 100% coverage | 0 survivors on touched lines |
| 16 | Per-store S2, Plan 60 §S2 / PR #76 | 8 touched-line mutants (manual; whole-suite abort) | each killed by a named passing test | 0 on touched lines |
| 17 | **Per-store S3, Plan 60 §S3 / PR #80** | **41 survived** on first collectable run (38 pre-existing in S1/S2/PR #78/#79 lines + 3 in S3) | loop 1: 40 killed by root-mirror pins; loop 2: last equivalent killed by AST pin (§3 below) | **0/0** (1 pre-existing timeout mutant uncounted — §4) |
| 18 | Paid-call timeouts, Plan 61 §11 / PR #79 | full run aborted (9 pre-existing failures block stats); M1–M6 spot-checked | 35 buyer tests + 30 root `timeoutmirror` tests; M1–M5 killed *only* by the new tests, M6 already killed | scoped-green; full PASS explicitly **not** claimed |
| 19 | KMS EIP-712 signer, Plan 61 §12 / PR #91 | 25 survivors in `_signature_from_der`; then 1 equivalent (`continue`→`break`, `_27`) | pins through public behavior (exact error strings, r/s bounds, low-s threshold, recovery loop); equivalent retired by coder refactor of recid recovery → **§3.2 worked example 2** | scoped **59/59 killed**; full gate PASS 0/0 |
| 20 | Settings read path, Plan 62 / PR #83 | **16 survived + 12 unchecked** | hardender root-mirror pins (session `ses_d8d958927ffe19cgnCIwlyFIiR`) | **0/0** |
| 21 | KMS payer derivation, Plan 45 §4.4 / PR #88 | 7 proved-equivalent survivors (session `ses_d8b2a344dffen4OqWrPsp5ilL3`) | retired by behavior-identical restructures | mutation PASS 0/0 |
| 22 | Durable session store, Plan 68 S0a / PR #93 | **51 survived + 256 unchecked** | root-mirror pins; 6 equivalents retired by coder micro-simplifications | **0/0** |
| 23 | TaskStore claim layer, Plan 68 S0b / PR #97 | 93 touched-scope survived | root-mirror pins (`test_task_store_hardening.py`); 2 equivalent `deepcopy` mutants retired by construction | **0/0** (2 pre-existing timeouts outside gate counts) |
| 24 | Session persistence reads, Plan 69 / PR #100 | 28 survived (30 pre-cleaner; cleaner deleted code obsoleting 2 — session `ses_d8a98d878ffeXzwopLTJMVMgLl`) | 24 killed by hardender root-mirror pins; 4 proved-equivalent retired by coder micro-simplification | **0/0** |
| 25 | Async S1 endpoints, Plan 63 S1 / PR #104 | 22 survived + 10 unchecked (session `ses_d8a7e39baffeHP7zhxB8cR1hlO`) | hardender pins (1 mutation loop) | **0/0** |
| 26 | Benchmark burndown, Plan 46 / PR #36 | none reachable — `benchmarks/` is outside mutmut scope | coder pins pre-refactor; hardender scope-confirmation | **0/0; 2,682/2,682** unchanged |

> **Speaker note (Table 1):** the pattern to land is *found → named
> disposition → 0*. Every survivor got one of exactly three
> dispositions, never a shrug: (a) a new test pin, (b) a proof of
> equivalence followed by a behavior-identical refactor that removes
> the mutant's hiding place, or (c) — once, in row 4 — a documented
> human acceptance of equivalents, which the very next slice (row 5)
> then retired properly anyway. Note row 3's shape: the gate's first
> ledger failure wasn't survivors, it was 110 *unchecked* mutants —
> code no collected test even touched. And rows 15/16/18: when the
> whole-suite run could not collect stats, the gauntlet fell back to
> manual mutants on touched lines rather than claiming a PASS it
> hadn't earned (row 18 explicitly refuses the claim).

**Counting the hardender's contribution.** 26 documented episodes
above (rows 1–26) each ran the gauntlet_hardender gate; the role
appears in 39 of the plan docs and "survived" tracking in 47
(grep over `docs/plans/*.md` at this commit). The durable artifact
is the root-mirror estate that makes the gate collect those tests:
**10 `tests/*_hardening.py` files, 845 test functions, 20,412 lines**
on the current tree (counted for this doc; functions ≠ cases —
parametrized tests expand to more cases). The largest single
contributions by recorded survivor count: S0a's 307 defects
(51 + 256, row 22), the ledger's 110 unchecked (row 3), S0b's 93
(row 23), seller-Dynamo's 190 (70 + 120, row 9), and S3's 41
(row 17).

## 2. Mutation-score trend (repo-wide recorded totals)

| When (record) | Mutants killed / total | Gate |
|---|---|---|
| Plan 20 §7 / PR #1 (2026-12-11) | 764 / 764 | PASS 0/0 |
| Plan 24 §0 Phase 0 (4.4c start) | 1,739 → 1,766 / 1,766 | FAIL (2) → PASS |
| Plan 24 §10 (4.4c-a) | 1,963 / 1,963 | PASS |
| Plan 24 §11 / PR #15 (4.4c complete) | 2,023 / 2,023 | PASS |
| Plan 28 §8 / PR #16 | 2,260 / 2,260 | PASS |
| Plan 32 §12 / PR #22 | 2,313 / 2,313 | PASS |
| Plan 37 / PR #27 | 2,602 / 2,602 | PASS |
| Plan 40 / PR #30 | 2,646 / 2,646 | PASS |
| Plan 42 / PR #34 and Plan 46 §8 / PR #36 | 2,682 / 2,682 | PASS |
| Plan 47 / PR #37 | 2,883 / 2,883 | PASS (mutation leg) |
| Plan 55-A / PR #54 (also Plan 56 sessions) | 3,067 / 3,067 | PASS |
| Plan 60 §S4 / PR #92 (2026-12-14) | 3,944 mutants, survived=0 unchecked=0 | PASS* |

\* with 2 pre-existing *timeout* mutants that the gate script does
not count (see §4). Later PRs (#83–#105) record `survived=0
unchecked=0` PASS without a mutant total, so the trend line stops
at the last recorded total rather than guessing. (The "2,336"
figure sometimes quoted from Plan 61 §12 is the *test-pass* count —
2,336 passed — not a mutant count; the mutant total for that slice
was not recorded, only `survived=0 unchecked=0`.)

> **Speaker note (Table 2):** read the middle column as "the size of
> the claim the gate makes each time". It grows 764 → 3,944 (about
> 5×) because every slice *adds* production code to the four mutated
> packages and must re-kill the enlarged surface to merge. The
> right-hand column never shows a negotiated threshold: when the
> gate was red (PR #6's `survived=2`, Plan 20's first QA bounce),
> the slice looped back or escalated to the human — merging a red
> mutation gate required an explicit, documented human decision
> (Plan 23 §13), and even then the next slice retired the mutants.

## 3. Worked example: one survivor, end to end (`derive_price_brl`)

The cleanest documented case is also the most instructive, because
its final survivor is *equivalent* — no behavioral test can kill
it — and the record says so out loud. Source: Plan 60 §S3 (PR #80),
hardender sessions `ses_d8dc7670dffee6gvIGu50PTbHR` (loop 1) and
`ses_d8db80485ffeAgzchcaPT052Cr` (loop 2). Snippets verified against
the current tree.

**Honest reframe (added on review — do not oversell this example):**
`"big"` is the Python library default for `int.from_bytes` (and for
`int.to_bytes`), so removing it changes *no observable behavior for
any input* — the critique is correct. This AST pin therefore guards
explicitness/intent in generation-time source, **not** behavioral
coverage: it proves the frozen §2.3 formula is spelled out where a
reader (or a future port) will see it, and nothing more. Present
this case as "how we disposition an equivalent mutant honestly",
never as "mutation testing caught a behavioral bug here" — that
claim belongs to §3.2 below.

**Step 1 — the function** (`packages/sim-data/src/sim_data/price_derivation.py:26`,
generation-time only; Plan 60 §2.3 freezes this formula):

```python
u64 = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
```

**Step 2 — the test that existed** (derivation vectors, still in
`tests/test_per_store_pricing_hardening.py:111-117`): pin the exact
derived price for known inputs, e.g.
`derive_price_brl("china_store", "fone-xyz", 200.00) == 175.14`,
and cross-check the committed catalog literals. These passed before
*and after* the mutant — which is precisely the failure mode
mutation testing exists to expose.

**Step 3 — the surviving mutant** (mutmut's diff, `mutmut show`):

```diff
-u64 = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
+u64 = int.from_bytes(hashlib.sha256(material).digest()[:8])
```

Python's `int.from_bytes` default byteorder **is** `"big"`, so the
mutant is behaviorally identical for every input. Loop 1 killed the
other 40 of S3's 41 survivors with behavioral pins and proved this
one unbeatable behaviorally. Under ADR 0005 the options were:
accept a red gate, edit production code outside the slice's guard,
or pin the thing the frozen spec actually froze — §2.3's formula
spells the extraction *with* explicit `"big"`, so explicitness in
the generation-time source is part of its auditability.

**Step 4 — the hardened test** (loop 2, tests-only; current tree,
`test_derivation_source_pins_explicit_big_byteorder`, abridged
where marked):

```python
def test_derivation_source_pins_explicit_big_byteorder():
    # registration call so mutmut's stats run selects this pin
    assert derive_price_brl("china_store", "fone-xyz", 200.00) == 175.14
    func = derive_price_brl
    active = get_mutant_under_test()   # mutmut trampoline's own global
    if active not in ("", "stats", "fail"):
        # …resolve the active x_derive_price_brl__mutmut_* variant
        #    and inspect *its* source (see full test, lines 141-148)
    tree = ast.parse(inspect.getsource(func))
    calls = [node for node in ast.walk(tree)
             if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Attribute)
             and node.func.attr == "from_bytes"
             and isinstance(node.func.value, ast.Name)
             and node.func.value.id == "int"]
    assert len(calls) == 1
    byteorder = call.args[1] if len(call.args) >= 2 else None
    # …or the byteorder= keyword…
    assert isinstance(byteorder, ast.Constant)
    assert byteorder.value == "big"
```

The variant-resolution block is load-bearing and was found by
probing, not assumed: mutmut's trampoline wraps the original with
`@wraps`, so a naive `inspect.getsource(derive_price_brl)` returns
the *original* body (with `"big"`) even while the mutant is active —
the naive pin would have passed vacuously. The honest pin reads
the active variant via the trampoline's own
`get_mutant_under_test()`.

**Step 5 — proof of kill** (targeted run, loop-2 session verbatim):

```
🎉 1/3590
Mutant results
🎉 sim_data.price_derivation.x_derive_price_brl__mutmut_6
35 passed in 0.72s            (the hardening file, unmutated)
```

Full-gate result afterwards: `survived=0 unchecked=0` (PR #80);
production file hash unchanged throughout (`price_derivation.py`
sha256 identical before/after — the kill is test-side only).

> **Speaker note (§3):** land two points. (1) The behavioral tests
> were *good* — exact prices, cross-checked literals — and still
> blind to this mutant, because the mutant changes nothing
> observable. Mutation testing is the only common technique that
> surfaces "my assertion doesn't pin what I think it pins".
> (2) Be honest about the disposition: an AST pin for an equivalent
> mutant pins *source shape*, justified here only because the
> frozen spec formula literally includes the explicit argument.
> The session record discloses exactly that, and the alternative
> (a future slice deleting the redundant argument) is named in the
> PR. Equivalent mutants get a written disposition — never a
> threshold edit.

## 3.2 Worked example 2 — the catastrophic class: the payment signer

**Catastrophic class: paid-endpoint payment-proof integrity.**
Source: Plan 61 §12 / PR #91, hardender session
`ses_d8aef48e6ffeu34ZevNzMvYsf0` (per-mutant kill table preserved
in its handoff, loops 1–2). Snippets and pins verified against the
current tree; no mutmut was re-run for this doc.

**The function** (`apps/buyer-api/src/buyer_api/signer.py:361-388`,
current tree). This is the only path that turns a KMS DER signature
into the raw `r||s||v` payment proof; its job is to *refuse* —
fail loud, emit no header — whenever the signature is garbage,
out of range, or simply not by the payer's key:

```python
def _signature_from_der(der: bytes, digest: bytes, payer: str) -> str:
    try:
        r, s = decode_dss_signature(bytes(der))
    except Exception as exc:
        raise ValueError(f"invalid KMS signature DER: {exc}") from exc
    if not (1 <= r < _SECP256K1_N and 1 <= s < _SECP256K1_N):
        raise ValueError("KMS signature r/s out of range [1, secp256k1 n)")
    if s > _SECP256K1_N // 2:
        s = _SECP256K1_N - s

    for recid in (0, 1):
        recovered = _recover_payer_candidate(digest, r, s, recid)
        if recovered is not None and recovered.lower() == payer.lower():
            raw = r.to_bytes(32) + s.to_bytes(32) + bytes([27 + recid])
            return "0x" + raw.hex()
    raise ValueError(
        "KMS signature does not recover to payer address: "
        "refusing to emit payment header"
    )
```

**The surviving mutants (real `mutmut show` output, recorded).**
Scopes run: `eip3009_digest` 11 mutants 0 survived,
`build_x402_header` 76 mutants 0 survived, `_signature_from_der`
49 mutants **25 survived** (`_4, _6–_19, _27, _29, _39, _40,
_44–_49`). The load-bearing recorded changes:

- `_29` — payer compare `==` → `!=` (the line above: accept the
  first recovery that is *not* the payer instead of the payer).
- `_6` — range check `and` → `or` (raise only when *both* `r` and
  `s` are out of range, so a single bound of `0` or `n` slips past
  the fail-loud guard).
- `_39` / `_40` — `27 + recid` → `27 - recid` / `28 + recid`
  (emits an invalid `v` byte).

**Why the existing tests passed under the gate.** Two layers, both
recorded in the session. (1) *Collection:* `mutmut
tests-for-mutant …_29` listed **only `tests/test_buyer_hardening.py`
tests** — the pinned runner (`python -m pytest -q` at root, §4.1)
never executes `apps/buyer-api/tests/`, so the gate-collected
suite had *zero* pins on `_signature_from_der` while 25 mutants
survived. (2) *Assertion strength:* even apps-side, the wrong-key
and out-of-range legs did not assert the exact fail-loud messages,
there was no inclusive-bound (`r,s ∈ {1, n−1}`) pin distinguishing
"rejected by range check" from "rejected by payer check", and no
low-s threshold pin at exactly `n//2`. The hardender strengthened
both suites on exactly those points.

**The hardened pin** (`tests/test_buyer_hardening.py:645-652`,
verified in current tree; mirror in
`apps/buyer-api/tests/test_signer_eip712.py:283-294`):

```python
def test_signature_wrong_key_exact_payer_message_and_no_header():
    signer, kms = _scripted_signer(scalar=int("22" * 32, 16))
    with pytest.raises(ValueError) as excinfo:
        signer.build_x402_header(
            "shipping_quotes", Decimal("0.02"), accepts(), payer=TEST_PAYER
        )
    assert str(excinfo.value) == _PAYER_MISMATCH_MSG
    assert kms.calls == 1
```

Supporting pins in the same section kill the sibling mutants:
single-bound out-of-range exact message
(`test_signature_rs_single_bound_out_of_range_exact_message`,
lines 611–622, kills `_6` and the bound mutants),
inclusive-bounds-pass-range-then-payer-mismatch (lines 629–642),
case-insensitive payer compare (lines 691–698), and the 60-build
recovery loop asserting `v ∈ {27, 28}`, low-s, and `eth_keys`
recovery to the payer on every build (lines 665–688, kills
`_39`/`_40`). Proof of kill (Plan 61 §12 / PR #91): 25 survivors
killed through public behavior; the sole remaining `_27`
(`continue`→`break`) proved equivalent and looped to the coder,
whose `_recover_payer_candidate` restructure brought scoped
mutation to **59/59 killed**, full gate `survived=0 unchecked=0`.

**If this mutant had shipped in a refactor.** Invert `_29` during
a cleanup of this loop and the guard inverts with it: KMS returns
material signed by the wrong key (misconfigured key id, rotated
key, test scalar) and `_signature_from_der` now *accepts the first
recovery that is not the payer* and returns it as a payment
signature — `build_x402_header` then emits a
`TransferWithAuthorization` claiming `from = payer` whose
signature recovers to a stranger. The one local check whose
entire purpose is "refusing to emit payment header" becomes the
thing that emits it. Honest bound on the blast radius: the
seller-side facilitator independently verifies `ecrecover`
against the claimed `from`, so that forged proof is rejected
downstream and funds do not move on that leg — the catastrophe
is a forged payment proof minted by our only signing path, a
fail-loud integrity guard silently inverted, and every paid call
breaking (or worse, training operators to ignore signer refusals),
not silent theft. `_6` shipped alone would likewise let
out-of-range `r`/`s` past the local guard into malformed
signatures instead of a loud local refusal.

**Honest imperfections in this record.** (i) Mutant ids/diffs are
the pre-restructure numbering from the session kill table; the
full `mutmut show` text per mutant was not preserved in the
transcript, so `_29` is quoted as its recorded operator change
(`==`→`!=` on the payer compare), not reconstructed prose.
(ii) The apps-side wrong-key test plausibly would have caught
`_29` *if collected* — the substantiated gap is gate collection
plus exact-assertion strength, not a total absence of wrong-key
coverage. (iii) The facilitator-verify bound above means this is
payment-proof forgery/availability, not direct funds theft in
the current architecture; do not upgrade the claim on stage.

> **Speaker note (§3.2):** say this sentence out loud:
> **"This comparison is the only thing standing between a wrong
> key's signature and a payment header that claims it is ours —
> and for one slice, mutation testing proved that no test the
> gate actually runs was watching that line."** Then land the
> bound honestly: the seller's facilitator would still reject the
> forged proof, so nobody loses funds on that path — what breaks
> is the integrity contract at the exact boundary that creates
> payment authorization, silently, in a refactor that looks like
> a one-character cleanup. That is the class of bug this gate
> exists to make impossible to merge unnoticed.

## 4. Honest caveats (say these before anyone asks)

1. **Root-`tests/`-only collection (the blind spot).** The mutmut
   runner is `python -m pytest -q` from the repo root, so it
   collects root `tests/` (plus whatever those import) — package
   tests under `apps/*/tests` do **not** run under mutation
   (Plan 41 §4; Plan 65 §4). A slice can therefore show 100%
   package coverage and still leave 120 unchecked mutants
   (row 9) if no root mirror exists. The mandatory countermeasure
   is the `*_hardening.py` root-mirror estate (§1). Corollary:
   green mutation ≠ green everywhere; it is green over the four
   `[tool.mutmut]` packages *as reached by root tests*.
2. **Benchmarks, web, and infra are outside mutmut scope.**
   `benchmarks/` is absent from `source_paths` (Plans 22/26/29/46)
   — its tests are pins by convention, not mutants killed by the
   gate (S4 added semantic truth-table pins and said so, PR #92).
   TS surfaces have no pinned mutator (Plan 30 §11); infra/web
   slices used *manual* mutants instead (e.g. catalog-route synth
   pins, session `ses_d8e14f1afffee0yFR30IUWyWIT`) — real mutant
   evidence, but not the pinned gate.
3. **Timeout mutants don't fail the gate.** `mutation.sh` counts
   only `: survived` and `: no tests`; mutmut's ⏰ timeout class
   is invisible to it. Recorded timeouts sat in "PASS 0/0"
   artifacts repeatedly: S3 (1, `traces`), S4 (2), S0b (2 in
   `traces.py`/`signer.py`), Plan 69 (2: signer keccak + Dynamo
   `list_by_owner_33`). "0/0" must be quoted as
   survived/unchecked, never as "every mutant died".
4. **Equivalent mutants are a real, recurring class** — the
   ledger's 5 (Plan 20 §6), buyer's 2 (Plan 23 §13), KMS's
   `continue`→`break` (Plan 61 §12), S0a's 6, S0b's 2, Plan 69's
   4, PR #88's 7. Killing them by test is sometimes impossible by
   construction; the gauntlet's answer is proof + behavior-
   identical refactor looped to the coder (max 2 loops per cause,
   then human escalation — Plan 20's QA bounce is the worked
   example), with the byteorder AST pin (§3) as the disclosed
   exception that pins spec-frozen source shape.
5. **Whole-suite fragility.** One failing test aborts mutmut
   stats collection for the entire run (S1/S2 blocked until S3's
   legs landed; Plan 61 §11's 9 pre-existing failures, PRs #78/#79).
   The fallback — manual mutants on touched lines, scoped claims,
   explicit "full PASS not claimed" — is honest but weaker, and
   the docs mark it as such each time.
6. **Stale-cache trap.** mutmut 3.10 reuses per-mutant status when
   a file hash is unchanged; evidence runs must `rm -rf mutants/`
   first (Plan 20 §7, Plan 24 §0). A mutation PASS quoted without
   a clean-cache note should be treated as unverified.
7. **Source pins carry a maintenance debt.** §3's pin imports a
   mutmut internal (`get_mutant_under_test`); a mutmut major bump
   can break collection. Acceptable under the pinned
   `>=3,<4` gate, recorded in the session handoff — but it is a
   coupling to know about, not a free win.

> **Speaker note (§4):** the framing is "the gate is strong where
> it looks, and we know exactly where it doesn't look". Caveats
> 1–3 bound the claim's *scope*; 4–7 bound its *mechanics*. None
> of them were discovered by outsiders — each is recorded in the
> slice that hit it, which is itself evidence the loop works:
> survivors and blind spots become written dispositions instead
> of silent drift.

## 5. Sources

- Plans: `docs/plans/20-ledger-hardening.md` (§§5–7),
  `17-…` (§§10–11), `18-…` (§§9–10), `23-phase4-4-buyer-api.md`
  (§§10–13), `24-phase4-4c-chat.md` (§0, §§10–11),
  `28-buyer-profile-resolution.md` (§8),
  `32-dynamo-consumption.md` (§12),
  `37-dynamo-dialect-fix.md`, `41-wrap-up-status.md` (§4),
  `46-lint-complexity-burndown-2.md` (§8),
  `59-trace-panel-backend.md` (§9),
  `60-per-store-pricing.md` (§S1–§S4 outcomes),
  `61-haiku-toolcall-leak.md` (§§11–12),
  `65-overnight-wrapup-2026-12-14.md` (§§1,4),
  `68-s0-durable-stores.md` (S0a §12, S0b §13),
  `69-session-persistence.md` (outcome).
- PR bodies via `gh` (merged): #1, #4, #6, #14, #15, #16, #19,
  #22, #25, #26, #27, #30, #34, #36, #37, #54, #66, #68, #69,
  #76, #78, #79, #80, #83, #88, #91, #92, #93, #97, #100, #104.
- Sessions (`kilo_local_recall`): `ses_d8dc7670dffee6gvIGu50PTbHR`
  (S3 loop 1, 41 survivors), `ses_d8db80485ffeAgzchcaPT052Cr`
  (S3 loop 2, byteorder AST pin + targeted kill),
  `ses_d8de35e14ffesOObYJuZgtJ15Y` (S3 summary),
  `ses_d8d958927ffe19cgnCIwlyFIiR` (PR #83 settings, 16 + 12),
  `ses_d9878ecd8ffeHLtU4cYFJk1zBd` (seller-Dynamo 70 + 120),
  `ses_d8aef48e6ffeu34ZevNzMvYsf0` (signer mutants; root-only
  collection confirmed via `tests-for-mutant`),
  `ses_d8b2a344dffen4OqWrPsp5ilL3` (PR #88, 7 equivalents),
  `ses_d8a98d878ffeXzwopLTJMVMgLl` (Plan 69, 30 → 28),
  `ses_d8a7e39baffeHP7zhxB8cR1hlO` (async S1, 22 + 10),
  `ses_d8e14f1afffee0yFR30IUWyWIT` (manual TS mutants).
- Current tree (verified for §3 and the §1 estate counts):
  `packages/sim-data/src/sim_data/price_derivation.py:26`,
  `tests/test_per_store_pricing_hardening.py:120-167`,
  `packages/shared-python/src/shared_python/in_memory_ledger.py`,
  `scripts/gates/mutation.sh`, root `pyproject.toml [tool.mutmut]`.
