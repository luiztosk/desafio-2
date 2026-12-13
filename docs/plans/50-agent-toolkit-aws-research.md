# 50 — AWS Agent Toolkit for AWS: research evaluation for desafio-2 (research-only)

> **Status: RESEARCH COMPLETE 2026-12-13 — read-only evaluation. Nothing was
> installed, no wizard was run, no AWS mutation was made, no config file was
> edited.** This document is the deliverable; it authorizes nothing by itself.
> Adoption steps in §6 are an outline for a future human decision, not an
> instruction to execute. `[HUMAN]` flags require an explicit human decision.
> Authority: ADR 0005 (pinned gates are the only truth; `AGENTS.md` is the
> short human-controlled constitution; threshold/process relaxations require a
> local A/B + a successor ADR), Plan 12 (governance the toolkit's Step 7
> touches), Plan 48 (tonight's manual CDK deploy context: ECS Fargate APIs +
> DynamoDB + S3/CloudFront web, human-led, diff-gated).
> Provenance: `gauntlet_main`, research-only slice 2026-12-13;
> sources fetched read-only (URLs in §7).

**Headline verdict: skip adoption for tonight's deploy. If the toolkit is
adopted later at all, adopt MCP-only via manual Kilo configuration — never
run the wizard as-is, and never let Step 7 append vendor rules to
`AGENTS.md` without a successor ADR.** The wizard does not detect Kilo at
all (Kilo is an "other agent" in toolkit terms), so the bundled path buys
nothing here that a hand-written MCP entry would not; the installed global
`aws-*` skills already cover the skill half; and the AWS MCP Server's one
mutating tool (`run_script`) would let an agent bypass the CDK
diff-then-deploy gate that Plan 48 §4 makes the centerpiece of tonight's
human-led deploy. §6 gives the exact later-adoption steps and rollback if
the human decides otherwise.

## 0. Live read-only checks (this machine, 2026-12-13)

| Check | Result |
|---|---|
| `aws --version` | `aws-cli/2.39.5` (≥ the `2.35.0` minimum the toolkit CLI docs require; `aws agent-toolkit help` lists `add-skill`, `list-available-skills`, `remove-skill`, `update-skill`, etc. — the commands exist locally) |
| `uv --version` | `0.13.5` (present; the `curl … astral.sh/uv/install.sh` installer in setup.md prerequisites would not trigger) |
| `aws configure get region --profile desafio-2` | `us-east-1` |
| `aws sts get-caller-identity --profile desafio-2` | Account `****5570` (redacted to last-4 per brief), assumed-role `AWSReservedSSO_AlunoAdmin…` — i.e. an SSO AdministratorAccess-class session, valid now |
| `~/.aws/config` profile sections (names/region only) | `[profile desafio-2]` with `region = us-east-1`, `sso_region = us-east-1` — already configured; Step 3's `aws configure set region` would be a no-op |
| Global skills (`~/.agents/skills/`) | 25 `aws-*`/AWS-adjacent skills present (see §2.1), installed 2026-11-11 |
| Kilo MCP config (presence by name only) | No `aws-mcp` / `mcp-proxy` / `AWS_MCP` entry in repo `.kilo/` or global `~/.config/kilo/kilo.jsonc` (grep by name; no secret values inspected or printed) |

No other AWS calls were made. In particular: `aws configure agent-toolkit`
was **not** run (only its help surface was probed), and no
`list-available-skills` catalog call was spent — the catalog contents below
come from the fetched repository tree and published docs.

## 1. What Step 5 of setup.md actually installs/changes (Q1)

Upstream: `setup-instructions/setup.md` Step 5 runs
`aws configure agent-toolkit --yes --region us-east-1 --profile <profile_name>`
(an interactive wizard; `--region us-east-1` is forced because "the Agent
Toolkit service is currently only available in `us-east-1`"). The AWS CLI
integration guide (`docs.aws.amazon.com/agent-toolkit/latest/userguide/aws-cli.html`)
describes the same command as detecting installed agents, installing
default AWS skills, and configuring the AWS MCP Server. Concretely:

### 1.1 Files touched

- **Agent detection by config-directory presence.** The CLI detects
  supported agents by the presence of their configuration directories
  (the docs' example: `~/.kiro` for Kiro) and states skills "are installed
  globally in those configuration directories, not per project." The
  supported set named across the README quick-start and CLI guide:
  Claude Code, Codex, Cursor, Devin, Kiro, fx. **Kilo is not in that set.**
  For Kilo the toolkit's own "Other agents" path applies (README):
  configure the AWS MCP Server by hand in the client's config, then
  `npx skills add aws/agent-toolkit-for-aws/skills` for skills. So on
  this machine the wizard would most likely configure *other* tools if
  their config dirs exist (e.g. a stray `~/.kiro`), write nothing for
  Kilo, and still consume the human's interactive session.
- **One `aws-mcp` server entry per detected tool's MCP config file**,
  pointing at the managed remote endpoint
  `https://aws-mcp.us-east-1.api.aws/mcp` via the local
  `mcp-proxy-for-aws-cli@latest` launcher (`uvx …`), with generated
  `command`/`args`/`timeout`/`transport` values. **The generated entry
  falls back to the `default` profile** — setup.md Step 5 then *requires*
  a manual post-edit of every generated entry to add
  `"env": { "AWS_MCP_PROXY_PROFILES": "<profile_name>" }`, warning that
  without it the MCP server fails to start
  (`JSON-RPC error: -32602`, cannot locate credentials under `default`).
  `AWS_MCP_PROXY_PROFILES` (not `AWS_PROFILE`) is mandated because it
  enables later cross-account switching; note it takes precedence over
  `--profile`/`AWS_PROFILE` when set (multi-account guide).
- **Default skills installed globally per detected agent** (the
  `aws-core` bundle: service selection, CDK/CloudFormation, serverless,
  containers, storage, observability, billing, SDK usage, deployment),
  fetched from a **remote skill catalog service that lives only in
  `us-east-1`**. Catalog entries are versioned (`skillVersion`,
  categories); `aws agent-toolkit add-skill/update-skill/remove-skill/
  list-installed-skills` manage them, installing "the latest version"
  by default unless `--skill-version` pins one. There is no local
  vendored copy in this repo and no pin is recorded anywhere by default.
- **`~/.aws/config`: Step 5 itself adds no credentials.** The only
  config write in the flow is Step 3's
  `aws configure set region <region> --profile <profile_name>` before
  `aws login` — already satisfied here (§0). The wizard authenticates
  against the existing profile; it does not create one.

### 1.2 The distrust model (such as it is)

- Skills and rules are **mutable remote content**: skills come from the
  versioned catalog (latest-by-default, pin only if you ask), and the
  Step 7 rules files are fetched from the repo's `main` branch raw URLs
  (`rules/aws-agent-rules.md` / `rules/aws-starter-rules.md`) — GitHub
  `main`, no tag, no checksum, no signature. A re-run of setup replaces
  the marked block with whatever `main` holds that day (§3).
- The MCP proxy launcher is floating: `mcp-proxy-for-aws-cli@latest`
  (multi-account guide notes current `1.6.3`, minimum `1.6.0`; nothing
  pins it in the generated config). First connection "might take a few
  minutes" (uvx resolves + downloads), and every later start re-resolves
  `@latest` unless the human edits the args — which setup.md explicitly
  forbids touching ("leave the generated `command`, `args` … exactly as
  written").
- Counterweight the toolkit does offer: the managed MCP server emits
  CloudWatch metrics + CloudTrail audit logging per request and supports
  IAM condition keys distinguishing agent actions from human actions
  (README "How the Agent Toolkit relates…"). Those controls are opt-in
  IAM policy work on the human's side, not defaults of the wizard (§5).

## 2. Overlap with what is already installed (Q2)

### 2.1 Skill inventory already present (global, `~/.agents/skills/`)

`amazon-bedrock`, `aws-ai-ml`, `aws-auth`, `aws-billing-and-cost-management`,
`aws-blocks`, `aws-cdk`, `aws-cloudformation`, `aws-compute`,
`aws-containers`, `aws-database`, `aws-deployment`, `aws-iam`,
`aws-investigation`, `aws-messaging-and-streaming`, `aws-networking`,
`aws-observability`, `aws-sdk-js-v3-usage`, `aws-sdk-python-usage`,
`aws-sdk-swift-usage`, `aws-security`, `aws-serverless`, `aws-storage`,
`aws-well-architected-review`, `signing-in-to-aws`, `launch-with-aws`
(plus non-AWS skills: `chromium-cdp`, `gitea`, `mediawiki-access`).

### 2.2 Overlap table

| Piece | Already here | Toolkit offers | Verdict |
|---|---|---|---|
| CDK/CloudFormation guidance | `aws-cdk`, `aws-cloudformation` skills | `aws-core` bundle includes CDK/CloudFormation skills with the same names | **Duplicate.** Two copies, two update channels, possible shadowing depending on load order |
| Serverless/containers/database/storage/observability/billing/SDK | `aws-serverless`, `aws-containers`, `aws-database`, `aws-storage`, `aws-observability`, `aws-billing-and-cost-management`, `aws-sdk-*-usage` skills | Same-named skills in the `aws-core` catalog | **Duplicate**, same drift risk |
| Sign-in flow | `signing-in-to-aws` skill + profile `desafio-2` already logged in via `aws login` | setup.md Steps 2–4 (install CLI, `aws login`, STS verify) | **Already done**; CLI 2.39.5 + SSO profile in hand (§0) |
| AWS MCP Server in Kilo | No `aws-mcp` entry anywhere in Kilo config (repo or global, name-grep) | Hand-written `uvx mcp-proxy-for-aws-cli@latest https://aws-mcp.us-east-1.api.aws/mcp` with `AWS_MCP_PROXY_PROFILES=desafio-2` | **Genuinely new** — the only net-new component (§4) |
| Skills via `npx skills add …/skills` | Toolkit skills exist in the upstream repo tree (`skills/core-skills/`, `skills/specialized-skills/`, plugin-bundled copies) | Same content, delivered per-agent | **Duplicate delivery of owned content**; adds a second source of truth |
| Project rules in `AGENTS.md` | Repo constitution (ADR 0005) — human-controlled, gates-enforced | Step 7 BEGIN/END-marked vendor block appended by the setup agent | **Conflict** — see §3 |

Net: of the toolkit's three payloads (credentials flow, skills, MCP
server), the first is done, the second duplicates ~25 installed skills,
and only the third is new — and the third is available standalone
without the wizard (§3.3).

## 3. Governance conflict: Step 7 vs ADR 0005 (Q3)

### 3.1 What Step 7 does

Step 7 fetches `rules/aws-agent-rules.md` (advanced experience — this
repo's SSO-profile setup) or `rules/aws-starter-rules.md` (new
experience) and appends it to the detected tool's project rules file
under `<!-- BEGIN AWS Agent Toolkit rules -->` /
`<!-- END AWS Agent Toolkit rules -->` markers. For Codex-class tools
that file is `AGENTS.md` at project root — this repo's constitution.
Re-runs are idempotent by design: if the marked block exists, only the
content between the markers is replaced. Existing content is never
overwritten, and both setup.md and the rules files themselves state:
"Where a project's own instructions conflict with the AWS rules, the
project's instructions take precedence."

### 3.2 Assessment against ADR 0005 / Plan 12

- **The precedence claim is prose, not enforcement.** The claim appears
  in setup.md and as the first bullet of the fetched rules file. Nothing
  mechanical backs it: agents resolve conflicts by reading order,
  emphasis, and recency heuristics — and Uncle Bob's own finding (cited
  in ADR 0005's context) is that long prose loses force in exactly this
  way. ADR 0005 item 1 mandates a *short, enforced* constitution with
  invariants repeated at beginning and end; appending a vendor rules
  block (§1: "Prefer the AWS MCP Server… first call
  `aws___search_documentation`… do this even when you believe you know
  the answer") creates a second, unpinned instruction stream inside the
  constitution file itself. Which stream an agent follows on a conflict
  is untestable locally — and Plan 12 Phase 5 requires a green local A/B
  before *any* such change to working directives.
- **Drift/update behavior.** The block is refreshed from mutable
  GitHub `main` on every setup re-run, with no version pin, no diff
  gate, and no record in this repo's governance chain. A vendor edit to
  `aws-agent-rules.md` would silently change agent behavior in every
  session of this repo after the next re-run — the exact failure mode
  ADR 0005 item 2 (pinned deterministic gates, pinned harness versions)
  exists to prevent. The marker block is also committed state once the
  file is pushed: every future reader (and every worktree session)
  loads it whether or not they asked for the toolkit.
- **Content friction, specific to this repo.** The advanced-experience
  rules mandate MCP-first behavior and mandatory skill-loading via
  `aws___retrieve_skill` before AWS work, plus a Secrets Manager
  MUST-load rule. Some of that aligns with repo practice (secret
  safety, IaC preference), but the mandatory-call-first rule collides
  with the gauntlet's role protocol (Plan 15: reviewers receive diff +
  gate output only; author ≠ reviewer, clean context) and with Plan 48's
  "no AWS calls during research / diff-then-deploy" discipline — a
  generic "always call the MCP first" instruction inside the
  constitution would fight role-specific instructions in
  `.kilo/agent/*.md` on every AWS-adjacent task. (To be fair: the
  secret-safety bullet's intent — never pull secret values into model
  context — matches Plan 48 §5 R-C; it does not need a vendor block in
  `AGENTS.md` to be repo policy, and this repo already states stricter
  rules in AGENTS.md/Plan 48.)
- **`AGENTS.md` is the human-controlled constitution.** ADR 0005 item 1
  and Plan 12 Phase 0 make it the locked short constitution; Plan 12's
  non-goals lock threshold/process loosening without Phase 5 + a
  successor ADR. A setup wizard (or the agent executing setup.md) editing
  it — even append-only, even marked — is a governance change, full stop.
  `[HUMAN]` decision required; absent a successor ADR, the answer under
  current governance is no.

### 3.3 Is partial adoption (MCP-only, skip Step 7) coherent?

**Yes — structurally.** The toolkit's own docs decouple the parts:
for Kiro/fx/"other agents" the README presents MCP configuration and
skill installation as "two independent parts" ("skills don't require
the MCP server, and the MCP server doesn't serve locally-installed
skills"). Step 7 is an agent-executed append step *after* the wizard,
not a wizard output — skipping it leaves a valid MCP configuration
untouched. And since Kilo is undetected by the wizard anyway (§1.1),
"adopt MCP-only" in practice means: hand-write one `aws-mcp` entry in
Kilo's MCP config (Option B / SigV4 from the MCP server guide) with
`AWS_MCP_PROXY_PROFILES=desafio-2`, pinned proxy version, and **no**
Step 7, **no** duplicated skills. That is coherent with the wizard's
intent (the wizard is a convenience bundler for detected tools, not a
prerequisite) and fully coherent with ADR 0005.

## 4. Value for tonight's deploy (Q4)

Tonight (Plan 48): manual, human-led CDK deploy — ECS Fargate APIs +
DynamoDB + S3/CloudFront web — gated by synth + human `cdk diff` review,
operator-populated secrets, no CI. The AWS MCP Server tools
(`understanding-mcp-server-tools.html`):

| Tool | Auth needed | Mutating? | Tonight value |
|---|---|---|---|
| `aws___search_documentation` | No (works unsigned / `--skip-auth`) | No | Live doc/API-reference search. Marginal: installed skills + CLI docs already cover CDK/ECS/Dynamo/S3/CloudFront basics; may help on a specific parameter question |
| `aws___read_documentation` | No | No | Same, page-level. Marginal |
| `aws___retrieve_skill` | No | No | Remote-catalog skills on demand. Duplicates installed skills (§2) |
| `aws___list_regions`, `aws___get_regional_availability` | No | No | Irrelevant tonight: profile region is `us-east-1`, stack env is `us-east-1` |
| `aws___run_script` | **Yes — full profile credentials (SigV4)** | **Yes — arbitrary Python with AWS API access, 300+ services** | **Negative tonight.** `run_script` is a mutation channel that bypasses the CDK template/diff gate entirely; Plan 48 §4's whole discipline is "diff approved before anything applies." An agent reaching for `run_script` to "just check/fix" a resource breaks that gate and the IaC-first preference both repos share |
| `aws___get_presigned_url` | Yes | Capability-granting (signed S3 URLs) | Niche; `aws s3 sync` from the operator shell already covers the Plan 48 §3.2.2 upload step |

Read-only operation is *possible* but is not the default: the MCP
server guide's decision table routes "read-only mode (hide
write-capable tools)" to the SigV4 option, and the toolkit's IAM
condition keys can restrict agent actions below the underlying role —
but both require deliberate policy work before first use (§5, §6).
Out of the box, the proxy signs with the profile's credentials and
`run_script` can do anything those credentials can.

**us-east-1 constraint:** the toolkit *service* (skill catalog + wizard)
is `us-east-1`-only, and setup.md forces `--region us-east-1` for Steps
5–6 regardless of the user's region. The MCP *endpoint* additionally
exists in 8 regions (us-east-1, us-west-2, ap-southeast-1/2,
ap-northeast-1, eu-central-1, eu-west-1/2). Here the constraint is
moot — `desafio-2` profile region and stack region are both
`us-east-1` — but it is a real limitation to record: the wizard path
cannot follow a future region change.

**Verdict for tonight: no value that plain `aws` CLI + CDK + installed
skills do not already provide, plus one new risk channel (`run_script`)
pointed at the evening's only gate.** The documentation-search tools
are the only plausible tonight-benefit, and they do not require
adoption: they work unsigned (`--skip-auth`) if ever wanted ad hoc, and
the installed skills already encode the deploy-relevant guidance.

## 5. Security (Q5)

- **Credential scope of the MCP process.** Under Option B (SigV4), the
  local `mcp-proxy-for-aws-cli` process signs every request with the
  named profile's credentials. The `desafio-2` profile's session is an
  SSO AdministratorAccess-class role (`AWSReservedSSO_AlunoAdmin…`,
  §0) — so by default the agent, via `run_script`, holds **full account
  admin**, bounded only by the 12-hour `aws login` session (auto-rotated
  every 15 minutes). The toolkit mitigations exist (IAM condition keys
  restricting agent vs. human actions; CloudTrail audit per request) but
  they are **opt-in policy authoring**, not wizard defaults: nothing in
  setup.md Step 5 creates a read-only policy. `AWS_MCP_PROXY_PROFILES`
  is an allowlist of *which profiles* the proxy may use (the agent
  cannot discover other profiles in `~/.aws/config`) — it is not a
  permission boundary within a profile. Least-privilege guidance is
  explicit in the multi-account doc ("consider using a read-only profile
  as the default"); this repo currently has only the admin profile, so
  adopting the MCP mutating tools as-is means admin-by-default.
- **New-account path irrelevant here.** `aws signup` (Step 3 alternative)
  and the new-experience starter rules (`aws-starter-rules.md`: "project"
  terminology, single-region projects, spend limits) apply to social-
  sign-up accounts. This repo uses an established SSO profile
  (`desafio-2`, `aws login` done) — the advanced rules file would be the
  applicable one, and the signup branch should never be exercised from
  this machine's setup.
- **Supply chain.** The curl|bash installers in setup.md (AWS CLI
  `install.sh`, uv `install.sh`) **would not trigger tonight**: CLI
  2.39.5 and uv 0.13.5 are already installed (§0), so Steps 1–2 collapse
  to version checks. Residual exposures if adopted later: (i)
  `mcp-proxy-for-aws-cli@latest` floating resolution at every proxy
  start — pin the version in args instead of `@latest` (deviation from
  setup.md's "leave args exactly as written," justified under ADR 0005
  pinning); (ii) skill catalog "latest by default" — pin with
  `--skill-version`, or skip skills entirely (§2); (iii) Step 7 rules
  from mutable `main` — rejected in §3. The upstream repo itself is
  Apache-2.0, AWS-org, with CI/gitleaks/dependabot workflows visible in
  its tree — provenance is credible; the risk is *unpinned mutability*,
  not origin.

## 6. Recommendation and exact steps if adopted later

**Recommendation: skip for tonight. Post-deploy, evaluate
adopt-MCP-only (manual Kilo config, read-only-first) as its own slice
with a human approval gate. Do not adopt-full; do not run the wizard.**

Rationale in one line per option: *adopt-full* duplicates 25 skills,
configures tools other than Kilo, and edits the constitution via Step 7
— all cost, no benefit. *Adopt-MCP-only* is the only net-new, separable,
governance-clean piece. *Skip* (tonight's choice) loses nothing the
deploy needs (§4).

If `[HUMAN]` later chooses adopt-MCP-only, the exact steps:

1. **Read-only IAM first (before any MCP start).** Create/attach an
   agent-scoped policy using the AWS MCP Server IAM condition keys that
   allows only read actions for agent-identified requests (or a separate
   read-only SSO permission set + profile), so `run_script` is
   structurally read-only even though the profile session is admin.
   Verify with a denied-write probe against a scratch resource before
   trusting it. `[HUMAN]` approves the policy text.
2. **Hand-write the Kilo MCP entry** (global `~/.config/kilo/kilo.jsonc`
   `mcp` section, or repo `kilo.json` if project-scoped is preferred —
   `[HUMAN]` picks scope; global matches the profile's machine-wide
   nature, repo-scoped matches this repo's constitution-first posture):
   server name `aws-mcp`, `command: uvx`, args
   `mcp-proxy-for-aws-cli@<pinned-version>` +
   `https://aws-mcp.us-east-1.api.aws/mcp`, `env:
   { "AWS_MCP_PROXY_PROFILES": "desafio-2" }`. No `AWS_PROFILE`
   duplication; leave other MCP entries untouched.
3. **Do not run** `aws configure agent-toolkit` (Kilo undetected;
   would only touch other tools' configs and re-install duplicate
   skills globally). **Do not run Step 7** in any form against
   `AGENTS.md`. If vendor rules are ever wanted, the governance-clean
   route is a successor ADR + Phase-5-style A/B (Plan 12), with the
   rules vendored as a pinned file under `docs/references/` — never an
   auto-refreshed marker block in the constitution. `[HUMAN]` marker
   decision: **no markers, no `AGENTS.md` edit** (this research's
   recommendation).
4. **Restart Kilo**, confirm tools load (`aws___search_documentation`
   first — unsigned-path sanity check), confirm CloudTrail records the
   agent-identified calls.
5. **Skills: skip.** Installed global skills already cover the catalog
   topics that matter here (§2). Revisit only if a catalog skill with no
   local equivalent is identified; then install that one skill with
   `--skill-version` pinned.

**Rollback (each layer independent):**

- MCP entry: delete the `aws-mcp` block from the chosen Kilo config,
  restart Kilo. No AWS-side state exists to clean (verify no IAM policy
  was left broader than intended; detach the agent-scoped policy if the
  read-only profile is retired).
- Skills (if any installed later): `aws agent-toolkit remove-skill
  --skill-name <name>` (add `--agent` to scope), or delete the skill
  directories from the agent config dir.
- Rules block (only relevant if a future human overrides §6.3 against
  this recommendation): remove everything between the
  `<!-- BEGIN/END AWS Agent Toolkit rules -->` markers — or `git revert`
  the commit that added it — restoring `AGENTS.md` byte-identical to the
  pre-adoption constitution.
- Full abandonment: above three, plus expire nothing (the `desafio-2`
  login session is the repo's normal credential, unaffected by toolkit
  adoption or removal).

## 7. Sources (fetched 2026-12-13)

- `https://raw.githubusercontent.com/aws/agent-toolkit-for-aws/refs/heads/main/setup-instructions/setup.md`
  (Steps 1–7; Step 5 wizard + mandatory `AWS_MCP_PROXY_PROFILES` patch;
  Step 7 marker-block rule and precedence statement)
- `…/setup-instructions/setup-troubleshooting.md` (per-step failure
  table; wizard non-interactive-terminal retirement path)
- `https://github.com/aws/agent-toolkit-for-aws` README (quick-start per
  agent incl. "Other agents"; plugin/skill/rules/MCP inventory;
  AWS Labs → Agent Toolkit succession)
- `https://docs.aws.amazon.com/agent-toolkit/latest/userguide/aws-cli.html`
  (CLI ≥ 2.35.0; config-dir detection; global-not-project installs;
  add/update/remove/list skill commands, latest-by-default)
- `https://docs.aws.amazon.com/agent-toolkit/latest/userguide/understanding-mcp-server-tools.html`
  (8 tools: 5 knowledge, 3 API; `aws_profile` injection)
- `https://docs.aws.amazon.com/agent-toolkit/latest/userguide/getting-started-aws-mcp-server.html`
  (OAuth vs SigV4 decision guide incl. read-only mode; 8 endpoints;
  troubleshooting incl. `--skip-auth`)
- `https://docs.aws.amazon.com/agent-toolkit/latest/userguide/multi-account-access.html`
  (`AWS_MCP_PROXY_PROFILES` semantics/precedence; allowlist model;
  least-privilege guidance; proxy ≥ 1.6.0)
- `…/rules/aws-agent-rules.md` and `…/rules/aws-starter-rules.md`
  (fetched full contents; precedence bullet; mandatory skill-load and
  secret-safety rules; new-experience constraints)
- GitHub API contents/tree listing of `aws/agent-toolkit-for-aws`
  (`skills/core-skills/`, `skills/specialized-skills/`, `plugins/*`,
  `rules/`, `setup-instructions/`)
- Local read-only checks (§0) and repo documents: `AGENTS.md`,
  `docs/adr/0005-locked-agent-directives.md`,
  `docs/plans/12-directives-remodeling.md`,
  `docs/plans/48-desafio1-stack-research.md`.

## 8. Handoff

```
goal: research-only evaluation of AWS Agent Toolkit for this repo (this doc)
acceptance: none bound (no ACC maps to tooling research; ADR 0005 item 3 — QA verdict is human review of this doc)
diff: docs/plans/50-agent-toolkit-aws-research.md only (research-only slice; no installs, no config edits, no AWS mutations — §0 lists the read-only checks actually run)
gates: N/A (research slice; no gate claimed. Verification = §7 sources re-fetchable + §0 commands re-runnable)
loops: 0
pending: [HUMAN] tonight: skip adoption (recommended). Later, if desired: adopt-MCP-only slice per §6 steps 1–5, incl. explicit AGENTS.md-marker decision (recommended: none) — requires its own approval gate before any config write
risks: run_script = admin-credential mutation channel bypassing the CDK diff gate (§4/§5); Step 7 vendor block in the constitution refreshes from mutable main with prose-only precedence (§3); skill duplication creates two sources of truth (§2); wizard does not detect Kilo, so the bundled path does not even configure the tool in use (§1.1)
```
