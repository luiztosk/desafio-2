# desafio-2

Agent project with x402 payments (phase 2 — desafio-2).

## Language rule — English for everything internal (read before writing anything)

- **Every `.md` file** in this repo must be written in **English**, except
  `DONT-MODIFY-desafio-agentic-payments-x402.md`, which is verbatim and must
  never be edited or translated.
- **All internal text must be in English**: file/module/function/class/
  variable/constant names, comments, docstrings, log/error/internal messages,
  and configuration descriptions (e.g. package `description` fields).
- **Exceptions — keep verbatim, do not translate mechanically:**
  1. `DONT-MODIFY-desafio-agentic-payments-x402.md` (challenge statement).
  2. **User-facing strings**: UI copy shown to end users, simulated user
     utterances (e.g. Portuguese benchmark case inputs), and displayed
     catalog data such as brand/product names and coupon codes
     (e.g. `TiendaLibre`, `LojasMara`, `PRIMEIRA30`).
  3. **Challenge-mandated external contracts**: the x402 route paths imposed
     by the challenge (`/agregador/cupons`, `/loja/cupons/aplicaveis`,
     `/entregas/cotacoes`) and verbatim challenge quotes. Internal
     identifiers behind those routes are English.
  4. **Proper nouns**: project name `desafio-2`, model/product names, and
     glossed domain acronyms (e.g. CEP = Brazilian postal code).
- Rule of thumb: if only developers/agents/tooling see it, it is English; if
  an end user sees it or an external spec mandates it verbatim, it falls
  under an exception above. When renaming a file/module to English, update
  every link/reference to it in the same change.

## Locked directives — ADR 0005 (read before coding)

Short constitution in `docs/adr/0005-locked-agent-directives.md`; per-model
matrix in `docs/plans/11-directives-by-model.md`; foundations (Uncle Bob) in
`docs/references/uncle-bob-ai-agent-directives.md`. Operational summary:

- **Values, not disciplines:** locked outcomes; no process ceremony in prose.
- **Pinned deterministic gates are the only truth:** behavior + mutation
  + coverage + CRAP < 10 (ceiling, not 12) + dependencies. Failure = loop
  back; a model summary never replaces gate output.
- **Frozen human acceptance before coding** (Gherkin/QA); model-written tests
  are a supplement that must kill mutants, never the sole acceptance.
- **Author ≠ reviewer, clean context:** the reviewer receives gate output,
  not the author's summary; the coder does not self-certify. Ember free =
  principal+workers during the free window, but author≠reviewer (clean
  invocation) still applies.
- **Context/budgets:** sliced tasks, explicit summary between sessions,
  loop/time/step caps (local Qwen ~32–64K effective; Nemotron adherence
  ≤256K effective).
- **Routing/models:** free window → Muse Ember 1.1 as principal+workers
  (free-offer TPS > Nemotron, user premise) · post-window principal
  Nemotron 3.5 Super VL, local backup Qwen3.6-35B-A3B, paid tier of plan 11
  §10.4 (DeepSeek V4.1 Flash-1017 → GLM-5.3-Flash → Haiku 5.5 high → MiniMax
  M3.1 Flash only under gates+acceptance). Relax a threshold only with a
  green local A/B + new ADR.
- **Remodeling:** gated phases of plan 12; a phase never advances with a
  failing gate.

## Documentation

All collected documents live in `docs/`. See `docs/README.md` for the full map.

- `DONT-MODIFY-desafio-agentic-payments-x402.md` — challenge statement (do not edit)
- `docs/plans/` — implementation plans (flow, state, hooks/spend cap, benchmark,
  per-model directives, remodeling)
- `docs/references/` — bibliographic references (test oracles; Uncle Bob and AI agents)
- `docs/adr/` — locked decisions (0001–0005)

## Rules

- Do not modify `DONT-MODIFY-desafio-agentic-payments-x402.md`.
- Outside the phases of plan 12, changes only in `.md` files (planning).
  Inside a plan 12 phase, code only with the ADR 0005 gates green.
  (The English-translation branch requested by the user is the explicit
  exception to this rule for identifier/text renames.)
- No commit without an explicit request.
- Green gates or loop back — frozen human acceptance before coding.

## Agent Manager worktrees (parallel slice sessions)

Full operating rules: `docs/plans/19-agent-manager-worktrees.md`. Summary:

- The coordinator session in the main checkout spawns one worktree
  session per slice (own branch `slice/<topic>`); each runs the full
  gauntlet independently. Integration is PR-only: a slice session may
  commit/push its branch and open a PR only under explicit per-slice
  human authorization, never pushes `main`, never merges.
- Spawn in parallel only when **all** hold: path-disjoint from in-flight
  slices (no shared files — watch oracle/sim-data literals, root
  `pyproject.toml`/`uv.lock`, `features/`); spec already frozen or
  tests-only debt with a binary gate exit; no dependency on in-flight
  output; verifiable in one gauntlet slice. One human approval gate at
  a time across sessions (coordinator marshals).
- Coordinator procedure: `agent_manager list` first (source of truth for
  ids; never hand-edit `.kilo/agent-manager.json`); create branch-only
  prepared worktree session then prompt it with a self-contained brief
  (multi-field task objects were corrupted in this environment — see
  plan 19 §3); verify `activity: busy` in `list` (idle + zero diff after
  an accepted prompt = suspect model/settings, check the card); omit
  model/provider/variant unless the human explicitly asks otherwise.
- Good candidates are recorded in plan 19 §2 (e.g. ledger mutation
  hardening, catalog scale-up when no oracle slice runs, scoped infra
  seeding); sequential foundation slices sharing files, and web UI
  before the buyer API is frozen, are not parallel-safe.
