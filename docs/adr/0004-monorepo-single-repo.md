# ADR 0004 — Monorepo único com três implantáveis

**Status:** Aceito
**Contexto:** O desafio exige "um repositório" com vendedor e comprador, mais
publicação na AWS. Várias opções: repo único (monorepo), repos separados, ou
um único deployável monolítico.
**Decisão:** Monorepo único (`docs/plans/05-repo-improvement-plan.md`, §C.1)
com três implantáveis em pastas separadas: `apps/seller-api`,
`apps/buyer-api`, `apps/web`, e infra em `infra/`. Schemas compartilhados em
`packages/shared-python` e dados simulados em `packages/sim-data`.
**Consequências:**
- Satisfaça "um repositório" e permite compartilhar `OrderCommit`,
  `InvocationState`, oracle e perfis entre buyer e benchmarks.
- Cada implantável pode ser versionado/deployado independentemente no futuro.
- Deploy é sempre manual via CDK (`npx cdk deploy --all`); CI/CD roda apenas
  `lint`/`test`/`build`/`cdk synth`, nunca deploy (§D.2).
