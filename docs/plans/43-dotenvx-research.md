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

## 10. Pilot spec (frozen for coder) — 2026-12-15

> **Status: FROZEN FOR CODER (draft spec, §10 only; research body §0–§9
> untouched).** Slice `slice/dotenvx-pilot`, base `main` @ `ffebd48`.
> Human-gate evidence: coordinator-relayed override 2026-12-15 waives
> the §7 T1 deferral ("run the T1 pilot now"); the gitleaks part of §7
> already landed (Plan 44: `.githooks/pre-push` + `.gitleaks.toml`).
> Final human sign-off = PR review by the coordinator; merge forbidden
> to this slice. Secret rule: names only, never values — the root
> `.env` (11-name inventory relayed by the principal) is never opened,
> encrypted, printed, or committed in this slice.

### 10.1 Shape (Decision 1): A-target, pilot-only implementation

| Option | Plain `uv run` effect | Drift / upstream | Verdict |
|---|---|---|---|
| A — native encrypted `.env` tracked (`dotenvx encrypt` in place, ciphertext + public key in file) | Injects **ciphertext** unless wrapped (`dotenvx run --`) **and** uv suppressed (`--no-env-file` / `UV_NO_ENV_FILE=1`) | Single file, no dual-file drift; current upstream flow (§2) | **FROZEN target shape** |
| B — legacy `.env.vault` committed + plaintext `.env` ignored | Plaintext `.env` still loads (works by accident) | Dual-file drift; `DOTENV_KEY` custody; upstream retired 2024-06 (§2) | **Rejected** (deviation from coordinator phrasing, below) |
| C — no pilot | — | — | Rejected: A is workable dummy-proven (below) |

This slice lands **A proven on a dummy file in scratch only**. No
`.env.vault` is created; no encrypted `.env` is committed; the real
worktree `.env` stays plaintext, gitignored, and untouched.

### 10.2 Custody & real encryption (Decision 2): option (ii) — NO real encryption

Plan 43 §6 step 1 requires a **human** custody+backup decision *before*
encrypting real values (key loss = secret loss). An agent cannot
transfer a generated `DOTENV_PRIVATE_KEY` into the human's password
manager, and the key must never appear in repo/chat/PR/log/diff.
Therefore: **(i) is rejected for this slice; (ii) is frozen.**

- Coder encrypts **dummy values only**, in scratch
  (`/tmp/kilo/dotenvx-pilot.*`), with `--custody env-keys`; the dummy
  `.env.keys` lives and dies in scratch, never at repo root.
- **Human step H (operator-only, pending-human, not coder work):**
  (1) human backs up the private key (password manager /
  passphrase-protected keys file) *before* any real encryption;
  (2) `dotenvx encrypt --custody env-keys` on the real `.env` in the
  main checkout; (3) **atomically** drop the `.env` ignore + commit
  ciphertext only (see §10.7 sequencing); (4) rotate underlying
  secrets if any plaintext ever leaked (§4); (5) gitleaks re-verified
  (§10.5). Key *location* after H is human-known custody only; this
  spec records names/shape, never key values.
- **Binary difference:** acceptance item "real `.env` encrypted &
  tracked" = **PENDING HUMAN**, never PASS in this slice. Pilot PR is
  mergeable *as a pilot*; adoption is incomplete; the public flip
  stays blocked until H completes + gitleaks is clean.

### 10.3 Pin & placement (Decision 3): exact global npm pin, outside repo

- Frozen: `npm install -g @dotenvx/dotenvx@2.38.2` (exact; never
  `@latest`; no 3.0.0-rc), Plan 43 §6 step 0 resolved to the npm route
  (the 2.38.2 artefact fetched in §2/§9; GitHub-binary/Sigstore route
  was tied to 3.0-rc archives). Preflight everywhere:
  `dotenvx --version` must print `2.38.2`.
- **STOP/report (no pilot PASS):** if `2.38.2` is unavailable/renamed
  in the registry at pilot time, or `--version` ≠ `2.38.2` — coder
  stops and reports to the coordinator; never silently upgrades.
- Root `package.json`/lockfiles **untouched** (deviation from
  coordinator phrasing): no tracked root lockfile exists
  (`.gitignore:34` ignores `package-lock.json`), existing devDeps are
  loose `^`, so an exact devDep pin would have no lock backing and
  would churn both workspaces. Reproducibility = exact version string
  in README + this §10 outcome + fail-closed preflight. `npx`-pinned
  invocations rejected (network-per-run, unreadable runbooks).

### 10.4 Wrapping inventory (Decision 4): exact commands

Frozen wrapped form (team/encrypted mode):
`dotenvx run -- uv run --no-env-file <cmd…>` (dotenvx default:
inherited env wins over file — inline vars still win; no `--overload`).

| Surface | Disposition |
|---|---|
| README seller (`seller_api.main:app:4021` + runtime variant), buyer production composition (inline dummy vars preserved), buyer local shim | **WRAP**: team-mode variants added beside the existing plain commands; plain kept + labelled grader / secret-unset host smoke (unchanged semantics — wrapped form on a real file would populate `CDP_*`/`BUYER_PRIVATE_KEY`/`FACILITATOR_URL`, breaking the secret-unset smoke definition) |
| README §0 `cp .env.example .env` | **STAY PLAIN** (grader flow); two modes documented side by side (§6 step 3) |
| README ad-hoc `pytest`/`benchmarks.run` examples | **SUPPRESS**: `UV_NO_ENV_FILE=1 uv run …`, no wrap (secret-free by design; `benchmarks/run.py` reads no env) |
| `scripts/smoke_live_x402.py` (Plan 40 §7) | `--live` (step 4): **WRAP**. `--dry-run` (step 1): **SUPPRESS-ONLY** `UV_NO_ENV_FILE=1 uv run …` with secret names unset — wrapping would inject `BUYER_PRIVATE_KEY` and trip the script's dry-run refusal |
| `scripts/bootstrap_admin.py` (Plan 55 §D4) | **WRAP** documented dry-run form (`dotenvx run -- uv run --no-env-file python scripts/bootstrap_admin.py --dry-run`); class-(a) `os.environ` reader + shell-export alternative noted; human-run only, never executed live by coder |
| Gates `test/lint/complexity/deps/mutation.sh` | **SUPPRESS, no wrap**: add `export UV_NO_ENV_FILE=1` + Plan-43-§10 comment to each (covers test's 3 and mutation's 2 `uv run` lines); `check.sh` untouched (aggregator inherits child env); `duplication.sh` **untouched** (npx/jscpd, no uv) |
| Tests reading real env (e.g. `SELLER_ADDRESS` fallback) | No code change; protected by gate suppression + ad-hoc suppression docs (§1.2 class a) |
| Web (`npm run dev --prefix apps/web`) | **STAY PLAIN, untouched**: Vite loads `apps/web/.env*` in its own scope; root `.env` not consumed; `VITE_*` public-by-design |
| Compose (`infra/local/`) | **STAY, untouched**: class (c) hardcoded dummy envs, no `env_file`/interpolation; deliberately secret-free (§3) |
| CDK + seed script (`infra/**`) | **STAY, untouched**: class (d) Secrets Manager already correct; seed reads table names only |

### 10.5 Gitleaks (Decision 5): default NO config change

Expectation: unchanged `.gitleaks.toml` (defaults + Plan 44's two
anchored entries) passes; committed ciphertext is not expected to
trip it. Coder verifies at pinned gitleaks 8.30.1 (exact subcommand
confirmed via `--help`, recorded): (a) full-history scan of the slice
branch, `gitleaks git -c .gitleaks.toml --redact=100 --log-opts="--all" .`
(form as verified); (b) scan of the scratch dummy-encrypted file.
Rule: if (b) trips **only** on ciphertext shape, coder does **not**
edit `.gitleaks.toml` in this slice — records a blocker for step H,
where any allowlist needs human approval, anchored literal patterns
only (Plan 44 precedent; e.g. anchored `^DOTENV-CIPHERTEXT-` start if
proven), never paths/broad regex. Missing binary already fails
closed via the pre-push hook.

### 10.6 Binary acceptance checklist (Decision 6)

Coder records name/shape/exit-code evidence only (never values, never
`dotenvx get` output) in a §10.8 outcome append. PASS requires P0–P8:

- **P0 Pin:** installed `--version` == `2.38.2`, else STOP (§10.3).
- **P1 Dummy encrypt (scratch):** `--custody env-keys` on a dummy
  `.env` (fictitious names incl. a sensitive-shaped dummy); per-name
  ciphertext-shape booleans all true; dummy `.env.keys` exists in
  scratch only; repo-root `.env`/`.env.keys` untouched.
- **P2 uv precedence matrix (scratch, booleans only):**
  `dotenvx run -- uv run --no-env-file python -c …` injects dummy =
  true; same **without** `--no-env-file` result recorded (poisoned or
  not — proves necessity either way); `UV_NO_ENV_FILE=1 uv run …`
  alone → dummy name absent = true.
- **P3 Keyring reachability:** `secret-tool` presence recorded in
  **both** agent bash and fish shells (present/absent either way =
  PASS if recorded; baseline at research: absent). Env-keys on
  2.38.x proceeds regardless; 3.0 keyring decided later, not here.
- **P4 Worktree glob:** Agent Manager `.env.*` behaviour for
  `.env.keys` recorded as COPIED / NOT-COPIED (empirical, sentinel
  dummy name only) **or** UNPROVEN-ASSUME-COPIED (`.kilo/README.md`
  `.env.*` pattern evidence + conservative assumption adopted).
  Silence = FAIL.
- **P5 Gates:** full `scripts/gates/check.sh` exit 0 in the slice
  worktree with suppression edits; plus, in a scratch git worktree
  with the dummy encrypted `.env` present at its root, the
  env-reading test file (`tests/test_seller_hardening.py`) under
  `UV_NO_ENV_FILE=1 uv run pytest …` exit 0 (ciphertext-poisoning
  proof; real `.env` never moved to achieve this).
- **P6 Documented flows, dummy only:** wrapped forms against the
  scratch dummy file (`dotenvx run -f <scratch> -- …`): seller
  `GET /offers` → 200; buyer production `POST /chat` unauthenticated
  → 401; shim `Bearer local-token` chat → 200. HTTP codes only.
  Web/compose/CDK execution **not required** (untouched; diff proof).
- **P7 Gitleaks:** §10.5 (a)+(b) exit 0 with `.gitleaks.toml`
  unchanged, **or** ciphertext-only trip recorded as H-blocker.
- **P8 Diff hygiene:** `git diff ffebd48` touches only §10.7 paths;
  no secret values (shape-checked: sentinel-pattern grep over diff =
  empty); `git check-ignore` proves `.env` and `.env.keys*` both
  ignored; `docs/README.md` and `infra/` diffs empty (CDK zero-delta
  by empty `git diff ffebd48 -- infra/`; optional `cdk synth` exit
  recorded if run, never deploy); `dotenvx protect` noted as an
  operator-machine step with its removal path recorded by name (§8.6),
  **not** installed/executed by the coder (global git-config change).
- **PENDING HUMAN (not PASS):** real encryption = step H (§10.2).

### 10.7 Touch lists (Decision 7) + deviations

**Coder touches (exact paths, minimal hunks only):**
`.gitignore` (add `.env.keys*` adjacent to `.env` line; **keep
`.env` and `.env.cdk` ignored** — dropping `.env` is step H, atomic
with committing ciphertext; never drop it here) · `README.md`
(host-native team/grader modes, pin preflight, operator wrapped
forms, ad-hoc suppression) · `.env.example` (add
`E2E_TEST_USERNAME=` + `E2E_TEST_PASSWORD=` empty/name-only lines —
present in the real inventory, absent from the example; all values
stay fictitious/empty) · `docs/plans/40-facilitator-wiring.md` (§7
steps 1+4 only) · `docs/plans/55-cognito-login-invites.md` (§D4
invocation snippet only) · `scripts/gates/{test,lint,complexity,deps,mutation}.sh`
(`UV_NO_ENV_FILE=1` export + comment) ·
`docs/plans/43-dotenvx-research.md` (§10.8 outcome append only).

**Do-not-touch:** `docs/README.md` (concurrent doc-sweep slice owns
it — path-disjointness) · `features/**` · `infra/**` (templates,
runtime entrypoints, compose) · `apps/**`, `packages/**`, `tests/**`,
`benchmarks/**` (no code changes) · root `package.json` + all
lockfiles · `.gitleaks.toml`, `.githooks/**` · real `.env` /
`.env.keys` values · `AGENTS.md`, ADRs, Kilo config, challenge file.

**Deviations flagged:** (1) Coordinator ".env.vault committed"
rejected → shape A per §10.1 (upstream-retired legacy). (2)
Coordinator "root package.json/lock pin" rejected → global pin per
§10.3 (no tracked root lock). (3) Coordinator omission of §6 steps
3/4 **reinstated**: wrapping inventory (§10.4) + gate suppression
(P5) are in-scope. (4) Plan 43 §7 T1 deferral waived by relayed
human override 2026-12-15; gitleaks already landed (Plan 44).
(5) §6 step 2 gitignore-drop deferred to step H (§10.2/§10.7) —
timing deviation, safety rationale recorded. (6) §6 step 0 route
left open → resolved npm-global (§10.3). (7) §6 step 7 `dotenvx
protect` deferred to operator machine at H, not coder-executed.

### 10.8 Pilot exit criteria, rollback, must-not-claim

**Exit:** P0–P8 PASS (P7 alternative = recorded H-blocker) + full
gates green + PENDING-HUMAN item stated; then PR (coordinator review
= human sign-off; no merge by this slice). **Rollback (pilot):**
revert README/Plan 40/Plan 55 wrapped forms, remove the five
`UV_NO_ENV_FILE=1` exports and the `.gitignore` `.env.keys*` line,
delete scratch dir — no repo ciphertext exists to revert (H-stage
rollback per §6: decrypt, restore ignores, unwrap, unset protect).

**What this PR must not claim:** that real secrets are encrypted; that
the repo is safe to flip public; that custody/backup is done; that
`cdk synth` was required/run if it was not; that keyring works on
this machine unless P3 proved it. The only permitted claim is:
**"dummy-proven pilot; real `.env` encryption pending human step."**

#### 10.8.1 Pilot outcome append (2026-12-15)

Recorded evidence (names/shapes/exit codes only; dummy values only):

| Probe | Outcome |
|---|---|
| P0 | PASS-deviation: global install EACCES → `npm install -g --prefix ~/.local @dotenvx/dotenvx@2.38.2`; --version=2.38.2. |
| P1 | PASS-deviation: `--custody` flag absent in 2.38.2 (unknown option, exit 1); plain encrypt exit 0 via .env.keys default; shape prefix `encrypted:` (not DOTENV-CIPHERTEXT-); .env.keys landed at cwd once, moved to scratch unread, root verified absent; dummy values only. |
| P2 | PASS: (a) wrapped+--no-env-file present=true ciphertext=false; (b) without flag ALSO true/false (necessity unproven in this setup); (c) UV_NO_ENV_FILE=1 alone dummy-absent=true. |
| P3 | PASS-recorded: secret-tool absent bash+fish. |
| P4 | UNPROVEN-ASSUME-COPIED (.kilo/README.md:459-461 .env.* glob). |
| P6 | seller 200 PASS; buyer-prod 401 PASS with deviations (dummy inline SELLER_ADDRESS zero-address needed; mangum==0.22.0 only in Dockerfile → ephemeral `uv run --with mangum==0.22.0 python -m uvicorn` used); shim 401 FAIL-pre-existing (Plan55 token_use pin auth.py:69-74 vs shim local_verify_fn infra/local/buyer_app.py:19; principal unwrapped control also 401 {"detail":"Invalid token"} — not wrapper-caused; fix out of scope infra/** do-not-touch). |
| P5/P7 | PRINCIPAL-RUN PENDING — gauntlet_main runs ./scripts/gates/check.sh + gitleaks full-history after coder handoff; NOT claimed here. |

Deviations: npm prefix (`--prefix ~/.local` after global EACCES);
`/tmp/kilo` denied → in-worktree scratch deleted at P8; `--custody` absent
in 2.38.2; `encrypted:` shape (not DOTENV-CIPHERTEXT-); `.env.keys` landed
at cwd once, moved to scratch unread, root verified absent; uv-flag
necessity unproven in this setup; mangum==0.22.0 only in Dockerfile
(ephemeral `uv run --with mangum==0.22.0 python -m uvicorn` used); shim
pre-existing 401 (not wrapper-caused).

**PENDING HUMAN:** step H — real `.env` encryption by the operator; not
done in this pilot. **Must not claim:** that real secrets are encrypted,
that the repo is safe to flip public, or that custody/backup is done. The
only permitted claim is: **"dummy-proven pilot; real `.env` encryption
pending human step."**

#### 10.8.2 Principal-run P5/P7 evidence (2026-12-15)

Run by `gauntlet_main` on the final tree (after cleaner/architect/hardender):

- **P5 full gates:** `./scripts/gates/check.sh` exit 0 — summary verbatim:
  `PASS test / PASS lint / PASS complexity / PASS deps / PASS duplication /
  PASS mutation`; mutation detail `survived=0 unchecked=0`.
- **P5 poisoning leg** (scratch worktree @ `ffebd48`, dummy encrypted `.env`
  at root, scratch removed after): explicit `uv run --env-file .env` loads
  ciphertext (`present=true ciphertext=true` — poisoning pathway real);
  under `UV_NO_ENV_FILE=1`: `SELLER_ADDRESS` absent, module-level seller
  `/offers` → 200 with `seller_is_zero_address=true`,
  `seller_is_ciphertext=false`; `pytest tests/test_seller_hardening.py::
  test_module_level_app_offers_seller test_create_app_seller_resolution_
  env_explicit_default` → `2 passed`, exit 0. Note: uv auto-load control in
  the nested scratch worktree did not load the file (`present=false`
  without suppression) — recorded honestly; explicit/suppressed forms are
  the proven legs.
- **P7 gitleaks:** full-history
  `gitleaks git -c .gitleaks.toml --redact=100 --log-opts="--all" .` →
  `no leaks found`, exit 0 (160 commits). Dummy scan: encrypted `.env`
  clean; only the dummy `.env.keys` trips `generic-api-key` (correct —
  private-key files must flag; that file is gitignored and never committed).
  `.gitleaks.toml` unchanged.
- **P8 (principal re-check):** diff = the 11 §10.7 paths only;
  `git diff ffebd48 -- infra/ docs/README.md` empty; no root `.env.keys`;
  scratch dirs removed.

Downstream verdicts before this run: cleaner PASS (1-line README wording
fix; jscpd 0 clones on touched scope), architect PASS (`lint-imports` exit
0, 4 contracts kept), hardender PASS no-mutable-surface (zero `.py` hunks).
