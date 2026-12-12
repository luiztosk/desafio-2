# 43 — Would switching to dotenvx be painless? (research, no implementation)

> **Status: RESEARCH (2026-12-12).** Provisional number — the coordinator
> renumbers at integration if Plan 42 lands first. Authority: ADR 0005,
> `docs/plans/12-directives-remodeling.md`, `docs/plans/15-role-protocol.md`,
> `docs/plans/19-agent-manager-worktrees.md`, `docs/plans/36-local-stack.md`,
> `docs/plans/40-facilitator-wiring.md`, `docs/plans/41-wrap-up-status.md`.
> Base: `main` @ `566ab14` (verified in this worktree, branch
> `docs/dotenvx-research`, clean before this doc).
>
> **Scope guards honored:** research-only — no code changes, no installs
> into the repo, no commits/pushes/PRs from this slice. **Secret safety:**
> `.env` values were never read. The inventory below uses variable
> **names** and code anchors only (`.env.example` was inventoried
> name-only; this worktree's `.env` presence was detected without opening
> it). External claims cite official dotenvx pages actually fetched on
> 2026-12-12 (§9).

## 0. Verdict up front

| Question | Answer |
|---|---|
| Pain scale (painless / manageable / painful) | **Manageable — not painless.** No application code changes are needed, but adoption touches ~10 surfaces (gitignore, gate scripts, runbooks, custody backup, worktree propagation, a global Git filter) and carries 3 pilot-verifiable unknowns (§8). Estimated pilot + adoption: **0.5–1 day** of combined human/agent time (§6). |
| Recommendation | **Defer full adoption until a named trigger; land the cheap package now.** Triggers: **T1** the public-repo flip (expected week of 2026-12-15, Plan 41 §3.6 / Plan 19 §1) completes with a clean history audit, then dotenvx pilot as its own slice; **T2** a second operator needs real-secret access, or the secret count grows materially (the human's stated motivation trend). Immediate (1–2 h, no dotenvx needed): full-history secret scan before the flip + a versioned secret-scan pre-push hook; optionally `dotenvx protect` alone (§5, §7). |
| Explicit no-go at solo scale | Dotenvx Armor (hosted SaaS custody), the Python SDK injection path, and any change to docker-compose local secrets or the CDK Secrets Manager path — all unjustified here (§3, §7). |

Top findings (detail in §1–§4):

1. **Today's injection path is `uv run`, not shell sourcing.** No
   `set -a; . ./.env`, no `load_dotenv`, no direnv anywhere in the repo
   (negative grep evidence, §1.3). `uv run` auto-loads the root `.env`
   (uv 0.13.5 locally; `--env-file`/`--no-env-file` flags observed), and
   every documented launch — gate scripts, the Plan 40 live-smoke
   runbook — relies on it. An encrypted `.env` under plain `uv run`
   would inject **ciphertext**; adoption must wrap commands with
   `dotenvx run --` *and* suppress uv's own loading (`--no-env-file`).
2. **Production secrets are already solved (class d).** CDK ships three
   valueless Secrets Manager containers; ECS injects values at runtime
   (`infra/src/stacks/secrets.ts`, `buyer-api.ts:55-57`,
   `seller-api.ts:31-36`). dotenvx would only affect the **local
   developer** surface — which is also where the real risk sits:
   plaintext `.env` (crown name: `BUYER_PRIVATE_KEY`) is copied into
   every Agent Manager worktree and is one `git add -f` away from a
   commit, with no secret scanning anywhere (no gitleaks, no CI
   workflows, pre-push hook guards only the `main` ref).
3. **Current dotenvx is mid-transition; pin carefully.** npm latest is
   **2.38.2** (published ~Oct 2026, fetched 2026-12-12); the
   keyring-default custody and format 3 are **3.0** features (install
   page references signed `3.0.0-rc9` archives). On this machine
   `secret-tool` is **absent** from PATH, so keyring custody (which
   requires it on Linux) is not available today — env-keys custody on
   pinned 2.38.x is the realistic pilot configuration (§2, §3).

## 1. Current state — complete env inventory (names only)

Classification key: **(a)** process-env already (code reads
`os.environ`/`process.env`; injection mechanism-agnostic) · **(b)**
file auto-loaded by tooling (the tool reads a dotenv file itself) ·
**(c)** hardcoded compose `environment:` · **(d)** Secrets Manager
(CDK). Migration impact differs per class; most of this repo is (a),
which is the good news.

### 1.1 Names in play (names only, never values)

`.env.example` (tracked) carries **25 distinct names**; three names
appear twice in the file (`SELLER_ADDRESS`, `X402_KMS_KEY_ID`,
`DYNAMODB_TASK_LEDGER_TABLE`) — harmless duplication worth a cleanup
note, not a migration blocker:

`AWS_REGION`, `AWS_DEFAULT_REGION`, `COGNITO_USER_POOL_ID`,
`COGNITO_USER_POOL_CLIENT_ID`, `COGNITO_REGION`, `SELLER_ADDRESS`,
`X402_KMS_KEY_ID`, `DYNAMODB_USER_SETTINGS_TABLE`,
`DYNAMODB_TASK_LEDGER_TABLE`, `SELLER_API_BASE_URL`, `STRANDS_MODEL`,
`LEDGER_BACKEND`, `DYNAMODB_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`,
`AWS_SECRET_ACCESS_KEY`, `DYNAMODB_LOCAL_ENDPOINT`,
`PRODUCT_CATALOG_TABLE`, `COUPONS_TABLE`, `VITE_BUYER_API_TARGET`,
`BUYER_PRIVATE_KEY`, `BUYER_ADDRESS`, `BUYER_WALLET_ADDRESS`,
`SELLER_BASE_URL`, `FACILITATOR_URL`, `RPC_URL`.

Code-only names (read in code, absent from `.env.example`):
`SELLER_CATALOG_BACKEND` (`apps/seller-api/src/seller_api/main.py:660`),
`DYNAMODB_PRODUCT_CATALOG_TABLE` / `DYNAMODB_COUPONS_TABLE`
(`main.py:688,691` — note these differ from the seed script's
`PRODUCT_CATALOG_TABLE`/`COUPONS_TABLE`), `VITE_BUYER_API_BASE_URL`
(`apps/web/src/apiClient.ts:37`). Human-named in the brief but with
**no reader at base**: `CDP_API_KEY_ID`/`CDP_API_SECRET` — the only CDP
anchor in code is the CDK container `challenge2/cdp-credentials`
(`infra/src/stacks/secrets.ts:52-55`). Sensitive-by-nature subset:
`BUYER_PRIVATE_KEY` (wallet key), `AWS_SECRET_ACCESS_KEY` (+ its
`AWS_ACCESS_KEY_ID` pair), `CDP_*` (if/when populated), `RPC_URL`
(treat as sensitive; providers often embed keys in the path). The rest
are config/identifiers — several could stay plaintext under dotenvx
(`_PLAIN` suffix / storage policy, §2).

### 1.2 Consumption points (file:line anchors)

| Surface | Anchor | Class | Notes |
|---|---|---|---|
| Buyer ledger/env resolution | `apps/buyer-api/src/buyer_api/main.py:210-225` (`_resolve_ledger`, `os.environ` fallback `:213`; `LEDGER_BACKEND :214`, `DYNAMODB_TASK_LEDGER_TABLE :221`); Dynamo client `:202-206` (`AWS_REGION`, `DYNAMODB_ENDPOINT_URL`) | (a) | Factory-injected `environ` param; tests pass fake dicts — env-independent by design |
| Buyer signer constants | `apps/buyer-api/src/buyer_api/signer.py:50-51` (`X402_KMS_KEY_ID`, `SELLER_ADDRESS`, module-level `os.getenv`) | (a) | Read at import; fine under any pre-launch injection |
| Seller env reads | `apps/seller-api/src/seller_api/main.py:192-193` (`AWS_REGION`, `DYNAMODB_ENDPOINT_URL`), `:505` (`FACILITATOR_URL`), `:660` (`SELLER_CATALOG_BACKEND`), `:669-692` table-name helper, `:714` (`SELLER_ADDRESS`) | (a) | All via factory defaults; tests inject explicitly |
| Live smoke script | `scripts/smoke_live_x402.py:166` (`BUYER_PRIVATE_KEY` from passed mapping), `:239/:308/:591` (`os.environ`), `:287-290` (presence checks), `:61-64` + `:317-328` (legacy raw-key name refusals, dry-run refusal) | (a) | Already name-only discipline (Plan 35/40); runbook launches via `uv run` (next rows) |
| Gates (`uv run` ×6) | `scripts/gates/test.sh:12`, `lint.sh:7`, `deps.sh:6`, `complexity.sh:6`, `mutation.sh:10` | **(b) via uv** | `uv run` auto-loads root `.env` into gate processes today; tests monkeypatch env, so gates pass with or without secrets — but after encryption they would inherit **ciphertext** unless suppressed (§3, §6) |
| Live-smoke runbook | `docs/plans/40-facilitator-wiring.md:441,447,453` (`uv run python scripts/smoke_live_x402.py --live` with operator `.env`) | **(b) via uv** | The one documented real-secret launch; primary wrap target |
| Benchmarks runner | `benchmarks/run.py` — **no** env reads (negative grep) | (a) none | Config arrives via factories/args (Plans 26/29); uv-loaded `.env` is ignored by the code |
| Shared packages | `packages/shared-python/src/**` — no `os.environ` reads in src (repo-wide Python grep negative) | (a) implicit | boto3 credential chain reads `AWS_*` from process env implicitly (e.g. buyer `main.py:202`) |
| Tests reading real env | e.g. `tests/test_seller_hardening.py:784` (`os.getenv("SELLER_ADDRESS", …)` as expectation fallback); `os.environ.items()` sweeps in `tests/test_dynamo_ledger_hardening.py:1255` etc. | (a) | Default-tolerant; ciphertext-poisoning risk is a pilot check (§8) |
| Web (Vite) | `apps/web/vite.config.ts:9` (`process.env.VITE_BUYER_API_TARGET`); `apps/web/src/apiClient.ts:37` (`import.meta.env.VITE_BUYER_API_BASE_URL`); `apps/web/package.json:5-10` (`dev`/`build` = bare `vite`) | (b) via Vite | Vite auto-loads `apps/web/.env*` (its own root) — the repo-root `.env` is **not** in Vite's scope today; `VITE_*` names are public-by-design |
| CDK seed script | `infra/src/seed/seed-dynamodb.ts:6-7` (`PRODUCT_CATALOG_TABLE`, `COUPONS_TABLE` via `process.env`); `infra/package.json:8` (`seed:dry-run`) | (a) | Table names only; not secret |
| CDK app stacks | `infra/src/stacks/secrets.ts:34-68` (3 valueless `Secret` containers); `buyer-api.ts:45-57` (`environment:` = `X402_KMS_KEY_ID` only; `secrets:` = `SELLER_ADDRESS` from Secrets Manager); `seller-api.ts:31-36` (secret only; `FACILITATOR_URL` deliberately omitted, code default); `fargate-api.ts:60-61` pass-through | **(d)** | Production-correct already; operator populates secret values out of band. CDK CLI itself reads operator AWS credentials from shell env (standard chain) |
| Local Docker stack | `infra/local/docker-compose.yml:16-19, 29-36, 45-46, 60-66` (`environment:` blocks; dummy `AWS_*` = `local`, table names, dummy seller address); **no `env_file`, no `${…}` interpolation** | **(c)** | Root `.env` is not consumed by compose at all. Images: `infra/local/Dockerfile.seller:20`, `Dockerfile.buyer:21` (`uvicorn` CMD; factories in `seller_app.py:17`, `buyer_app.py:30` read no env directly beyond app code) |
| Grader/README flow | `README.md:61-62` (`cp .env.example .env`, edit); `:64-82` manual CDK + stale steps | (b) manual | Steps 4–5 reference `scripts/bootstrap_cognito.py` / `scripts/smoke_test.py`, which **do not exist** (scripts/ holds `lock.sh`, `smoke-cast.py`, `smoke_live_x402.py`, `gates/`) — the README flow is stale vs the uv reality; the `.env.example` name contract is the live part |
| Agent Manager worktrees | `.kilo/README.md:460` + `.kilo/AGENTS.md` §5.6 (set up/run scripts): Agent Manager **pre-copies root `.env`/`.env.*` (no overwrite)** into each new worktree; no `.kilo/setup-script.sh` exists in the tracked tree | (b) copy | Observed: this research worktree already contains a copied `.env` (existence only; never opened). Plaintext secrets replicate per worktree automatically today |
| Git hygiene | `.gitignore:4` (`.env`), `:40` (`.env.cdk` — **no consumer found** in code/docs; orphan ignore entry); `.githooks/pre-push:9-14` (blocks `main` ref only); `git log --all -- .env .env.cdk .env.keys` = **empty** (never committed at path level); only `.env.example` tracked | — | No gitleaks/config, no `.github/workflows` (no CI at all), no direnv/`.envrc`, no secret scanning of any kind. Plan 41 §4 (`:85-90`) records the names-only discipline |

### 1.3 Negative findings (evidence of absence)

Searched repo-wide at base `566ab14`: **no** Python `load_dotenv` /
`python-dotenv` import; **no** shell sourcing pattern (`set -a`,
`source .env`, `. ./.env`) in any `.md`/`.sh`; **no** compose
`env_file`; **no** GitHub Actions; **no** gitleaks/secret-scan config.
The brief's hypothesized class (b) "file-sourced by shell" does not
exist here — class (b) is real but its agent is **uv** (host Python)
and **Vite** (web), not the shell. The human shell is fish
(`$SHELL=/usr/bin/fish` observed) and fish plays no role in loading
`.env` today.

## 2. The dotenvx model today (verified against live docs, 2026-12-12)

Sources fetched this slice are listed in §9; key facts:

- **Encryption in place.** `dotenvx encrypt` rewrites the env file:
  a secp256k1 public key is written into the file, values become
  ciphertext (`DOTENV-CIPHERTEXT-…` shape), and the matching private
  key goes to custody (§2). Per-file keypairs: `.env.production` etc.
  each get their own pair (`dotenvx encrypt -f .env.production`).
  Values can stay plaintext via the `_PLAIN` name suffix or a
  `Dotenv.toml` storage policy — useful for this repo's many
  config-only names (§1.1). Committing the encrypted file is the
  intended flow (`.gitignore` keeps the key file out, file in).
- **Custody of private keys** (the design center; `/docs/custody/`):
  **keyring** (default in 3.0; macOS Keychain / Windows Credential
  Manager / Linux Secret Service — Linux requires `secret-tool` and a
  desktop-session Secret Service; falls back to `.env.keys` when no
  keyring is available, incl. CI; `DOTENVX_NO_KEYRING=true` opts out);
  **env-keys** (`.env.keys` file beside the env file,
  `--custody env-keys`; passphrase protection for the file landed
  2026-07 per changelog); **Armor** (hosted custody: keys-requested-
  at-runtime with tokens/audit — a paid SaaS surface); 1Password /
  Bitwarden references. Keys move between custody with `up`/`down`
  commands; `dotenvx keypair DOTENV_PRIVATE_KEY[_<ENV>]` prints a key
  for deployment injection.
- **Runtime injection.** `dotenvx run -- <command…>` decrypts and
  injects into the child's process env — language-agnostic (official
  Python example: `dotenvx run -- python3 index.py`). Flags that
  matter here: `-f` (file(s), comma-priority, or a directory),
  `-fk` (keys file), `--strict` (fail before launch if a file is
  missing or undecryptable), `--overload` (file beats inherited env;
  default is **inherited env wins**), `-q` quiet. Runtime key supply
  via env: `DOTENV_PRIVATE_KEY` / `DOTENV_PRIVATE_KEY_<ENVNAME>`
  (the suffix also selects the file), `DOTENV_FILE` selects files.
  Diagnostics go to stderr; values are masked in `run`/`get` output
  (changelog 2026-07-13). `set`/`get`/`del`/`ls`/`genexample` manage
  values; `get` decrypts and prints (treat as a secret-revealing
  command in agent contexts regardless of masking defaults).
- **Commit protection.** `dotenvx protect` installs a **global**
  (per-Git-user) clean filter: staging plaintext `.env*` is blocked,
  *even via `git add -f`* and even when an agent runs it; encrypted
  files pass unchanged. It replaces the deprecated
  `precommit`/`gitignore`/`prebuild` commands (CLI reference lists
  them deprecated → use `protect`). Non-interactive setup enables the
  plaintext filter only.
- **Rotation & legacy paths.** The current CLI reference lists **no
  `rotate` command** (the 1.x `.env.vault` + `DOTENV_KEY` flow is
  legacy; changelog 2024-06: "Encrypted .env replaces the older
  .env.vault path"). Rotation today = generate a new keypair,
  re-encrypt, redistribute the private key through custody (Armor
  changelog notes rotation tokens, Oct–Dec 2025). Rotating the
  *ciphertext* key never substitutes for rotating an underlying
  secret that leaked in plaintext (§4).
- **Versions & install.** npm `@dotenvx/dotenvx` latest **2.38.2**
  (published ~2 months before fetch; 384 versions). CLI binary
  archives from **3.0.0-rc9** are Sigstore-signed (install script
  verifies when `cosign` is present). Install routes: `curl
  https://dotenvx.sh | sh`, npm (global or `npx`), Homebrew, Docker
  image, GitHub releases. A Python SDK (`python-dotenvx`) and a
  dedicated **uv guide** exist (`/docs/uv/`: `uv add python-dotenvx`
  + `load_dotenv()` in code, then plain `uv run`) — assessed in §3.
  Nothing is installed on this machine today (`dotenvx` not on PATH;
  node v24.22.3 / npm 12.2.2 are present).

## 3. Fit to this repo

- **Python + uv (primary surface).** Two injection routes:
  *(i) CLI wrap (recommended):* `dotenvx run -- uv run python
  scripts/smoke_live_x402.py --live` (Plan 40 runbook) and
  `dotenvx run -- uv run uvicorn …` for host dev servers. Zero code
  change; all class-(a) readers work untouched, including import-time
  constants (`signer.py:50-51`) because injection precedes process
  start. The catch is **uv double-load**: uv auto-loads `.env` itself,
  so under an encrypted file it would parse ciphertext as values.
  Wrapped commands must therefore also pass uv `--no-env-file` (or
  `UV_NO_ENV_FILE=1`); whether uv's loader would override
  dotenvx-injected inherited values is exactly the kind of thing the
  pilot must prove rather than assume (§8). Gate scripts need the
  same suppression (ciphertext must never enter gate processes) but
  no wrapping — gates are secret-free by design (§6 step 4).
  *(ii) Python SDK:* `uv add python-dotenvx` + `load_dotenv()` at
  entrypoints (per the uv guide). Rejected for this repo: it adds a
  pinned dependency + code edits + mutation-scope churn (ADR 0005
  gate surface) to buy what the CLI wrap gives for free, and it does
  nothing for the Docker entrypoints.
- **Fish shell.** Non-issue. `dotenvx run` is argv-based (official
  Fish guide is three steps: install, encrypt, `dotenvx run -- …`);
  no `source`/export shim exists or is needed. Fish quoting only
  matters for inline `-e 'KEY=value with spaces'` assignments —
  avoid `-e` for secrets; custody lookup avoids the shell entirely.
- **Docker Compose.** Official compose guide is explicit: **keep the
  encrypted `.env` out of `env_file`** (Compose would inject
  ciphertext literally); instead the image installs the dotenvx CLI
  as entrypoint (`dotenvx run --strict -- …`) and Compose passes
  **only** `DOTENV_PRIVATE_KEY` (host env / `--env-file .env.keys`
  interpolation) or an Armor token. For *this* repo the correct
  compose decision is **no change**: `infra/local/` is deliberately
  secret-free (dummy creds, fake facilitator/signer, Plan 36) and the
  root `.env` is not consumed there today (§1.2). Revisit only if a
  future local stack ever needs a real wallet — it must not (§6).
- **CDK.** Untouched. Class (d) already implements the right boundary
  (valueless containers, runtime injection, Plan 31 D1/D3). The seed
  script's table-name envs are not secrets; wrapping its npm script
  is optional cosmetics — skip.
- **Web.** Untouched. Vite loads `apps/web/.env*` itself; the root
  `.env` holds no Vite-consumed secret today (`VITE_*` are
  public-by-design names). No wrap needed for `npm run dev`.
- **Agent Manager worktrees.** Today: plaintext `.env` (+ any
  `.env.*`) is auto-copied into every worktree — verified present in
  this slice's worktree. After adoption: the **encrypted** `.env`
  arrives via normal git checkout (always current, no copy step — a
  genuine improvement: per-worktree `.env` copies can drift today).
  The private key is the open question: **keyring custody** needs no
  per-worktree anything (per-user machine store) — but `secret-tool`
  is absent on this machine today, so keyring is unavailable until
  installed/proven in agent shells; **env-keys custody** puts
  `.env.keys` at risk of matching Agent Manager's `.env.*` copy glob
  (likely, must verify), which would replicate the plaintext key
  into every worktree — parity with today, not improvement. Pilot
  must verify both the glob behavior and keyring reachability from
  Kilo bash contexts (§8).

## 4. Security analysis — what dotenvx does and doesn't buy

| Threat | Today | After dotenvx (env-keys or keyring) |
|---|---|---|
| `git add -f .env` by human **or agent** (the realistic accident; agents run git routinely in this workflow) | **Committed plaintext**, especially dangerous at/after the public flip (Plan 41 §3.6). Only defense: `.gitignore` discipline | Encrypted file is safe to commit — the accident becomes harmless. `dotenvx protect` additionally *blocks staging* plaintext machine-wide, incl. agent `add -f` |
| Repo goes public with history intact | Path-level audit ✓ clean (`.env` never committed, §1.2), but no content scan exists; a renamed copy would not be caught by path checks | Ciphertext in history is publishable by design; still rotate any secret that ever existed in plaintext *outside* the encrypted file |
| Compromised/misbehaving local process or agent session (same OS user) | Reads plaintext `.env` / process env directly | **No improvement.** `dotenvx get`, `dotenvx run`, or `secret-tool` lookup as the same user all yield plaintext. dotenvx is commit-accident + sharing protection, **not** a same-machine boundary. (Keyring raises the bar vs a loose file — OS-mediated, no file to exfiltrate — but same-user processes still pass.) |
| Worktree sprawl | Plaintext `.env` copied to every worktree (observed) | Keyring: zero secret files in worktrees ✓. Env-keys: plaintext key file per worktree (glob-dependent) — parity |
| Laptop/disk theft (powered off) | Plaintext `.env` readable | Keyring: protected by OS account auth ✓. Env-keys: plaintext key next to ciphertext = no protection (passphrase option mitigates) |
| Key loss | n/a (file is the secret) | Lose keyring entry **and** backup = lose every secret in the file. Backup of the private key (password manager / passphrase-protected `.env.keys`) is a *new human obligation* adoption creates |
| Team/grader sharing | Share `.env` file out-of-band (or don't) | Team: encrypted file travels in git; distribute private key once via custody. Grader: must **not** receive the key — grader flow stays `cp .env.example .env` with their own plaintext (interface preserved, §6) |
| Rotation after plaintext exposure | Rotate underlying secrets (wallet, AWS keys) | Same, **plus** re-encrypt under a fresh keypair. Encryption rotation alone never decontaminates a leaked plaintext value |

Single-operator reality check: dotenvx's peace of mind is real but
narrow — it converts the catastrophic-and-likely accident (committing
the wallet key, now with a public repo and agent-driven git) into a
non-event, and it makes the encrypted config publishable/shareable.
It does not protect against the machine/user being the adversary,
which for a solo agent-driven repo is the *other* realistic threat
(the gauntlet's author≠reviewer + pinned gates address behavior, not
secret custody; Kilo agents run as the same user and can read whatever
`dotenvx run` can inject — by design, e.g. the live-smoke runbook).
Armor would move keys off-device (a real boundary) at the cost of a
SaaS account, tokens in env, and network dependence — disproportionate
at solo scale; revisit only with a second operator.

## 5. Alternatives (brief)

| Option | What it buys | Cost / caveat | Fit |
|---|---|---|---|
| **Status quo + gitleaks pre-push hook** (versioned in `.githooks/`, alongside the existing main-guard) | Catches accidental secret commits incl. agent `add -f`, before push; zero workflow change | Reactive (blocks, doesn't make sharing safe); needs config tuning so `.env.example` placeholders don't false-positive | **Do now** regardless of dotenvx decision (§7) |
| **`dotenvx protect` only** (no encryption migration) | Global git filter blocks plaintext staging machine-wide | Global per-user Git config change (human machine step); plaintext still sits in every worktree | Cheap complement; do at/before public flip |
| **sops + age** | Strong recipient-based encryption, mature pre-commit hooks; dotenv format supported | Age key management + sops YAML-centric UX; no `run`-style injection (needs a decrypt-to-env wrapper) | Overkill solo; reconsider if team grows |
| **git-crypt** | Transparent in-repo encryption, GPG sharing | Binary-diff friction, key export/import ceremony, aging tool | Dominated by dotenvx for this shape |
| **DIY keychain injection** (small `secret-tool` wrapper) | Secrets only in OS keyring; worktrees carry nothing | DIY ~wrapper to maintain; no commit protection, no sharing story | Subsumed by dotenvx keyring custody if adopted |

## 6. Migration plan IF adopted (ordered; pilot-gated)

Effort assumes the CLI-wrap route (§3), pinned tooling (ADR 0005
precedent: exact version + checksum/signature verification, never
`latest`), and a clean-context review of the diff (author≠reviewer)
with `/gates` evidence before merge.

0. **Pilot in scratch (½ day, blocking).** Install pinned dotenvx
   exactly as production would (npm 2.38.2 global *or* GitHub-release
   binary with checksum/Sigstore verification — pin one). Dummy
   `.env` only (never the real file): encrypt with
   `--custody env-keys`; prove `dotenvx run -- uv run --no-env-file
   python -c '…'` reads the dummy secret; prove uv precedence with
   and without `--no-env-file`; prove/disprove `secret-tool`
   reachability from Kilo bash + fish terminal; prove Agent Manager
   `.env.*` glob behavior for `.env.keys`. Exit = pilot checklist
   (§8) all answered with evidence.
1. **Custody + backup decision (30 min, human).** Env-keys on pinned
   2.38.x (stable, available now) vs keyring on 3.0 (real GA date
   unknown at fetch; `secret-tool` absent today). Back up the private
   key into the human's password manager (or passphrase-protected
   `.env.keys`) *before* encrypting anything real — key loss = secret
   loss (§4).
2. **Encrypt + gitignore (15 min).** `dotenvx encrypt --custody
   env-keys` on the real `.env` (or keyring if step 0 proved it);
   `.gitignore`: drop `.env` (`:4`), add `.env.keys*` + `!.env`
   negation per the quickstart pattern; keep `.env.cdk` line (orphan,
   harmless). Commit ciphertext only.
3. **Command wrapping inventory (1–2 h, docs + scripts).** Wrap:
   Plan 40 §7 live-smoke runbook (`dotenvx run -- uv run
   --no-env-file python scripts/smoke_live_x402.py --live`), README
   local-dev launches, any `uvicorn` host-run docs. **Do not wrap**
   gates (step 4), compose (step 5), CDK, web. README grader flow
   **stays plaintext**: `cp .env.example .env` + plain `uv run` —
   document the two modes side by side (team machine vs grader
   clone); dotenvx `run` also works on plaintext files if a grader
   prefers the wrapper.
4. **Gates decoupled from secrets (30 min).** Gate scripts get
   `UV_NO_ENV_FILE=1` (or `--no-env-file` per invocation) so
   ciphertext can never enter gate processes; run full `/gates` with
   the encrypted `.env` in place — must be green before merge
   (this is the adoption gate, ADR 0005).
5. **Compose/CDK: explicit no-change (0 min).** Record the decision
   in Plan 36/31 addenda: local stack stays dummy-secret by design;
   CDK Secrets Manager path untouched.
6. **Worktrees + docs (30 min).** Apply pilot findings: if keyring
   works, nothing to do (note it in `.kilo/README.md` §7.4 / Plan 41
   caveats); if env-keys glob-copies, either accept parity explicitly
   or seed `DOTENV_PRIVATE_KEY` at runtime instead (requires creating
   the missing `.kilo/setup-script.sh` in the main repo — coordinator/
   human step, 5-min setup budget). Update Plan 41 §4 secret-hygiene
   caveat.
7. **`dotenvx protect` (10 min, human machine).** Global filter on;
   verify agent-style `git add -f .env` (dummy) is blocked while
   encrypted staging passes.
8. **Rotation/backup runbook paragraph (15 min).** Where the key
   backup lives; rotate = new keypair → re-encrypt → commit
   ciphertext → redistribute key; incident rule = leaked plaintext ⇒
   rotate the underlying wallet/AWS secrets (§4).

**Rollback (~30 min, rehearsed in pilot):** `dotenvx decrypt` back to
plaintext (keep key until verified), restore `.gitignore`, unwrap
commands/runbooks, unset the protect filter. Ciphertext already in
history stays harmless; if paranoia warrants, rotate the keypair once
more after rollback so the abandoned key decrypts nothing live.

**Total:** pilot ½ day + steps 1–8 ≈ ½ day ⇒ **~1 day** end-to-end,
of which ~half is verification, not mechanics.

## 7. Recommendation

**Defer full dotenvx adoption until trigger; do not no-go it.**
The painless framing is false (uv double-load, custody unknowns,
global filter, key-backup obligation), but painful is also false (no
code changes, ~1 day, fully reversible). Sequence by trigger:

- **Now (before the public flip, ~1–2 h, independent of dotenvx):**
  (a) full-history content secret scan (gitleaks over `git log --all`
  — path-level audit already clean §1.2, content scan is the
  belt-and-suspenders for renamed copies); (b) versioned gitleaks
  pre-push hook in `.githooks/` next to the main-guard; (c) optionally
  `dotenvx protect` alone. This package buys most of the near-term
  peace of mind at a fraction of the migration risk, and every item
  remains useful after any later dotenvx adoption.
- **T1 — public flip complete (expected week of 2026-12-15):** spawn
  the §6 pilot as its own slice immediately after the flip (never
  conflate the flip and the migration in one operation). Adopt on
  pilot-green; the encrypted `.env` then becomes publishable history
  and the worktree-plaintext sprawl ends.
- **T2 — second operator, or secret count grows materially:** adopt
  regardless of T1 timing; custody choice (env-keys vs keyring vs
  Armor) re-decided with the second operator's constraints.
- **No-go now:** Armor, Python-SDK path, compose/CDK changes (§3).

If the human prefers one-shot simplicity over sequencing, the
acceptable compression is: audit + hook landing the *same day* as the
§6 pilot completes, flip public only after both are green. What must
not happen is flipping public on discipline alone while
`BUYER_PRIVATE_KEY` sits one `git add -f` (human or agent) from
publication.

## 8. Risks & pilot verification checklist

Unknowns the pilot (§6 step 0) must answer with evidence, not docs:

1. **uv precedence:** does `uv run` (default `.env` loading) override
   inherited env? Confirm `--no-env-file` under `dotenvx run` is
   sufficient (and necessary) in both orders.
2. **Keyring reachability:** is a Secret Service reachable from Kilo
   bash-agent shells and fish terminals on *this* machine (today:
   `secret-tool` absent, session bus present)? If not, keyring
   custody is theoretical here — env-keys it is.
3. **Worktree glob:** does Agent Manager's `.env.*` copy include
   `.env.keys`? (Determines worktree posture, §3.)
4. **Ciphertext poisoning:** full `/gates` green with encrypted
   `.env` present + suppression on; specifically the
   `SELLER_ADDRESS`-expectation test (`tests/test_seller_hardening.py:784`).
5. **Version pin:** exact dotenvx version + install route with
   checksum/signature verification recorded (ADR 0005 pinned-toolset
   precedent); 2.38.x env-keys vs 3.0-rc keyring decided explicitly.
6. **`protect` removal path** verified for rollback (global git
   config/filter unset procedure).

Residual risks even after green pilot: same-user process access is
out of scope by design (§4); key-backup loss is a new failure mode
adoption creates; dotenvx `get` in agent contexts can print secrets
(masking defaults help but must not be relied on — gauntlet prompts
keep the names-only rule regardless).

## 9. Sources (fetched 2026-12-12)

Official dotenvx documentation (`dotenvx.com`): Quickstart
(`docs/quickstart`) · Custody index (`docs/custody`) · Keyring custody
(`docs/custody/keyring`) · `.env.keys` file (`docs/env-keys-file`) ·
CLI reference (`docs/cli`) · `dotenvx run` (`docs/cli/run`) ·
`dotenvx encrypt` (`docs/cli/encrypt`) · `dotenvx protect`
(`docs/cli/protect`) · Install + signature verification
(`docs/install`) · uv guide (`docs/uv`) · Fish guide (`docs/fish`) ·
Docker Compose guide (`docs/docker-compose`) · Guides index
(`docs/guides`) · Changelog (`changelog`). Package facts:
`npmjs.com/package/@dotenvx/dotenvx` (latest 2.38.2 at fetch).
Repo evidence: anchors in §1.2 at base `566ab14`; local probes
2026-12-12 (uv 0.13.5 `--env-file`/`--no-env-file`; node v24.22.3;
`$SHELL=/usr/bin/fish`; `dotenvx`/`secret-tool` absent from PATH;
`git log --all -- .env .env.cdk .env.keys` empty).

## Handoff

```
goal: docs-dotenvx-research (Plan 43 provisional)   acceptance: n/a (research slice; human decision pending)
diff: +1 file docs/plans/43-dotenvx-research.md      gates: n/a (docs-only research; no code touched, no gate run — verify via git status)
loops: 0                                              pending: human decision — adopt at T1/T2 per §7, or direct otherwise
risks: public flip without audit/hook (§7); uv double-load + keyring unknowns (§8, pilot-gated)
```

*Loops: 0. Pending: human decision (sequencing per §7).*
