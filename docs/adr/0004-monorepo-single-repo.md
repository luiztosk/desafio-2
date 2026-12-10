# ADR 0004 — Single monorepo with three deployables

**Status:** Accepted
**Context:** The challenge requires "one repository" with seller and buyer, plus
publication on AWS. Several options: single repo (monorepo), separate repos, or
a single monolithic deployable.
**Decision:** Single monorepo (`docs/plans/05-repo-improvement-plan.md`, §C.1)
with three deployables in separate folders: `apps/seller-api`,
`apps/buyer-api`, `apps/web`, and infra in `infra/`. Shared schemas in
`packages/shared-python` and simulated data in `packages/sim-data`.
**Consequences:**
- Satisfies "one repository" and allows sharing `OrderCommit`,
  `InvocationState`, oracle and profiles between buyer and benchmarks.
- Each deployable can be versioned/deployed independently in the future.
- Deploy is always manual via CDK (`npx cdk deploy --all`); CI/CD runs only
  `lint`/`test`/`build`/`cdk synth`, never deploy (§D.2).
