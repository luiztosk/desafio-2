# 66 — CloudFront gaps: running the frontend without CloudFront

> **Status:** slice document for `slice/cloudfront-gaps-https-cors`.
> The coordinator brief is the human approval for this slice; nothing
> here re-opens the gate. **No deploy happens in this slice** (no AWS
> mutating calls; local synth/build/test only). **A manual post-merge
> deploy is required** for the CORS and CSP changes below to reach the
> live site (§5 runbook shape). This document records the gaps, what
> this slice fixes now, and what stays residual until CloudFront is
> allowed. English only (repo rule).

## 1. How the deployed frontend works without CloudFront today

- **CloudFront is denied in this account.** The fellowship-course
  account SCP denies `cloudfront:*` and `elasticloadbalancing:*`
  (Plan 52 header, lines 7–14; Plan 65 §2: "`WebStack` NOT deployed
  (CloudFront denied by SCP)"). So the CloudFront path in code is
  never deployed here.
- **The IaC shape exists but is not deployed.**
  `infra/src/stacks/web.ts` wires a private S3 bucket behind a
  CloudFront distribution with Origin Access Control
  (`S3BucketOrigin.withOriginAccessControl`, web.ts:31), an
  HTTPS redirect viewer policy (web.ts:32), a default root object
  (web.ts:34), and SPA `errorResponses` mapping 403/404 to
  `/index.html` with status 200 (web.ts:35–46), plus a
  `BucketDeployment` of `apps/web/dist` (web.ts:49–55). It has **no
  response-headers policy** today (see §4). None of this runs in the
  challenge account because the SCP blocks the distribution.
- **In practice the frontend is a manual public S3 bucket,**
  `desafio2-web-826373215570`, and it is used over HTTPS through the
  S3 **REST endpoint**
  (`https://desafio2-web-826373215570.s3.amazonaws.com/index.html`),
  not the plain-HTTP website endpoint (Plan 65 §4 caveat: "S3 website
  endpoint is HTTP-only … the published frontend is served over HTTPS
  via the REST endpoint object (`/index.html`)"). Plan 54 §1.8 called
  this a "manual S3 **website** bucket (public website endpoint)";
  that wording is **superseded by Plan 65 §4's REST-HTTPS practice**.
  The bucket object is the same either way; only the host used to
  reach it differs.
- **Runtime configuration rides in `/config.js`.** The page loads
  `/config.js` before the bundle (`apps/web/index.html`); it sets
  `window.__APP_CONFIG__` with **public identifiers only** — Cognito
  user-pool id, user-pool client id, region, and the buyer
  `execute-api` base URL (shape: `apps/web/.env.example`, read by
  `apps/web/src/lib/app-config.ts`, where runtime values win over the
  build-time dev fallback). `apps/web/src/apiClient.ts` resolves the
  API base URL from that runtime config (falling back to the
  same-origin `/buyer-api` Vite proxy in dev/preview only).
- **The browser calls the API directly.** `apiClient.ts` fetches the
  buyer HTTP API (API Gateway v2) with the Cognito ID token as a
  bearer token; the HTTP API's JWT authorizer validates it against
  the Cognito pool (`infra/src/stacks/buyer-lambda.ts:127–134`, the
  Fargate mirror in `buyer-api.ts`), then routes to the buyer Lambda,
  which calls the seller Lambda via `SELLER_API_URL`
  (buyer-lambda.ts:94). No CDN, ALB, or same-origin gateway sits in
  this path; API TLS comes from API Gateway's own certificate for
  `execute-api` hosts.
- **Why CloudFront is not required here.** Static hosting needs only
  an object store that serves bytes over HTTPS (the S3 REST endpoint
  does), and API TLS is terminated by API Gateway. Tutorials and
  Amplify-style defaults assume CloudFront because (i) the S3
  *website* endpoint is **HTTP-only** and cannot take a custom-domain
  certificate, so a nice domain + TLS on the website host needs a CDN
  or load balancer in front, and (ii) a **private** bucket reached via
  Origin Access Control only works through a distribution — direct
  REST reads of a private bucket return 403. Neither requirement
  applies to a public bucket read over its REST host.

## 2. Gap register

Each gap states the impact **in this challenge account** versus a real
production deployment, a mitigation **adoptable now, without
CloudFront**, and the **eventual fix** once CloudFront is allowed.

### (a) No response security headers on S3

- **Missing:** `Content-Security-Policy`, `Strict-Transport-Security`
  (HSTS), `X-Content-Type-Options`, and frame denial
  (`frame-ancestors` / `X-Frame-Options`) on the HTML and asset
  responses. S3 object responses carry only what is stored as object
  metadata; there is no response-header injection point on direct S3
  reads (Plan 54 §1.8 bullet 1).
- **Impact here:** a script-injection or clickjacking flaw in the SPA
  has no header backstop; nothing forces HTTPS for future visits.
  Real production: same exposure, but with regulated data and real
  users the missing headers are a compliance finding, not a footnote.
- **Adoptable now:** the interim **meta CSP** shipped by this slice
  (§3) — defense-in-depth for script/style/connect/img sourcing. A
  meta element cannot set HSTS, frame-ancestors, or reporting, and it
  vanishes if the HTML is replaced, so it is not a control (Plan 54
  §1.8). Per-object metadata can add `Content-Type` discipline, but
  still not a header policy.
- **Eventual fix:** a CloudFront **response-headers policy** on the
  distribution serving the bucket (the policy `web.ts` does not yet
  define — §4), carrying the full CSP, HSTS, `X-Content-Type-Options:
  nosniff`, and frame denial as real HTTP response headers.

### (b) HTTP-only website endpoint downgrade risk

- **Missing:** the S3 website host serves plain HTTP only and cannot
  present a TLS certificate for a custom domain.
- **Impact here:** anyone opening or sharing the website-endpoint URL
  gets an unencrypted page; credentials/tokens typed there cross the
  wire in clear. Real production: a standing downgrade/mixed-content
  trap next to the real origin.
- **Adoptable now (this slice):** **HTTPS-only CORS** (§3) — the HTTP
  website origin is removed from both buyer stacks, so the API no
  longer blesses that origin, and the REST HTTPS URL is the only URL
  to share. Optional operator step (§5): website routing rules can
  redirect the HTTP website host to the HTTPS REST host.
- **Eventual fix:** `REDIRECT_TO_HTTPS` on the distribution
  (web.ts:32 already) plus, if a custom domain is adopted, an ACM
  certificate at the edge (§2d).

### (c) Public-read bucket vs private bucket + OAC

- **Missing:** the manual bucket is public-read by construction;
  there is no Origin Access Control because there is no distribution
  to grant access through.
- **Impact here:** acceptable for a public SPA bundle that contains
  no secrets (§5: only `dist` + a public-identifiers `config.js` may
  ever be published; Plan 54 §1.8 records this as an explicit
  acceptance, "not an accident"). Real production: public-read is
  tolerable for a purely public static bundle too, but any private
  object placed in the bucket by mistake is world-readable, and
  listing/abuse controls are weaker.
- **Adoptable now:** publish discipline (§5) — only the built `dist`
  tree and a secrets-free `config.js` enter the bucket; never `.env`
  files or credentials. Bucket-policy hardening (deny non-REST-host
  reads where feasible) is an operator choice, not code in this
  slice.
- **Eventual fix:** deploy `WebStack` as written: private bucket,
  `S3BucketOrigin.withOriginAccessControl` (web.ts:31), bucket policy
  granting only the distribution's OAC.

### (d) No custom domain / ACM certificate

- **Missing:** the site answers only on the long
  `*.s3.amazonaws.com` host; there is no owned domain and no ACM cert
  bound to the frontend origin.
- **Impact here:** cosmetic/trust only — the URL is ugly and the
  origin name leaks the account id; TLS itself is provided by S3's
  service certificate on the REST host. Real production: no branded
  domain, no cert lifecycle of your own, harder cookie scoping.
- **Adoptable now:** none needed for security; share the REST URL.
- **Eventual fix:** custom domain + ACM certificate on the
  distribution (edge certificates must live in `us-east-1`), then
  repoint CORS origins and the CSP `connect-src` if the API also gets
  a custom domain (§4).

### (e) No SPA deep-link fallback on the REST endpoint

- **Missing:** direct navigation to a non-root path hits S3 REST,
  which returns an XML error (`NoSuchKey`/403) instead of
  `index.html`. The website endpoint supports an error document;
  the REST endpoint does not serve one as an SPA fallback.
- **Impact here:** low today — the app boots at `/` and navigates
  in-page (chat UI, no router deep links to share). Any future
  bookmark/refresh on a sub-path breaks. Real production: broken
  refresh/share links are a visible defect for any routed SPA.
- **Adoptable now:** keep all entry at `/index.html`; do not mint
  deep links. (A website-endpoint error document exists as an option,
  but routing users through the HTTP-only host reintroduces gap (b).)
- **Eventual fix:** the `errorResponses` in `web.ts:35–46` (403/404 →
  `/index.html`, 200) exist precisely for this; they take effect as
  soon as the distribution is deployed.

### (f) Single-region origin latency; no WAF/edge protections

- **Missing:** one `us-east-1` origin serves every visitor; there is
  no edge cache near users and no WAF/rate-limiting/bot controls at
  the edge.
- **Impact here:** the bundle is small and the audience is a grader
  on demand; latency is seconds-fraction, not a defect. Real
  production: global users pay transoceanic RTTs, and there is no
  edge layer to absorb abuse before it reaches the origin/API.
- **Adoptable now:** none required at this scale; hashed immutable
  assets (§2g) at least make repeat loads cheap against S3.
- **Eventual fix:** CloudFront edge caching (the distribution in
  `web.ts`) plus an optional WAF web ACL; API-side throttling stays
  with API Gateway either way.

### (g) Manual publish drift (bucket outside CDK)

- **Missing:** `desafio2-web-826373215570` is not created or managed
  by CDK — `WebStack` (web.ts) would create a *different*, private
  bucket + distribution, and it is not deployed. Publishes are manual
  uploads whose correctness (right build, right `config.js`, right
  cache headers) is operator discipline, not IaC.
- **Impact here:** drift risk is real: stale `index.html` pinning old
  hashed assets, a `config.js` pointing at a dead API id, or a
  forgotten upload. Real production: the same drift, multiplied by
  whoever has publish access; no audit trail from a stack revision.
- **Adoptable now:** the §5 runbook shape — `index.html` and
  `config.js` served **no-cache** (they are the mutable pointers),
  hashed `/assets/*` files served **immutable** with long max-age,
  publish only `dist` + public `config.js`, verify the served page
  after each publish.
- **Eventual fix:** deploy `WebStack`; its `BucketDeployment`
  (web.ts:49–55) makes the bucket content a pure function of the
  build, with distribution invalidation on `/*`.

### (h) Cost note (not a gap driver)

- S3-only serving costs pennies per month at this traffic level;
  there is no data-transfer or request surprise.
- **Impact here / production:** cost argues *for* the manual shape in
  the challenge account, not against it. Adding CloudFront later
  changes the bill modestly (requests + egress + optional WAF) —
  worth knowing, never a reason to keep or drop the CDN. Recorded so
  nobody re-litigates the gap list on price.

## 3. Fixes adopted in this slice (no CloudFront needed)

### 3.1 HTTPS-only CORS (deliberate behavior change)

The plain-HTTP website origin is removed from `allowOrigins` in both
`infra/src/stacks/buyer-lambda.ts` and its mirror
`infra/src/stacks/buyer-api.ts`, leaving the single HTTPS REST origin
`https://desafio2-web-826373215570.s3.amazonaws.com` (pinned in
`infra/test/lambda-stacks.test.ts`, exact-match/no-wildcard assertions
unchanged). **The HTTP website URL must no longer be shared or used**
— browsers on that origin will now fail CORS preflight against the
buyer APIs. That is the intended downgrade-closure for gap (b), and
it takes effect only after the post-merge deploy (§5).

### 3.2 Interim production meta CSP (defense-in-depth only)

`apps/web/vite.config.ts` gains a build-only Vite plugin
(`apply: 'build'`, so dev/HMR — which needs websockets and `eval` —
is untouched) that inserts the meta CSP into `<head>` before the
built asset scripts. The pinned literal is exactly:

```
default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'self'; connect-src 'self' https://cognito-idp.us-east-1.amazonaws.com https://*.execute-api.us-east-1.amazonaws.com; img-src 'self' data:; style-src 'self' 'unsafe-inline'
```

Honest limits (Plan 54 §1.8): a meta CSP **cannot** do
`frame-ancestors`, HSTS, or reporting, and it is **silently absent if
the served HTML is replaced** (e.g. a manual publish that overwrites
`index.html` with an older build). It narrows script/style/connect
sourcing for the page as built; it is not a substitute for the
response-headers policy in §4.

Two pinning notes:

- **`connect-src` execute-api wildcard is deliberate.** API Gateway
  generates the API id at deploy time, so the exact
  `execute-api` host cannot be known when the bundle is built; the
  browser learns the URL only at runtime via `/config.js`
  (`app-config.ts`, `apiClient.ts` above). The wildcard is therefore
  region-bounded — `https://*.execute-api.us-east-1.amazonaws.com`
  can connect only to API Gateway hosts in `us-east-1` — while the
  Cognito host is pinned exact. JWT authorization and the API's own
  CORS configuration still gate every call.
- **The Cognito host rides on the pool region, not on
  `VITE_COGNITO_REGION`.** The pool lives in `us-east-1` (Plan 52
  account context), and the web app ignores the configured region
  anyway: Amplify's `CognitoUserPoolConfig` has no region field, so
  Amplify derives the region from the user-pool-id prefix
  (`apps/web/src/lib/auth.ts` header: "`cognitoRegion` from runtime
  config is therefore NOT passed"). If the pool ever moves region,
  the CSP literal and the runtime `config.js` must change together.

Source `apps/web/index.html` stays CSP-free; the meta element exists
only in the production build output (asserted structurally by
`apps/web/src/production-csp.test.ts`, which reads the files rather
than importing the Vite config).

## 4. Residual risk after this slice, and the future path

**Unfixed by this slice (all CloudFront-dependent):** real security
response headers (gap a — HSTS, frame denial, `nosniff` still absent);
the HTTP website host still answers on plain HTTP unless the operator
adds a redirect (§5) — only its CORS blessing is removed; the bucket
stays public-read (c); no custom domain/certificate (d); no SPA
fallback on the REST endpoint (e); single-region latency and no
WAF/edge layer (f); manual-publish drift remains possible (g), now
with a runbook (§5) instead of tribal knowledge. These remain because
the account SCP denies `cloudfront:*` (Plan 52 header; Plan 65 §2) —
no code change in this slice can deploy a distribution, and this
slice authorizes no AWS mutation.

**Future path, when CloudFront is allowed:**

1. Deploy the existing `WebStack` (private S3 + OAC +
   `errorResponses`, web.ts:25–55) in an unrestricted account.
2. **Add a response-headers policy** — `web.ts` currently has none —
   carrying the §3.2 CSP as a real header plus HSTS,
   `X-Content-Type-Options: nosniff`, and frame denial
   (`frame-ancestors 'none'`); the meta CSP then becomes redundant
   and can be deleted.
3. **Repoint CORS origins** in both buyer stacks from the S3 REST
   host to the distribution domain (and later to a custom domain),
   and update the §3.2 `connect-src` pins if the API gets a custom
   domain.
4. Retire the manual bucket publish (§5) in favor of the
   `BucketDeployment` + invalidation in `web.ts:49–55`.

## 5. Manual publish runbook shape (documented only — not executed here)

For the post-merge deploy of this slice, and for every manual publish
until §4 happens. Commands are shown as shapes for the operator; this
slice executes none of them.

1. **Build:** `npm run build --prefix apps/web` → `apps/web/dist`
   (the production build now carries the §3.2 meta CSP; verify it is
   present in `dist/index.html` before publishing).
2. **Assemble the publish set:** the contents of `apps/web/dist`
   **plus** a `config.js` containing **public identifiers only**
   (Cognito pool id, client id, region, buyer `execute-api` base URL
   — the `apps/web/.env.example` keys). Never publish `.env` files,
   secrets, or credentials of any kind.
3. **Publish via the HTTPS REST path** to bucket
   `desafio2-web-826373215570` (S3 REST endpoint host
   `desafio2-web-826373215570.s3.amazonaws.com`) — **never via the
   plain-HTTP website endpoint alone**, which would silently serve
   the app over HTTP (Plan 65 §4).
4. **Cache discipline:** `index.html` and `config.js` go out with
   `Cache-Control: no-cache`; hashed files under `/assets/` go out
   immutable with a long max-age. The HTML/config are the mutable
   pointers; the hashed assets are not.
5. **Verify:** load the REST URL, confirm the meta CSP is in the
   served `<head>`, sign in, and run one chat turn end-to-end (this
   also proves the HTTPS-only CORS from §3.1 against the newly
   deployed buyer stacks).
6. **Deploy order for this slice:** deploy the buyer stacks first
   (so CORS preflight allows the HTTPS origin), then publish the web
   build; publishing the new bundle against the old CORS would still
   work (the HTTPS origin was always allowed), but the reverse order
   — old bundle on the website origin against new CORS — breaks, by
   design.
7. **Optional operator note:** S3 website-hosting routing rules can
   redirect the HTTP website host to the HTTPS REST host, closing
   gap (b) at the host level. Optional because the REST URL is the
   only URL to share; belt-and-braces if the old URL has ever been
   handed out.

## 6. References

- SCP denial + account context: Plan 52 header (lines 7–14, 38–44).
- "No security headers possible" + meta-CSP interim limits: Plan 54
  §1.8 (lines 225–266); superseded "website bucket" wording → Plan 65
  §4 REST-HTTPS caveat.
- Deployed-shape record (`WebStack` NOT deployed, manual S3, REST
  HTTPS): Plan 65 §2 (web/infra bullets) and §4.
- IaC shape awaiting an allowed account: `infra/src/stacks/web.ts`
  (OAC line 31, HTTPS redirect line 32, SPA `errorResponses` lines
  35–46, `BucketDeployment` lines 49–55); no response-headers policy
  exists there yet.
- JWT authorizer + CORS surface: `infra/src/stacks/buyer-lambda.ts`
  (CORS lines 106–124, authorizer lines 127–134), mirrored in
  `infra/src/stacks/buyer-api.ts`.
- Runtime config: `apps/web/index.html` (`/config.js` script),
  `apps/web/.env.example`, `apps/web/src/lib/app-config.ts`,
  `apps/web/src/apiClient.ts`; region derivation ignoring
  `cognitoRegion`: `apps/web/src/lib/auth.ts` header comment.
- This slice's code/tests: `apps/web/vite.config.ts` (build-only CSP
  plugin), `apps/web/src/production-csp.test.ts`,
  `infra/test/lambda-stacks.test.ts` (pinned buyer
  `CorsConfiguration`).
