# 81 — Challenge compliance audit: every requisite in `DONT-MODIFY-desafio-agentic-payments-x402.md` (L1–108) vs the tree at `main` `a48b1a2`

> **Status: compliance audit record, 2026-12-15.** Branch
> `docs/compliance-audit-81`, base `main` `a48b1a2`. Authority: ADR 0005
> (`docs/adr/0005-locked-agent-directives.md`), `AGENTS.md`.
> Reference text: `DONT-MODIFY-desafio-agentic-payments-x402.md` (read in
> full, read-only; pt-BR challenge quotes are verbatim per the language
> exception in `AGENTS.md`). This file is the **only** file this slice
> touches: `docs/README.md` is owned concurrently by the sweep slice and
> `presentation/**` is out of scope.
>
> **Method.** Every duty in L1–108 was extracted as one auditable
> requisite (90 rows, §1). Each row carries: the challenge line(s), its
> class **exactly as written** (REQUISITE / PREFERRED / OPTIONAL, plus
> PERMITTED for pure permissions), a two-key priority rank (§2), and a
> repo status verified in the tree **today** (DONE / PARTIAL / MISSING,
> §3). Cheap live probes were run on 2026-12-15 with **no token and no
> paid call** (§3.1, verbatim). Prior partial mappings (Plan 41, Plan 65,
> `README.md`, `presentation/gauntlet.md` R1–R5) are credited and deltaed
> in §5 — not duplicated.
>
> **Headline counts (90 requisites): DONE 72 · PARTIAL 16 · MISSING 2.**
> The 2 MISSING are the optional MetaMask surface (L51) and the
> presentation plan-B media (L105). No gating security/financial
> requisite is MISSING; the single PARTIAL in the top tier is the
> human-local smoke script's plaintext-env key path (§4, G-04), which
> the production KMS path does not use.

## 0. How to read this audit

**Status rule.** `DONE` = implemented **and** evidenced in the tree
today (code, test, doc, or the §3.1 probes). `PARTIAL` = implemented or
evidenced in one layer but not another (most often: system works,
`README.md` delivery record does not assemble it — delivery rows D*
judge the README record itself, implementation rows I*/P*/S* judge the
system). `MISSING` = no evidence found. A status never rests on a
model summary alone (ADR 0005 item 2).

**Class rule (exactly as written).** `REQUISITE` = imperative duty
(*deve, exija, valide, implemente, mostre, registre…*). `PREFERRED` =
*preferia / prefira / preferência* (KMS custody L55, manual deploy
wording L49). `OPTIONAL` = *opcional* (MetaMask L51, slides L85).
`PERMITTED` = the text grants a freedom, imposing no duty (fictitious
data L5, single API L9, external testnet/facilitator L49).

**Two-key priority (§2).** Key A = textual emphasis (PROHIBITED >
imperative > plain duty > PREFERRED > OPTIONAL/PERMITTED). Key B =
compliance criticality (legal/security/financial gating first, then
core x402 function, then budget/deploy discipline, then evidence
assembly, then presentation). Rank order is primarily Key B tiers,
broken by Key A inside each tier.

## 1–3. Master register — requisite · class · priority · status · evidence (rank order)

Challenge quotes are shortened pt-BR verbatim; full text is in the
statement file at the cited lines.

| Rank | ID | Requisite (EN) — challenge quote (pt-BR, verbatim) | Lines | Class | Priority rationale (A emphasis / B criticality) | Status | Evidence in tree today |
|---:|---|---|---|---|---|---|---|
| 1 | I26 | No CI/CD deploy, **including by button or manual approval** — “É proibido fazer deploy via CI/CD, inclusive por botão ou aprovação manual” | L49 | REQUISITE (prohibition) | A: only explicit *É proibido* in the statement. B: legal/process gate for the whole delivery | DONE | `.github/workflows/ci.yml` — jobs Lint/Test/Build web only, no `workflow_dispatch`, no deploy step, header “No release step by design” (PR #66); `infra/src/main.ts` comment “Deploy is always manual” |
| 2 | I19 | Private key never in plaintext env, files, Git, prompts or logs — “Mantenha a chave privada fora de variáveis de ambiente em texto claro, arquivos, Git, prompts e logs” | L47 | REQUISITE | A: imperative *Mantenha…fora*. B: custody is the financial root of trust | PARTIAL | Production: KMS signer only, no raw key in `apps/buyer-api/src/buyer_api/signer.py` (lazy boto3, `signer.py:313-331`). Smoke exception: human-local `scripts/smoke_live_x402.py:166` reads `BUYER_PRIVATE_KEY` from env by design (Plan 40) — gitignored `.env`, value never printed (`scripts/smoke_live_x402.py:58,289`), dry-run refuses when set (`:322`). See G-04 |
| 3 | P1 | Buyer wallet: **prefer** KMS `ECC_SECG_P256K1` `SIGN_VERIFY`, restrict `kms:Sign` to the payment role — “Prefira uma chave AWS KMS `ECC_SECG_P256K1` com uso `SIGN_VERIFY` e restrinja `kms:Sign` à role de pagamento” | L55 | PREFERRED | A: *Prefira* (strong preference). B: security-critical custody — ranked above plain duties | DONE | `infra/src/stacks/kms.ts:44-48` (`KeySpec.ECC_SECG_P256K1`, `KeyUsage.SIGN_VERIFY`); key policy grants `kms:Sign`+`kms:GetPublicKey` to `buyerPaymentRole` only (`kms.ts:138-144`); production adapter `KmsSignerAdapter` (`signer.py:300-331`); payer derivation wired (`infra/runtime/buyer-api/app.py:76`, `apps/buyer-api/src/buyer_api/worker.py:608`) |
| 4 | I14 | **Only the backend controls the cap**; chat/model args cannot change it — “Só o backend controla o teto. Mensagens do chat e argumentos do modelo não podem alterá-lo” | L46 | REQUISITE | A: exclusivity imperative. B: financial gate — the cap is meaningless if chat can raise it | DONE | Cap read from ledger by `task_id` only (`apps/buyer-api/src/buyer_api/hooks.py:21-22,127-131`); frozen ACC-024 (`features/004-spend_cap.feature`); `README.md:321` |
| 5 | I18 | Pre-sign: value vs available balance (cap − confirmed spend − pending reserves) — “valide … valor contra o saldo disponível (teto menos gastos confirmados e reservas pendentes)” | L47 | REQUISITE | A: imperative *valide*. B: prevents overspend before any signature exists | DONE | `BudgetGuardCore.reserve_for` reserves published price against ledger remaining before the call (`hooks.py:111-146`); ledger `reserve` is atomic by `task_id`/`tool_use_id` (`packages/shared-python/src/shared_python/ledger.py:6-9`); signer then requires reserved == published (`signer.py:419-427`) |
| 6 | I13 | Zero disables purchases — “Zero desativa compras” | L46 | REQUISITE | A: categorical. B: financial kill-switch | DONE | `per_turn_spending_usdc` ≥ 0 (`apps/buyer-api/src/buyer_api/main.py:98`); reserve of any positive price fails at cap 0; frozen ACC-090 zero-cap (`features/010-budget-degradation.feature`) |
| 7 | I15 | Pre-sign validate **network** — “valide rede, ativo, destinatário e valor” | L47 | REQUISITE | A: imperative. B: wrong-network signature = wrong-chain money | DONE | `EXPECTED_NETWORK = "eip155:84532"`; mismatch refused first-match order (`signer.py:57-62,256-257`) |
| 8 | I16 | Pre-sign validate **asset** — “valide rede, ativo, destinatário e valor” | L47 | REQUISITE | A: imperative. B: wrong-asset signature = worthless/wrong token | DONE | `EXPECTED_ASSET = 0x036C…CF7e` + strict `extra{name,version}` (`signer.py:57-61,254-255,260-261`) |
| 9 | I17 | Pre-sign validate **recipient** — “valide rede, ativo, destinatário e valor” | L47 | REQUISITE | A: imperative. B: wrong-recipient signature = funds to a stranger | DONE | `pay_to` compared to configured `SELLER_ADDRESS` (`signer.py:55-56,258-259`) |
| 10 | I23 | Validate access token on **each** backend route that starts tasks, configures cap or triggers the buyer — “valide o token de acesso em cada rota do backend que inicie tarefas, configure o teto de gasto ou acione o buyer” | L48 | REQUISITE | A: universal *cada rota*. B: auth boundary for all spend-triggering surfaces | DONE | Every buyer route takes `auth_dependency`: `POST /chat` (`main.py:734`), `POST /chat/tasks` (`:816`), `GET /chat/tasks/{id}` (`:882`), `GET/PUT /settings` (`:900,910`), `POST /admin/invites` (`:919`), `GET /admin/traces` (`:946`), `GET /sessions…` (`:983,1003`), `GET /traces` (`:1025`); ID-token-only pin (`auth.py:69-74`); API-Gateway JWT authorizer (`infra/src/stacks/buyer-lambda.ts:240`); live 401 probes §3.1 |
| 11 | I20 | Cognito **public signup disabled** — “cadastro público desabilitado” | L48 | REQUISITE | A: categorical. B: identity gate root | DONE | `selfSignUpEnabled: false` (`infra/src/stacks/cognito.ts:20`); published web config `VITE_PUBLIC_SIGNUP_ENABLED: "false"` (§3.1) |
| 12 | I24 | x402 clients query seller offers and pay **without** Cognito login — “Os clientes x402 devem conseguir consultar as ofertas do seller e pagar … sem login no Cognito” | L48 | REQUISITE | A: *devem conseguir*. B: inverse boundary — auth must not leak onto the paid routes | DONE | `SellerLambdaStack` HttpApi has **no authorizer** (Plan 52 D6, `infra/src/stacks/seller-lambda.ts:75`); live probe: all three 402s returned with no token (§3.1) |
| 13 | I21 | **Invite-only** access — “acesso somente por convite” | L48 | REQUISITE | A: categorical *somente*. B: closes the signup hole I20 opens | DONE | Admin invite endpoint (`POST /admin/invites`, `main.py:919-945`, Admins-group 403); operator bootstrap `scripts/bootstrap_admin.py`; invitation template (`cognito.ts:27-34`); Plan 55 |
| 14 | I22 | Frontend **requires login** — “Exija login no frontend” | L48 | REQUISITE | A: imperative *Exija*. B: UX-visible half of the auth boundary | DONE | Cognito login UI in tree (`apps/web/src/components/AuthScreen.tsx`, Plan 55; browser E2E Plan 57); published frontend serves the login-gated app (§3.1 web 200 + config). Audit used no credentials, so the signed-in paint itself was not re-probed |
| 15 | I4 | Seller: 3 routes protected by **x402 v2 on Base Sepolia** — “Proteja as três rotas com x402 v2 na Base Sepolia” | L44 | REQUISITE | A: imperative. B: core protocol duty | DONE | `x402Version: 2`, `network: eip155:84532` on all three live 402s (§3.1); `apps/seller-api/src/seller_api/main.py:58,696` |
| 16 | I5 | Each route announces its **fixed price via HTTP 402** — “Cada rota anuncia seu preço fixo via HTTP 402” | L44 | REQUISITE | A: imperative. B: price discovery is the x402 contract | DONE | Live amounts `10000`/`30000`/`20000` (§3.1); single price catalog `ROUTE_PRICES` (`main.py:69`) feeding both `/offers` and 402 `accepts` |
| 17 | I6 | Resource delivered **after valid payment** — “entrega o recurso após pagamento válido” | L44 | REQUISITE | A: imperative. B: fail-closed gate is the payment proof | DONE | Verify → handler → settle gate (`main.py:825ff`, handlers `:1002-1078`); confirmed settles recorded (Plan 65 §2, `presentation/data.md:34-37`) |
| 18 | F5 | Payment traverses the **x402 flow on a test network** — “O pagamento deve percorrer o fluxo x402 em rede de teste” | L5 | REQUISITE | A: *deve*. B: frames every money movement | DONE | Base Sepolia settles: tx `0xe6ff196c…a88e` (`presentation/data.md:35`), deployed-seller tx `0x81ca97ce…` (Plan 65 §2) |
| 19 | T1 | Implement the **three paid endpoints of one track** — “Implemente os três endpoints pagos de uma trilha” | L9 | REQUISITE (choice) | A: imperative. B: scope-defining duty; Compras track chosen | DONE | Compras track: `main.py:1002,1028,1056`; `README.md:307-313` |
| 20 | T5a | `GET /agregador/cupons` 0.01 — public coupons, validity, public rules | L25 | REQUISITE | A: table duty. B: competing-supplier route 1 | DONE | Handler `main.py:1002-1026`; live 402 amount `10000` (§3.1) |
| 21 | T5b | `POST /loja/cupons/aplicaveis` 0.03 — best coupon for cart+profile, subtotal after discount | L26 | REQUISITE | A: table duty. B: competing-supplier route 2 | DONE | Handler `main.py:1028-1054`; live 402 amount `30000` (§3.1); per-store subtotal (Plan 60) |
| 22 | T5c | `POST /entregas/cotacoes` 0.02 — freight+deadline for the informed CEP, finalist offers | L27 | REQUISITE | A: table duty. B: complementary route 3 | PARTIAL | Handler `main.py:1056-1078`; live 402 amount `20000` (§3.1). **Limitation:** only 3 CEPs known (`packages/sim-data/src/sim_data/postal_code_distance.py:2-6`); unknown CEP → 422 (`main.py:488-489,1071`; oracle `packages/shared-python/src/shared_python/oracle.py:893-894`) until the paused catalog slice. See G-05 |
| 23 | T4 | Prices are per-call **test USDC examples**; product/shipping prices in reais — “Os preços abaixo são exemplos por chamada, em USDC de teste. Use reais para os preços de produtos, passeios e fretes” | L9 | REQUISITE (adopted) | A: *são exemplos* (softened) + *Use reais*. B: pricing discipline; repo adopts the examples verbatim | DONE | 0.01/0.03/0.02 in `TOOL_PRICES_USDC` (`hooks.py:33-37`) and seller catalog; BRL prices in sim-data/oracle (`oracle.py:940`) |
| 24 | I7 | Buyer **compares** the offers — “O agente compara as ofertas” | L45 | REQUISITE | A: indicative duty. B: core agent behavior | DONE | Paid tools + profiles (`apps/buyer-api/src/buyer_api/tools.py`, `paid.py`); deterministic evaluator (Plan 04) |
| 25 | I8 | Buyer **chooses whether to buy** — “escolhe se compra” | L45 | REQUISITE | A: indicative duty. B: the buy/no-buy decision is the challenge thesis | DONE | BudgetGuard reserve-or-block before each paid tool (`hooks.py:251-259`); `commit_order` commits the chosen offer (`tools.py:69`) |
| 26 | I9 | Buyer **reports result and total spent** — “informa o resultado e o total gasto” | L45 | REQUISITE | A: indicative duty. B: user-visible accounting duty | DONE | Turn outcome carries `spend_total_usdc` = cap − ledger remaining (`main.py:366-389,433`); chat answer + commit widget |
| 27 | I10 | **Free publication** of price, coverage, update of each offer — “Publique gratuitamente preço, cobertura e atualização de cada oferta” | L45 | REQUISITE | A: imperative *Publique*. B: buyer-side discovery duty | DONE | `GET /offers` free (`main.py:956-971`); live body §3.1 lists route/price/coverage/`refresh:"static"` — “static” is the honest update value for the simulated catalog |
| 28 | F1 | Agent receives a task, **decides if buying is worth it** within the app-configured cap, uses the result to answer — “decida se vale a pena comprar uma informação ou um serviço e use o resultado para responder ao usuário” | L3 | REQUISITE | A: framing duty. B: product thesis | DONE | Chat front door + turn runner + paid tools (`main.py:734`, `turn_runner.py`); cap from settings snapshot (`main.py:745`) |
| 29 | F2 | Responsible for **both sides**: seller API + buyer agent with test wallet — “Você será responsável pelos dois lados da compra” | L3 | REQUISITE | A: responsibility statement. B: scope | DONE | `apps/seller-api`, `apps/buyer-api` monorepo (ADR 0004); both deployed (Plan 65 §2) |
| 30 | T2 | First two routes = **competing suppliers**; third = complementary info — “Os dois primeiros representam fornecedores concorrentes. O terceiro vende informação complementar” | L9 | REQUISITE (design) | A: definitional. B: decision structure the agent must exploit | DONE | Aggregator (all stores) vs per-store applicable coupons compete; shipping quote complements (`main.py:80` route catalog) |
| 31 | I11 | Cap configured **before execution**, in Advanced Options **or CLI** — “Configure o teto antes da execução em *Opções avançadas* ou por CLI” | L46 | REQUISITE (either/or) | A: imperative + explicit either/or. B: configuration surface duty | PARTIAL | UI/API leg DONE: settings panel outside chat (`apps/web/src/components/SettingsPanel.tsx`), `PUT /settings` (`main.py:910`), snapshot taken before the turn (`main.py:745`). **CLI leg absent** — no CLI surface found in `apps/buyer-api/src`. Either/or is satisfied by the UI leg; the missing CLI is recorded, not hidden. See G-03 |
| 32 | I12 | **Suggested** default 0.05 test USDC — “Sugestão de padrão: 0,05 USDC de teste” | L46 | SUGGESTION (adopted) | A: *Sugestão* — weakest duty form. B: sensible default; adopted verbatim | DONE | New-account default `per_turn_spending_usdc: float = 0.05` (`apps/buyer-api/src/buyer_api/stores.py:35`, Plan 59). Note: the PUT body field default `0.0` (`main.py:98`) is a patch-merge sentinel — absent keeps the stored 0.05 (`_present_or`, `main.py:248-252`) |
| 33 | I25 | **Manual deploy only — preference CDK/Terraform**, via console/CLI/IaC in terminal — “Publique a aplicação por deploy manual (preferencia por CDK ou Terraform)” | L49 | REQUISITE + PREFERRED (CDK) | A: *deploy manual* duty + *preferencia*. B: deployment discipline | DONE | CDK chosen: `infra/` (pinned CLI 2.1150.0, `infra/package.json`); manual runbook `README.md:262-296` (`cdk deploy --all` from terminal only) |
| 34 | I27 | Workflows for **lint, tests and build only** — “Use os workflows para lint, testes e build” | L49 | REQUISITE | A: imperative. B: positive half of I26's prohibition | DONE | `.github/workflows/ci.yml:22-71` — Lint (`lint.sh`), Test (`test.sh` under coverage), Build web; header :1-6 |
| 35 | F3 | Own GitHub repo from the start + workshop agent practices + publish on AWS — “Crie seu próprio repositório no GitHub desde o início, aplique as práticas … e publique a aplicação na AWS” | L5 | REQUISITE | A: imperatives. B: provenance duty | DONE | Repo `luiztosk/desafio-2` on GitHub; gauntlet practices adopted (`README.md:11-26`, ADR 0005); deployed on AWS us-east-1 (Plan 65 §2, Plan 73 §Main state) |
| 36 | I1 | Follow the **workshop workflows** — “Siga os workflows do workshop” | L43 | REQUISITE | A: imperative. B: process provenance | DONE | CI workflow mirrors workshop shape lint/test/build (`.github/workflows/ci.yml`); source link preserved in `README.md:325` (PoC) |
| 37 | I2 | Include **agent-code instructions** — “Inclua instruções para o agente de código” | L43 | REQUISITE | A: imperative. B: operability for reviewers/agents | DONE | `AGENTS.md` constitution, `.kilo/agent/*` + `.kilo/command/*`, `kilo.json` (`presentation/gauntlet.md:102-116`) |
| 38 | I3 | Config example with **fictitious values** — “um exemplo de configuração com valores fictícios” | L43 | REQUISITE | A: imperative. B: safe onboarding | DONE | `.env.example` — names + dummy/local values only, “never commit values” |
| 39 | P3 | **Fund the buyer wallet**: USDC + Base Sepolia faucet to the buyer's public address — “Selecione USDC e Base Sepolia, cole o endereço público do buyer e solicite os tokens de teste” | L56 | REQUISITE (step) | A: imperative steps. B: prerequisite for every settle | DONE | KMS wallet `0xc6df30cb…a31c42` funded 20.0 USDC (Plan 73); faucet procedure recorded (Plan 38 §5.2) |
| 40 | P4 | **Test the HTTP 402** on a route — “Teste o HTTP 402 em uma rota” | L57 | REQUISITE (step) | A: imperative. B: first-proof step | DONE | Live 402 probes today (§3.1); `apps/seller-api/tests/test_402_response.py`; `README.md:129-131` smoke |
| 41 | P5 | Complete a purchase with a **simple client** — “conclua uma compra com um cliente simples” | L57 | REQUISITE (step) | A: imperative. B: isolates facilitator risk before the agent | DONE | Host-seller settle tx `0xe6ff196c…` via CDP (Plan 65 §2; `presentation/data.md:34-37`); human-local smoke `--live` path (Plan 40 §7) |
| 42 | P6 | **Then** connect the tool to the agent — “Depois conecte a ferramenta ao agente” | L57 | REQUISITE (step order) | A: sequencing imperative. B: de-risking order | DONE | Production composition wires paid tools into the turn runner (`infra/runtime/buyer-api/app.py:69-83`); paid path proven (Plan 73: “minus ~0.05 settled”) |
| 43 | P2 | **If other custody**: explain who can sign + how access is audited — “Se usar outra custódia, explique quem pode assinar e como o acesso é auditado” | L55 | REQUISITE (conditional) | A: conditional duty. B: accountability fallback | DONE | Condition not triggered — preferred KMS custody is used (P1), and the signing permission is documented anyway (`kms.ts:12-17` comment + key policy). The smoke script's env-key path is the non-production exception flagged at I19/G-04 |
| 44 | V1 | Simulate **one endpoint on Base Mainnet** — “Simule um endpoint na Base Mainnet” | L61 | REQUISITE | A: imperative. B: economic-honesty duty (testnet $0 is not a business) | DONE | `docs/plans/53-unit-economics.md` §1–§2 prices all three routes as mainnet hypotheticals (exceeds the one-endpoint minimum) |
| 45 | V2 | Compare **two monthly volumes** — “Compare dois volumes mensais” | L61 | REQUISITE | A: imperative. B: scale sensitivity | DONE | Plan 53 §1 monthly table: 100 / 1,000 / 10,000 / 100k / 1M journeys |
| 46 | V3 | Compute **revenue, costs, result, break-even per query** — “calcule receita, custos, resultado e preço de equilíbrio por consulta” | L61 | REQUISITE | A: imperative. B: the viability answer itself | DONE | Plan 53 §1 (margin/call 90–97%), §4.2 break-even volumes (245/76/116 calls, 39 journeys on Lambda) |
| 47 | V4 | **Separate seller costs** (settlement, AWS, data) **from buyer costs** (queries, inference, custody) — “Separe os custos do seller … dos custos do buyer” | L61 | REQUISITE | A: imperative. B: two-sided honesty | DONE | Seller stack §4.1; buyer model regimes §4.3 (hosted chat vs bring-your-own-agent); custody in fixed footprint §5 (KMS $1/mo). Assembly spans §4–§5 — see §5 delta |
| 48 | V5 | Cite **sources, region, hypotheses** — “Cite fontes, região e hipóteses” | L61 | REQUISITE | A: imperative. B: reproducibility of the numbers | DONE | Plan 53 §8 (20 sources, accessed 2026-12-13), §7 LOW/MID/HIGH register, us-east-1 throughout |
| 49 | V7 | Worked example: CDP **1,000 free + $0.001 excess** (ref. 04/12/2026) — “franquia mensal de 1.000 liquidações e US$ 0,001 por excedente (referência de 04/12/2026)” | L63 | REQUISITE (use/credit) | A: example datum. B: anchors the facilitator line | DONE | Plan 53 §2 verified against CDP pricing/FAQ (accessed 2026-12-13): $0.001/tx beyond 1,000 free, gas included, $0 on testnet |
| 50 | V8 | Self-settlement alternative: estimate **L2 gas + L1 publication** — “Para liquidação própria, estime gás L2 e publicação na L1” | L63 | REQUISITE | A: imperative (conditional on self-settling analysis). B: completeness of the cost picture | PARTIAL | Total gas/settle estimated: 85,700 gas ≈ $0.00063 at snapshot, flip thresholds 0.072/0.151/0.230 Gwei (Plan 53 §2.1, §4.2). **Not itemized:** the L1-publication component inside that total is not split out. See G-06 |
| 51 | V6 | Demo purchases happen on **Base Sepolia** (viability is mainnet-simulated) — “As compras da demo acontecem na Base Sepolia” | L61 | REQUISITE (frame) | A: declarative frame. B: prevents testnet/mainnet confusion | DONE | Plan 53 header states testnet-vs-mainnet on every number; settles are Sepolia (F5) |
| 52 | D2 | README: clean-clone **environment setup + test** instructions — “instruções para configurar e testar a partir de um clone limpo” | L69 | REQUISITE | A: imperative. B: grader reproducibility | DONE | `README.md:65-234` §0 Clone and sync (`git clone`, `uv sync`, `.env.example`), host-native run + smokes, §Tests (`README.md:341-354`) |
| 53 | D4 | README: **manual deploy steps** — “passos do deploy manual” | L69 | REQUISITE | A: imperative. B: operability without CI | DONE | `README.md:262-301` — build-first, pinned CLI, bootstrap, `cdk deploy --all`, Cognito users outside CDK |
| 54 | D6 | README x402: **HTTP 402 offers of the 3 routes** — “ofertas HTTP 402 das três rotas” | L70 | REQUISITE | A: imperative (README content). B: primary protocol evidence | DONE | `README.md:129-131` expects 402 + `PAYMENT-REQUIRED`, amount `"10000"`; live-verified today (§3.1) |
| 55 | D8 | README access test: call buyer **without token → record HTTP 401** — “chame diretamente a API do buyer sem token e registre o retorno HTTP 401” | L71 | REQUISITE | A: imperative. B: auth evidence | DONE | `README.md:175-181` (app-layer `401 {"detail":"Missing bearer token"}`); live API-Gateway-layer 401s today (§3.1) |
| 56 | D1 | Deliver the **repository link** — “Entregue o link do repositório” | L67 | REQUISITE | A: imperative. B: delivery artifact | PARTIAL | Repo exists (`luiztosk/desafio-2`, F3) but `README.md` clone instructions use placeholder `git clone <repo>` (`README.md:70`) — the URL string itself is not printed in the README. See G-02 |
| 57 | D3 | README: **PR with workflow** evidence — “PR com workflow” | L69 | REQUISITE | A: terse imperative. B: proves CI ran on the delivery path | PARTIAL | `.github/workflows/ci.yml` triggers on `pull_request` (`ci.yml:9-13`); Plan 65 §1 records hosted-CI SUCCESS runs. **No PR-workflow record is assembled in the README** (one clause, `README.md:265`). See G-02 |
| 58 | D5 | README: how to run the app with **local services off** — “Indique como acionar a aplicação com os serviços locais desligados” | L69 | REQUISITE | A: imperative. B: deployed-shape operability | PARTIAL | Deployed endpoints exist and were probed today (§3.1), but the README documents local commands + deploy steps, **not a deployed-URL runbook** (no execute-api URLs, no “local off” curl sequence). See G-02 |
| 59 | D7 | README x402: **confirmed-purchase record** on Base Sepolia **with data delivered to buyer** — “registro de uma compra confirmada na Base Sepolia, com o dado entregue ao buyer” | L70 | REQUISITE | A: imperative (README content). B: end-to-end proof | PARTIAL | Full tx hash + amount in `presentation/data.md:34-37`; deployed-seller tx prefix in Plan 65 §2. **README itself carries no tx and no delivered-payload record** (`README.md:334` is one line). See G-02 |
| 60 | D9 | README access: confirm the no-token attempt **created no task, started no purchase** — “Confirme que a tentativa não criou tarefa nem iniciou compra” | L71 | REQUISITE | A: imperative. B: negative-evidence duty (no side effects) | PARTIAL | By construction: auth runs before any store/ledger touch (`main.py:11,819`) and frozen tests pin it. **No recorded no-side-effect observation is assembled in the README.** See G-08 |
| 61 | D10 | README access: repeat with **invited authenticated token**, show task running — “Repita o pedido com o token de uma conta convidada e autenticada e mostre a tarefa em execução” | L71 | REQUISITE | A: imperative. B: positive-path evidence | PARTIAL | Coordinator-verified deployed runs (Plan 73: `/chat` 200 tools execute, `POST /chat/tasks` 202 queued; README claims the 200 shape at `README.md:335`). **Audit made no tokenized call** (§3.1 boundary) and the README does not assemble the record. See G-08 |
| 62 | D11 | README wallet/budget: **custody form + signing permissions** — “forma de custódia, permissões de assinatura” | L72 | REQUISITE | A: imperative (README content). B: custody accountability | PARTIAL | System DONE (P1/I19 evidence: `kms.ts`, signer). **README delivery line does not name KMS custody or the restricted role** (`README.md:336`). See G-02 |
| 63 | D12 | README wallet/budget: records of an **authorized purchase and a blocked purchase** — “registros de uma compra autorizada e de outra bloqueada” | L72 | REQUISITE | A: imperative (README content). B: both branches evidenced | PARTIAL | Authorized: settle txs (F5/P5). Blocked: frozen ACC-016/ACC-087…090 + trace records. **Neither record is presented as such in the README.** See G-02 |
| 64 | D13 | README wallet/budget: identify the **cap configured outside chat** — “Identifique o teto configurado fora do chat” | L72 | REQUISITE | A: imperative (README content). B: makes I14 visible to a grader | PARTIAL | System DONE (I11: SettingsPanel + `PUT /settings`, Dynamo-backed). README shows the settings smoke locally (`README.md:209-212`) but the delivery section does not identify the outside-chat cap. See G-02 |
| 65 | D14 | README viability: **sources, hypotheses, cost/query, monthly result, break-even** at both volumes — “fontes, hipóteses, custo por consulta, resultado mensal e preço de equilíbrio nos dois volumes simulados” | L73 | REQUISITE | A: imperative (README content). B: economics evidence | DONE | By link with summary: `README.md:337` → Plan 53, which carries all five elements (V1–V5) |
| 66 | D15 | Record **request + cap + result per scenario** so a colleague can reproduce on AWS — “Registre o pedido, o teto e o resultado de cada cenário abaixo para que um colega consiga reproduzir-lo na AWS” | L75 | REQUISITE | A: imperative. B: reproducibility of the whole evidence set | PARTIAL | Records exist scattered: benchmark cases (`packages/shared-python/src/shared_python/cases.py:36-118`), frozen scenarios (§67–70), KPI table (`presentation/data.md`). **No per-scenario request/cap/result record is assembled in the README.** See G-02 |
| 67 | S3 | **Insufficient cap**: same request at 0.05 and 0.03; after spending 0.03 the extra 0.02 is **blocked before signing even if chat authorizes** — “deve ser bloqueada antes da assinatura, mesmo que o chat autorize gastar mais” | L80 | REQUISITE | A: categorical *deve ser bloqueada*. B: the cap-enforcement showcase scenario | DONE | Frozen ACC-016 exact shape (Plan 60/gauntlet audit) + `cap-0.05-completes`/`cap-0.03-blocks-shipping` cases (`cases.py:88-113`) + ACC-087…090 degradation (`features/010-budget-degradation.feature`); block happens at reserve, before any signing (`hooks.py:251-259`) |
| 68 | S1 | **Useful purchase**: show which paid data **changed the answer** — “Mostre qual dado pago mudou a resposta” | L79 | REQUISITE | A: imperative *Mostre*. B: value-of-information proof | DONE | `libre-first-purchase-coupon` PRIMEIRA30: R$ 208.25 → R$ 188.25 (`presentation/data.md:15`); frozen ACC-036 |
| 69 | S2 | Useful purchase: **change a condition**, explain when the competitor wins — “Altere uma condição do pedido e explique quando o concorrente passa a atender melhor” | L79 | REQUISITE | A: imperative. B: counterfactual honesty | DONE | Standard-vs-pickup pair flips freight usefulness/winner (`cases.py:36-53`; secondary effect `presentation/data.md:24-25`); label-vs-final-price flip in the statement's own example shape (L29) is reproduced by the oracle ranking |
| 70 | S4 | **Free data sufficient**: with balance+cap available, correct answer, **zero spend** — “o agente responde corretamente e gasta zero” | L81 | REQUISITE | A: declarative requirement. B: proves the agent does not buy reflexively | DONE | Frozen ACC-005 (`public_only`, zero paid calls, spend 0.00) in `features/001-checkout_flow.feature`; supporting ACC-051/052 |
| 71 | A4 | Track a **business KPI from baseline to agent result** — “Escolha um KPI de negócio e acompanhe esse indicador do cenário de partida até o resultado com o agente” | L87 | REQUISITE | A: imperative. B: business-outcome framing of the demo | DONE | Compras KPI *custo médio final por pedido*: R$ 204.27 (label baseline) → R$ 201.41 (agent), n=7 (`presentation/data.md:11-20`) |
| 72 | A8 | Resultado: compare KPI **same cases**, state **n, variation, contributing decision** — “compare o KPI … nos mesmos casos. Diga quantos casos usou, qual foi a variação e que decisão do agente contribuiu” | L91 | REQUISITE | A: imperatives. B: quantitative honesty | DONE | n=7, Δ −2.86 (−1.4%), contributor PRIMEIRA30 −R$ 20 (`presentation/data.md:15,20-25`; script Resultado beat) |
| 73 | A9 | Resultado: **identify simulated data** — “Identifique os dados simulados” | L91 | REQUISITE | A: imperative. B: anti-fabrication duty | DONE | Catalog labeled simulated on-slide and in `presentation/data.md:30` |
| 74 | A10 | Resultado: report **test-USDC spend separately** — “informe separadamente o gasto com consultas em USDC de teste” | L91 | REQUISITE | A: imperative. B: prevents mixing fake money with real cost | DONE | Real settle 0.01 USDC reported apart from AWS token cost ≈ US$ 0.23/suite (`presentation/script.md` Resultado; `data.md:38,52-53`) |
| 75 | A1 | **7 min/person: 6 presenting + 1 questions** — “7 minutos por pessoa: 6 de apresentação e 1 de perguntas” | L85 | REQUISITE | A: categorical timing. B: presentation contract | DONE | Timing map `presentation/README.md` (0:00–7:00 beats); timed script `presentation/script.md` |
| 76 | A3 | Guide: **problema → solução → resultado** — “Use problema → solução → resultado como guia” | L87 | REQUISITE | A: imperative. B: narrative spine | DONE | Deck stations + script beats follow 1′/2′/3′ (`presentation/script.md`) |
| 77 | A5 | Problema **1 min**: who decides what, KPI + initial value, today's decision — “Quem precisa tomar qual decisão? Apresente o KPI, seu valor inicial e como a decisão é tomada hoje” | L89 | REQUISITE | A: imperatives. B: problem framing | DONE | Problema station (0:20–1:20): buyer decides store/coupon/freight; baseline R$ 204.27 by label price (`presentation/script.md`) |
| 78 | A6 | Solução **2 min**: how agent improves KPI; example of supplier choice, when it buys via x402, **cap verified before authorizing** — “como a aplicação verifica o teto antes de autorizar o pagamento” | L90 | REQUISITE | A: imperatives. B: solution mechanism | DONE | Solução station (1:20–3:20) walks green/free → blue/paid fork, cap check before signing, PRIMEIRA30 example (`presentation/script.md`) |
| 79 | A7 | Resultado **3 min: demonstrate a request on AWS** — “Demonstre um pedido na AWS” | L91 | REQUISITE | A: imperative. B: live-proof moment | PARTIAL | Readiness DONE (published frontend + deployed APIs live today §3.1; coordinator-verified tokenized runs Plan 73). The demonstration itself is a presentation-time act — **not yet performed/recorded as delivered**. See G-01 (plan-B cover) |
| 80 | A12 | KPI-per-track table guidance (Compras = avg final cost/order incl. product+discount+freight) | L94-98 | GUIDANCE (adopted) | A: example table. B: picks the measurable | DONE | Compras KPI adopted verbatim in shape (`presentation/data.md:11-20`) |
| 81 | A11 | Perguntas **1 min**, open to the class — “Abra para a turma” | L92 | REQUISITE | A: imperative. B: closes the contract | DONE | Scheduled beat (6:20–7:00 map, `presentation/README.md`); Q&A reserve stations prepared |
| 82 | A13 | **Rehearse** the 6 minutes; app on AWS + test wallet ready — “Ensaie os seis minutos e deixe a aplicação na AWS e a carteira de teste prontas” | L104 | REQUISITE | A: imperatives. B: delivery reliability | PARTIAL | App/wallet ready (Plan 73; §3.1 today). Timed script exists; slide-check captures exist (`presentation/assets/checks-2026-12-15/`). **No timed-rehearsal record** found. See G-01 |
| 83 | A14 | **Plan B**: short video or screenshots — “Tenha um vídeo curto ou capturas de tela como plano B” | L105 | REQUISITE | A: imperative. B: demo-failure insurance | MISSING | `presentation/assets/README.md` lists the 5 desired shots as a TODO; the folder holds slide-check PNGs only — no `01-*.png`…`04-*.png`, no `demo.mp4`. See G-01 |
| 84 | A15 | Fictitious data + test USDC on Base Sepolia; **hide credentials/sensitive data** — “Oculte credenciais e dados sensíveis” | L106 | REQUISITE | A: imperative. B: secret-hygiene at presentation time | DONE | Prefixes-only hashes/addresses everywhere (`presentation/data.md:36`, Plan 65 §2); no values in repo/chat/PRs (Plan 41 §4) |
| 85 | A16 | If incomplete: show what works, the blocker, what was tried — “mostre o que funciona, o bloqueio e o que você tentou” | L107 | REQUISITE (conditional) | A: conditional imperative. B: honesty fallback | DONE | Condition handled by design: caveats register (Plan 65 §4), script “Nunca dizer” list, honest PARTIALs in this audit |
| 86 | A2 | Slides **optional** — “Slides opcionais” | L85 | OPTIONAL | A: *opcionais*. B: no duty | DONE | Deck exists anyway (`presentation/slides/index.html`, 10 stations) — optional exceeded |
| 87 | T3 | Three routes **may** run in a single AWS API — “As três rotas podem rodar em uma única API na AWS” | L9 | PERMITTED | A: *podem*. B: deployment freedom | DONE | Single seller API deployed (`SellerLambdaStack`, Plan 65 §2) |
| 88 | F4 | Business data **may be fictitious** — “Os dados de negócio podem ser fictícios” | L5 | PERMITTED | A: *podem*. B: freedom exercised + labeled (A9) | DONE | Simulated catalog 104 products/10 coupons, labeled simulated (`presentation/data.md:30`) |
| 89 | I28 | Testnet + facilitator **may be external** — “A rede de teste e o facilitador podem ser externos” | L49 | PERMITTED | A: *podem*. B: dependency freedom | DONE | External Base Sepolia + CDP facilitator used in production path (`main.py:610-641`) |
| 90 | I29 | **Optional** human MetaMask payment on the same x402 route, page hosted on AWS — “ofereça pagamento humano via MetaMask na mesma rota x402, com a página hospedada na AWS” | L51 | OPTIONAL | A: *Opcional*. B: explicitly non-gating | MISSING | No MetaMask surface in tree (only hit for “MetaMask” is L51 itself). Acceptable per class; recorded so the omission is a decision, not an oversight. See G-07 |

## 2. Priority ranking — the two keys, applied

**Key A (textual emphasis), strongest to weakest:** explicit prohibition
(*É proibido…*, L49) → exclusivity/universal imperatives (*Só o backend*,
*cada rota*, *somente por convite*) → plain imperatives (*valide, exija,
implemente, mostre, registre*) → *deve* duties → PREFERRED (*prefira*,
*preferencia*) → SUGGESTION (*Sugestão de padrão*) → OPTIONAL/PERMITTED.

**Key B (compliance criticality):** (1) money-safety gates — custody,
cap enforcement, pre-sign validation, deploy prohibition; (2) identity
boundary — Cognito gates and their inverse (seller open to x402
clients); (3) core x402 function; (4) configuration/deploy discipline;
(5) economic honesty; (6) evidence assembly in the README; (7)
scenario records; (8) presentation craft; (9) permitted/optional
extras.

The interesting collisions, resolved explicitly:

- **P1 (KMS) outranks plain REQUISITES** despite Key-A *Prefira*: a
  preferred control that guards real signing keys beats an ordinary
  duty on Key B. Rank 3, below only the *É proibido* deploy ban and the
  plaintext-key ban.
- **I24 (seller open without Cognito) ranks with the auth gates**
  (rank 12), not with features: over-applying auth to seller routes
  would break the mandated x402 client flow (L48) as surely as
  under-applying it breaks I23.
- **D-items (README records) rank below the systems they record.**
  A missing README paragraph does not make the buyer unsafe; it makes
  the delivery unproven to a grader. Hence 10 of the 16 PARTIALs sit
  in ranks 56–66, while ranks 1–14 contain exactly one PARTIAL (I19,
  the smoke-script exception).
- **A14 (plan-B media) is the only presentation MISSING** and still
  outranks the OPTIONAL MetaMask (rank 90): a *Tenha…* imperative with
  a live-demo failure mode attached outweighs an explicit *Opcional*.

## 3. Repo status — method and live probes

Status was verified against the tree at `main` `a48b1a2` on
2026-12-15 (branch `docs/compliance-audit-81`). Implementation claims
cite `file:line`; deployment claims cite plan records; three cheap
probes were re-run today (no token presented, no paid call made):

### 3.1 Live probes, 2026-12-15 (verbatim)

Published web — `GET https://desafio2-web-826373215570.s3.amazonaws.com/index.html`
→ **HTTP 200**. Its runtime config (`/config.js`) carries
`VITE_BUYER_API_BASE_URL: "https://rpgk8vk2td.execute-api.us-east-1.amazonaws.com"`
and `VITE_PUBLIC_SIGNUP_ENABLED: "false"`.

Buyer without token (API-Gateway JWT layer) — all three spend-triggering
routes answer **HTTP 401** `{"message":"Unauthorized"}`:
`POST /chat`, `PUT /settings`, `POST /chat/tasks` (probe bodies
`{"message":"probe"}` / `{}`). Note the two 401 layers: this deployed
shape comes from the gateway authorizer; the app-layer shape
`401 {"detail":"Missing bearer token"}` is the local-composition record
in `README.md:177`.

Seller without token (routes have no authorizer, by I24 design) —
`GET /offers` → **HTTP 200**:
`{"routes":[{"route":"/agregador/cupons","price_usdc":0.01,"coverage":"all_stores","refresh":"static"},{"route":"/loja/cupons/aplicaveis","price_usdc":0.03,"coverage":"per_store_cart","refresh":"static"},{"route":"/entregas/cotacoes","price_usdc":0.02,"coverage":"per_store_postal_code","refresh":"static"}],"currency":"USDC","network":"eip155:84532","seller":"0x965ce7380ef465177dBf3A0907C39f02Ff1A5e43"}`.
All three paid routes → **HTTP 402** with `PAYMENT-REQUIRED` header and
body `{"x402Version":2,"error":"Payment required","resource":null,"accepts":[{"scheme":"exact","network":"eip155:84532","asset":"0x036CbD53842c5426634e7929541eC2318f3dCF7e","amount":"10000|30000|20000","payTo":"0x965c…5e43","maxTimeoutSeconds":3600,"extra":{"name":"USDC","version":"2"}}],…}`
(amounts 10000 aggregator / 30000 store / 20000 shipping, probed
2026-12-15T15:59Z). No payment was signed or settled by this audit.

**Probe boundary (honest).** No authenticated buyer call was made (no
token was used), so D10/A7 rest on coordinator records (Plan 73) plus
code, not on an audit-run tokenized turn. The seller base URL was read
from the `SellerLambdaStack` CloudFormation output
(`SellerLambdaApiUrl`); the buyer base URL from the published web
config above.

### 3.2 Known limitations recorded, not rounded up

- **Catalog v2 has not landed** (paused): sim-data holds 104
  products / 10 coupons (`main` today). That is not itself a statement
  breach (no catalog-size duty exists), but its CEP facet is: only
  three CEPs resolve; any other CEP 422s (T5c/G-05).
- **MetaMask surface absent** (I29/G-07) — optional by class.
- **`docs/README.md` still marks Plan 06 “Missing — to be created”**
  while Plan 53 is the landed economics report (already noted in
  `README.md:337`). Flagged for the sweep slice (§5); this audit does
  not touch `docs/README.md`.

## 4. Gap list — every PARTIAL/MISSING as an actionable checklist

Sizes: **S** = tonight-sized (docs/capture, <1 session), **M** = one
slice, **L** = multi-slice/post-delivery program. “Tonight” = before
delivery/presentation; “post” = after, tracked as follow-up slices.

| ID | Gap (requisites) | Action | Size | When |
|---|---|---|---|---|
| G-01 | Plan-B media missing (A14); rehearsal/AWS-demo records thin (A7, A13) | Capture the 4 shots listed in `presentation/assets/README.md` (frontend home, completed chat order, settle-tx receipt `0xe6ff…a88e`, spend-cap refusal) with credentials hidden; optionally record the <60 s `demo.mp4`; log one timed rehearsal run | S | Tonight |
| G-02 | README delivery assembly (D1, D3, D5, D7, D11, D12, D13, D15): repo URL placeholder; no PR-workflow record; no deployed-URL/local-off runbook; no tx+delivered-data record; custody/permissions unnamed; authorized/blocked records unassembled; outside-chat cap unidentified; per-scenario request/cap/result records scattered | Rewrite `README.md` “Technical delivery” as a record, not pointers: repo URL, deployed URLs + local-off curls, tx hash + delivered-data snippet, no-token 401 + no-side-effect note, tokenized-task evidence pointer, KMS custody paragraph, authorized/blocked record pointers, cap-outside-chat pointer, scenario table (request/cap/result ×3). **Owner: sweep slice** (this audit must not touch `README.md`) | M (docs) | Tonight (sweep slice) |
| G-03 | No CLI leg for cap configuration (I11 either/or — UI leg satisfies the text) | Either document “UI/API only, CLI intentionally absent” in README, or add a thin operator CLI over `PUT /settings` | S (document) / M (build) | Document tonight; build post |
| G-04 | Smoke script reads plaintext `BUYER_PRIVATE_KEY` env (I19 exception path) | Keep production KMS-only; longer-term replace the smoke's env-key signer with a KMS/`--kms-key-id` path or short-lived credentials, and state the boundary in the README runbook until then | M | Post-delivery |
| G-05 | Unknown CEP → 422; only 3 CEPs resolve (T5c) | Land the paused catalog slice (CEP coverage beyond the 3 seeded codes) or document the seeded-CEP list as the demo contract in README | M (slice exists, paused) | Post-delivery |
| G-06 | L1-publication component not split from L2 gas (V8) | Add a half-page addendum to Plan 53 itemizing L1 blob/data-posting vs L2 execution inside the 85,700-gas settle | S | Post-delivery |
| G-07 | MetaMask human-payment surface absent (I29, OPTIONAL) | Explicitly defer: record the deferral decision; build only post-delivery if time remains | L | Post-delivery (optional) |
| G-08 | Access-test negative/positive records unassembled (D9, D10) | Attach to the G-02 README rewrite: the no-side-effect observation (401 before store touch + test pointer ACC-007 family) and the tokenized-task pointer (Plan 73 deployed record / trace). No new paid calls required for the pointers | S | Tonight (with G-02) |

Top-5 gaps by delivery risk: **G-02** (README evidence assembly — the
bulk of the PARTIALs), **G-01** (plan-B media — sole presentation
MISSING), **G-08** (access-test records), **G-04** (smoke-key custody
exception needs its boundary written down), **G-05** (CEP coverage
limits colleague reproduction, D15).

## 5. Prior-mapping delta — what Plans 41/65, README and gauntlet R1–R5 already covered

| Prior source | Already covered (credited, not re-derived) | Delta this audit adds |
|---|---|---|
| Plan 41 (`41-wrap-up-status.md`, 2026-12-12) | Merged state at PR #30; “no live settle yet” (its §2/§4); next steps incl. KMS signer slice (§3.4) and lint/complexity burndown | Superseded on settle (proven, Plan 65) and KMS payer derivation (landed: `derive_payer_address` wired in both production compositions — Plan 41's blocker is closed). Audit re-bases everything at `a48b1a2` |
| Plan 65 (`65-overnight-wrapup-2026-12-14.md`) | Deployed inventory (us-east-1), live 401/403 probes, settle **proven** ×2 (host + deployed seller), pending settings deploy / web publish, KMS completion as queue item 4 | Audit re-probes today (§3.1) and finds the pending items **done** (Plan 73: settings 200 cap 0.05, web published, KMS wallet funded, paid path proven). Plan 65's “zero-address payer default” caveat no longer describes the tree |
| `README.md` delivery section (`:331-337`) | One-line pointers: cloneable repo, 402 routes, 401→200 access shape, BudgetGuard, Plan 53 link | Audit shows the section is pointers, not records: 10 of 15 D-rows are PARTIAL *as README records* while the underlying systems are DONE (§1). This is the audit's main new finding class (G-02) |
| `presentation/gauntlet.md` R1–R5 (§1) | Clean mapping of L43/L49/L69–71/L57/L70/L77–81 to commands/evidence, incl. the ACC-005 correction for free-data proof | Audit extends coverage from those 5 clusters to all 90 requisites L1–108 (track design, budget configuration surface, custody wording, viability elements, full presentation beats) and re-verifies each pointer today |
| Plan 53 (`53-unit-economics.md`) | Full mainnet-hypothetical economics: per-route margins, CDP free-tier/excess, gas thresholds, LOW/MID/HIGH hypotheses, 20 cited sources | Audit confirms V1–V7 element-by-element against L61/L63 (including that Plan 53 exceeds the “one endpoint” minimum) and isolates the one nuance: L1-vs-L2 gas split not itemized (G-06). Also records that `docs/README.md`'s Plan 06 row (“Missing”) is stale vs the landed Plan 53 — sweep-slice fix |
| Plan 73 (`73-pause-state-2026-12-14.md`) | Deployed-stack inventory, KMS wallet funding (20.0 USDC), “paid path proven”, web S3 URL | Audit consumes it as the D10/A7 evidence base and re-probes the same surfaces live (§3.1) instead of trusting the snapshot |

**Net new findings beyond the priors:** (1) the README-records gap
class (G-02/G-08) — systems DONE, delivery text PARTIAL; (2) plan-B
media absent despite the assets README reading like a checklist
(G-01); (3) CLI cap leg absent (G-03, either/or satisfied by UI);
(4) smoke-script plaintext-key exception needs a written boundary
(G-04); (5) CEP coverage limit (T5c/G-05); (6) L1/L2 gas split nuance
(G-06); (7) stale Plan 06 row in `docs/README.md` (§3.2).

## 6. Gates and delivery

Docs-only slice: the Python gates are unaffected by construction
(this file is the only diff), but ADR 0005 still requires gate output,
not a summary. `./scripts/gates/check.sh` on this branch returned
**exit 0** (2026-12-15), verbatim summary:

```
===== gate summary =====
PASS test
PASS lint
PASS complexity
PASS deps
PASS duplication
PASS mutation
```

Challenge file, `docs/README.md`, and `presentation/**` were not
touched. Integration is PR-only; this slice never merges.

## 7. Recheck addendum (2026-12-15, against `main` `00f3ae7`)

Coordinator-requested re-verification after parallel slices landed
(catalog v2 PR #148, seed keywords #149, reseed #150, presentation
sweep #146; this audit merged as PR #147). Cheap probes re-run (no
token, no paid call): web 200; buyer `POST /chat` no-token 401;
seller `/offers` 200, aggregator 402, shipping with CEP `99999-000`
→ 402 (no 422).

| Item | Was | Now | Evidence |
|---|---|---|---|
| T5c / G-05 (CEP coverage) | PARTIAL | **DONE** (seller route) | `postal_distance_km` fallback: any valid CEP → deterministic 5–434 km (`packages/sim-data/src/sim_data/postal_code_distance.py`); seller uses it (`apps/seller-api/src/seller_api/main.py:51,546-552`); live 402 probe above. Residual nuance: `oracle.py` still table-only (benchmark-internal path, not the seller route) — noted for the re-freeze slice |
| A13 (rehearsal) | PARTIAL | PARTIAL (improved) | `presentation/timing.py` landed (PR #146); still no recorded timed run |
| A7 (AWS demo) | PARTIAL | PARTIAL (evidence improved) | PR #146 live captures (`pedido-9-login-live-r2.png`, `solucao-3-traces-ao-vivo-r2.png`); the demo act remains presentation-time |
| D1,D3,D5,D7,D9,D10,D11,D12,D13,D15 / G-02,G-08 | PARTIAL | **Fixed in the follow-up slice** | README “Technical delivery” rewritten as assembled records (repo URL, deployed endpoints + local-off runbook, tx `0xe6ff…a88e` + delivered-resource shape, both 401 layers + no-side-effect basis, KMS custody, authorized/blocked records, scenario table request·cap·result) |
| I11 / G-03 (CLI leg) | PARTIAL | PARTIAL (documented) | No CLI on `main` (either/or satisfied by UI/API); README now states the UI/API surface honestly |
| A14 / G-01 (plan B) | MISSING | **Fixed in the follow-up slice** | `presentation/assets/plan-b/` assembled from existing stills + honest index (no video, no fabricated tx screenshot; cap-refusal capture still absent — flagged in the index) |
| I19 / G-04, V8 / G-06, I29 / G-07 | PARTIAL/PARTIAL/MISSING | Unchanged | Smoke script and Plan 53 untouched since `a48b1a2` (empty diff); recorded planned slices stand (§4) |

New finding from the recheck: the catalog-v2 shipping-stakes change
(PR #148) moved the benchmark KPI — recomputed 2026-12-15 on the
current oracle (n=7): R$ 188.27 → R$ 185.67 (−R$ 2.60, −1.4%),
PRIMEIRA30 −R$ 18.20. `presentation/data.md` still carries the
2026-12-13 figures (201.41/204.27); the README scenario record uses
today’s recomputed numbers and flags the slide refresh as tracked
separately.
