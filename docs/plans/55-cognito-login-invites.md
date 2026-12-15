# 55 — Cognito login + email invites + root-admin bootstrap (spec-only)

> **Status: SPEC-ONLY. No code in this document. APPROVED at human
> gate 2026-12-13** — Q1–Q7 answered (§8 records each resolution;
> §D2/§D4 carry the Q1/Q2 clarifications). Evidence base:
> `apps/web/**` + `apps/buyer-api/src/buyer_api/{auth,main}.py` +
> `infra/runtime/buyer-api/app.py` + `infra/src/stacks/{cognito,buyer-api,
> buyer-lambda}.ts` + `infra/src/main.ts` at branch base `053dda0`;
> `docs/plans/54-frontend-reevaluation.md` (Plan 54, PR #45 on
> `docs/frontend-reevaluation` — read via fetch; lands separately);
> `docs/plans/48-desafio1-stack-research.md` (Desafio-1 user-creation
> patterns, §1.6/§3.1.4); Gabriel Missio's
> `gabrielmissio/aws-agentic-app-starter` (`chatbot-frontend/src/lib/
> {auth,api,auth-steps}.ts`, `src/components/AuthScreen.tsx`,
> `infra/src/stacks/{auth,bff}-stack.ts`, read via GitHub API 2026-12-13);
> challenge statement pointers L46–48/L71 as quoted in Plan 54 §0.
> Authority: ADR 0005 (frozen human acceptance before coding; pinned
> gates are the only truth), Plan 54 P0-0/P0-1/D1–D2 (login mechanism +
> token persistence decisions this plan consumes and extends),
> Plan 30 (web UI contract + ACC-067…071 reservation).
> Scope law: the seller x402 surface stays **unauthenticated** (L48c);
> the buyer contract (`POST /chat`, `PUT /settings`, payloads, error
> taxonomy) is unchanged except the additive `POST /admin/invites`
> (§D5) and the backend `token_use` pin (§D2). **Zero-delta expected on
> ACC-001…071**; new behavior gets new ids (§4).

## 0. Human direction (2026-12-13, verbatim intent)

- Login via Cognito (and maybe Amplify), like Desafio-1.
- The frontend is rough in interface **flow**, not just CSS (Plan 54
  programme: login first, polish after — §6 slice C).
- Desafio-1 already used email invites (Plan 48 §1.6: pool with
  `selfSignUpEnabled: false`, users created by operator scripts
  `create-test-user.sh` / `invite-user.sh`, password never in the
  template).
- Add a **new env var for the first admin/root email** (named exactly
  `FIRST_ADMIN_EMAIL` in §D4; name-only in repo, value never in repo).
- Whenever the user store must be erased and re-set up (the human is
  unsure whether that means a DynamoDB users table or the Cognito
  pool — resolved in §D1: it is the pool), the invite can be re-sent.
- This root user can then send invites via the WebUI to other users
  and to the instructor (server-side admin enforcement, §D5).

## 1. Current state (evidence, file anchors at `053dda0`)

| Piece | State today | Anchor |
|---|---|---|
| Pool | Invite-only (`selfSignUpEnabled: false`), public client (`generateSecret: false`), **no groups, no email sign-in alias, no invitation template, no pinned `authFlows`, no `removalPolicy`/`deletionProtection`** | `infra/src/stacks/cognito.ts:14-20` |
| Gateway authorizer (both hosting variants) | APIGW HTTP API `HttpJwtAuthorizer`, issuer = pool JWKS URL, **`jwtAudience: [userPoolClientId]`**, identity source `$request.header.Authorization`; routes `POST /chat` + `PUT /settings` only | `infra/src/stacks/buyer-api.ts:81-117`, `buyer-lambda.ts:78-109` |
| App verifier (production composition) | `infra/runtime/buyer-api/app.py` `_verify_fn`: PyJWT + `PyJWKClient` JWKS, `audience=COGNITO_USER_POOL_CLIENT_ID`, `issuer` from pool env, `require exp/iss/aud` — **no `token_use` check**. `auth.py` default verifier still raises `NotImplementedError` (fails closed when no `verify_fn` injected) | `app.py:49-64`, `auth.py:42-45` |
| Auth dependency | `POST /chat` + `PUT /settings` require claims via factory-local `Depends(CognitoAuthorizer(...))`; `_require_sub` → 401 on missing/empty `sub`; auth runs before any store/ledger/runner touch (ACC-053…057 legs) | `main.py:246-300` |
| Identity-adjacent store | **No DynamoDB users table exists.** `user-settings` is per-account settings keyed by `user_id` = token `sub` (RETAIN); sessions are in-process records owned by `sub` | `infra/src/main.ts:33-39`, `stores.py` |
| Frontend auth | No login: raw bearer-token paste field, token in memory (`useState`), `Authorization: Bearer <t>` iff non-empty; 401 → fixed pt-BR copy. Declared-but-unused: `amazon-cognito-identity-js`, `axios` | `apps/web/src/App.tsx:61,198-205`, `apiClient.ts:40-43,104-105`, `package.json:12-13` |
| Tests | Buyer: pytest with fake `verify_fn` token map (`test_chat.py:33-55`). Infra: `tsc && node --test` (no jest runner in `infra/package.json`). Web: **no test harness** | `apps/buyer-api/tests/`, `infra/test/`, `apps/web/package.json` |

Consequences that shape the decisions below:

1. The challenge's *"token de acesso"* (L48b) collides with how both
   deployed layers are actually configured: the gateway pins
   `jwtAudience = [clientId]`, which is the **ID token's** `aud`
   claim. Cognito ID tokens also carry `cognito:groups` (and
   `email`); access tokens carry neither groups nor email. Any
   admin-group enforcement (§D5) is impossible on access tokens.
2. The backend accepts either token type today only because neither
   layer checks `token_use`. That is an accident, not a contract
   (Plan 54 §1.1 token-type trap; Gabriel's REST authorizer note,
   §D2).
3. There is no user-administration surface anywhere: no group, no
   invite path, no bootstrap. L48a ("invite-only") is satisfied by
   the pool flag alone, but nobody can *create* the first user
   except by hand in the console today.

## D1. Identity store truth + pool-reset story

**Recommendation: the Cognito user pool is the sole identity store.
No DynamoDB users table exists or is needed. "Erase and re-set up
the user store" = destroy/recreate the pool; re-bootstrap = rerun
the idempotent root-admin script (§D4).**

Evidence:

- `user-settings` rows are keyed by the Cognito `sub` claim
  (`build_invocation_state` maps `sub` → `user_id`, `auth.py:75-89`;
  `_require_sub`, `main.py:69-77`). It stores *settings*, never
  credentials, emails, or passwords. Deleting it would lose
  settings, not accounts — and it is `RETAIN`-policy (`main.ts:38`),
  so a `cdk destroy` does not even do that.
- Sessions are process-local (`InMemorySessionStore`, `stores.py`)
  and vanish on restart regardless of pool state.
- Desafio-1 agrees: the `usuarios` table there held *balances*
  keyed by Cognito user id, while account creation itself was
  Cognito + operator scripts (Plan 48 §1.6–§1.7). Gabriel's starter
  is explicit: the pool "holds every account: `cdk destroy`, or a
  replacement-forcing property change, takes them all with it"
  (`auth-stack.ts`).

Reset story (normative for slice A):

1. `CognitoStack` today pins **neither** `removalPolicy` **nor**
   `deletionProtection`. Slice A pins both: `removalPolicy: RETAIN`
   + `deletionProtection: true` (Gabriel default; also consistent
   with our RETAIN tables). `cdk destroy` then leaves the pool
   orphaned-but-intact — losing every account silently becomes
   impossible; an explicit human decision is required to delete a
   pool (turn `deletionProtection` off, then delete). Both props
   are CloudFormation-level settings: changing them is **not** a
   pool replacement (no user loss on the migrate deploy itself).
2. Deliberate pool recreation procedure: (a) operator removes
   `deletionProtection` + destroys/replaces `CognitoStack` (or
   deletes the pool via CLI after disabling protection); (b)
   redeploy stacks (gateway authorizer rebinds to the new pool id
   automatically via CDK outputs); (c) rerun
   `scripts/bootstrap_admin.py` (§D4) — idempotent, re-creates the
   root admin with a fresh invite; (d) root admin re-invites other
   users via the WebUI (§D5).
3. Known consequence, recorded not hidden: a recreated pool mints
   **new `sub` values**. Surviving `user-settings` rows (RETAIN)
   are keyed by the old subs and become orphaned: harmless (new
   users start from D5-default settings), but a "clean slate"
   operator may also clear `user-settings` deliberately. The spec
   does not automate that deletion — it is an operator step in the
   runbook (§D4), never a CDK `DESTROY` flip (the table-level
   RETAIN decision of Plan 25 D1 stands).

## D2. Token type: ID token everywhere

**Recommendation: the frontend sends the Cognito ID token; the
gateway stays as configured; the backend additionally enforces
`token_use == "id"` in `auth.py` (claims-level, unit-testable).
Operator pin-test (Plan 54 P0-0) runs before the slice-A deploy.**
**[Gate Q1, ADOPTED + human clarification (§8): the challenge's
"access token" = the Cognito/Amplify login JWT — x402 clients
never present validated tokens (payment flow only, L48c). The
login JWT pinned here is the ID token.]**

Evidence:

| Layer | Accepts ID token today? | Accepts access token today? | Anchor |
|---|---|---|---|
| APIGW HTTP API JWT authorizer | **Yes by construction**: ID token `aud` = app client id = the pinned `jwtAudience`. Signature/iss/exp validated by APIGW | Only if the access token's `aud` equals the client id (true with no resource server, but config-dependent and unverified for our pool) | `buyer-api.ts:81-88`, `buyer-lambda.ts:78-85` |
| Backend `_verify_fn` (PyJWT) | **Yes**: `audience=client_id` matches ID token `aud`; no `token_use` check | Also passes today (no `token_use` check) — the accident named in §1 | `app.py:49-64` |
| `cognito:groups` claim | **Present** (required by §D5) | **Absent** | Cognito token anatomy; Gabriel `bff-stack.ts:331-336` comment |

Gabriel's starter is the same shape from the other side: his REST
`CognitoUserPoolsAuthorizer` with no `authorizationScopes` is an
ID-token authorizer and *rejects* access tokens, so his frontend
sends `session.tokens?.idToken` with the mismatch explained in code
(`chatbot-frontend/src/lib/api.ts`). Our HTTP-API authorizer is more
permissive (audience-only), which is exactly why the pin must be
made deliberately in the app layer instead of inherited by luck.

Exact changes per component (slice A unless noted):

| Component | Change |
|---|---|
| APIGW JWT authorizer (both buyer stacks) | **None** to issuer/audience. One additive change: register `POST /admin/invites` under the *same* authorizer (§D5). If the P0-0 pin-test shows the deployed gateway rejecting ID tokens (it should not, per the table above), slice A stops and the audience config is re-decided at the gate — do not improvise at deploy time |
| Backend `auth.py` | After `verify_fn` returns claims, require `claims["token_use"] == "id"`; otherwise 401 (same `Invalid token` detail pattern, `auth.py:56-63`). Placed in `CognitoAuthorizer.__call__` — not in `app.py` — so the fake-`verify_fn` test seam covers it. Access-token claims in existing tests must gain `token_use: "id"` fixtures (test-only churn, no behavior change to ACC-053…057 semantics: still 401/no-side-effects) |
| Backend `_verify_fn` (`app.py`) | Unchanged (decode already pins iss/aud/exp/RS256) |
| Frontend (slice B) | Sends the `fetchAuthSession().tokens.idToken` string as the bearer token; the paste field is deleted (§D6) |
| Seller x402 surface | **Untouched** — no authorizer, no token (L48c) |

Migration order (the risk in the brief): because the gateway
accepts both token types by audience today, and the backend
enforces `id` only after slice A deploys:

1. **P0-0 pin-test (operator-run, before any deploy):** mint an ID
   token and an access token for a throwaway pool user; call the
   deployed gateway `POST /chat` with each; record accept/reject
   per layer in the slice handoff.
2. Slice A deploys: backend `token_use=="id"` enforcement +
   `/admin/invites` route + infra. From this moment the old
   paste-field-with-access-token path is dead — **intended**: the
   paste field is not a login (Plan 54 §0) and operators mint ID
   tokens from the same sign-in that mints access tokens.
3. Slice B deploys: frontend sends ID tokens. No gateway change
   is needed at any point if step 1 confirms the table above.

Reversing steps 2–3 (frontend first) is also safe against the
current backend (it accepts ID tokens today), but the normative
order is A-then-B so the `token_use` pin never sits in front of a
frontend that still sends access tokens.

## D3. Auth library: Amplify Auth (embedded), memory-held tokens

**Recommendation: `@aws-amplify/auth` v6 embedded sign-in
(Gabriel's exact shape), sign-in-only for our invite-only pool,
tokens held in React memory, config via Plan 54 runtime config.
Hosted UI and raw SDK rejected. The declared-but-unused
`amazon-cognito-identity-js` (and `axios`) are removed.**

Comparison against the three candidates:

| Criterion | Amplify Auth embedded (picked) | Raw `@aws-sdk/client-cognito-identity-provider` | Hosted UI redirect |
|---|---|---|---|
| Invite-only fit | `signIn` only; no sign-up form when pool flag mirrored (`isPublicSignUpEnabled`, Gabriel `lib/auth.ts`); first-login `NEW_PASSWORD_REQUIRED` handled inline via tested pure `routeSignIn` (`lib/auth-steps.ts`) | Same flows hand-wired: `InitiateAuth` + `RespondToAuthChallenge` chaining reimplemented, incl. refresh-token handling | Sign-up link absent when `selfSignUpEnabled: false`; PKCE code flow |
| Refresh / session | Built in (`fetchAuthSession` refreshes internally) | Manual refresh-token management in page code | Code exchange + manual refresh |
| Infra cost | None (pool-only config; **no Identity Pool, no browser AWS credentials** — Gabriel `lib/auth.ts` comment, asserted in his infra tests) | None | Pool domain + OAuth callback/logout URLs + branding limits; full-page redirect leaves the branded SPA mid-demo |
| Precedent | Gabriel starter (this challenge's own workshop author) **and** Desafio-1 (`@aws-amplify/ui-react` `Authenticator`, `hideSignUp` — Plan 48 §1.4) | None in either reference | None in either reference |
| Bundle/dead deps | Adds `aws-amplify` + `@aws-amplify/auth` (Gabriel pins both `^6.20.0`; we pin the exact resolved version per repo exact-pin policy). Deletes `amazon-cognito-identity-js` + `axios`. Net: one used auth dep replaces two dead ones | One SDK package, but all challenge/session logic hand-rolled | Smallest JS, largest infra + UX cost |

Normative points:

- **Flows:** `signIn(email, password)` → route **every** result
  (incl. challenge answers) through a pure `routeSignIn` function
  (Gabriel pattern, unit-tested without a browser — §5): signed-in
  → chat; `CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED` → new-password
  form → `confirmSignIn()` → re-route; any other step → named
  "unsupported step" error, never swallowed. **No MFA/TOTP branch**:
  the pool ships `mfa: OFF` (challenge scope; Gabriel §2.3 of
  Plan 54 agrees). No `signUp` call exists in the code at all.
- **Pool client config (slice A infra):** pin
  `authFlows: { userPassword: true, userSrp: true }`,
  `generateSecret: false` unchanged, on the existing client
  (`cognito.ts:17-20` today pins neither flow) — the same pair
  Desafio-1 pins (`api-stack.ts` `authFlows`, refetched 2026-12-13).
  Amplify prefers SRP when offered; `USER_PASSWORD_AUTH` is the
  documented fallback. Both are in-place client updates, no
  replacement.
- **Memory-only tokens:** Plan 54 §3.2/§3.3 already decided this —
  S3-website hosting has no CSP, so Amplify's default localStorage
  persistence is **not** adopted. Observable contract: tokens live
  in React state; a page reload returns to the sign-in screen (no
  silent restore). Mechanism note for slice B: Amplify v6's
  persistence configurability must be verified at implementation
  time (hold `fetchAuthSession` tokens in app state and clear
  Amplify's stored session on sign-out; if v6 cannot be kept
  memory-only, use a custom in-memory storage adapter). The
  *behavior* (reload ⇒ sign-in) is the frozen requirement, not the
  mechanism. Trade-off accepted: re-login per reload, no XSS-stealable
  token at rest.
- **Runtime config (Plan 54 P0-3):** `window.__APP_CONFIG__`
  (`config.js` written at deploy, Gabriel `lib/app-config.ts`
  pattern) supplies `VITE_COGNITO_USER_POOL_ID`,
  `VITE_COGNITO_USER_POOL_CLIENT_ID`, `VITE_BUYER_API_BASE_URL`
  (existing name, `apiClient.ts:36-38`), `VITE_PUBLIC_SIGNUP_ENABLED=false`.
  All values are public identifiers (Desafio-1 `config.json`
  precedent, Plan 48 §3.1.5) — no secrets, no region needed
  (Amplify derives it from the pool id; Gabriel passes none).
  Build-time `VITE_*` fallback stays for local dev only.

## D4. Root bootstrap: operator script + `FIRST_ADMIN_EMAIL`

**Recommendation: option (a) — an operator-run Python script
`scripts/bootstrap_admin.py` (boto3), reading the root email from
the `FIRST_ADMIN_EMAIL` env var. Option (b) (CDK `AwsCustomResource`
at deploy) is rejected. The `Admins` group is created by CDK
(slice A infra); the script only ever *uses* it.**

Why not CDK custom resource: the email is PII and would land in
the synthesized template / stack parameters visible to anyone with
read access; every redeploy must be carefully versioned to avoid
re-inviting (or failing on) an existing user; and it violates the
established pattern — Desafio-1 created users **outside CDK** by
`.env`-fed scripts precisely so the password/email never enter the
template (Plan 48 §1.6), and Plan 31 §5.5 already prescribes the
same shape for desafio-2 (`bootstrap_cognito.py` deferred there).

`FIRST_ADMIN_EMAIL` handling (normative):

- **Name exactly:** `FIRST_ADMIN_EMAIL`. Added to `.env.example`
  as a name-only line (`FIRST_ADMIN_EMAIL=`) with a comment.
  The **value** must never appear in the repo, templates, CDK
  context, tests, or logs — including this document (name only).
- **Read only** from the operator's shell env by
  `scripts/bootstrap_admin.py`. Never read by CDK synth, never by
  app code, never a stack parameter.

Script behavior (slice A deliverable, alongside backend tests):

```
dotenvx run -- uv run --no-env-file python scripts/bootstrap_admin.py --dry-run [--user-pool-id ID]
# env: FIRST_ADMIN_EMAIL (required), COGNITO_USER_POOL_ID (or --user-pool-id), AWS_REGION
# shell-export alternative: export the names in the operator shell instead of dotenvx
```

1. Resolve pool id: `--user-pool-id` → `COGNITO_USER_POOL_ID` env →
   `cdk-outputs.json` (`UserPoolId` output of `CognitoStack`,
   Desafio-1 `--outputs-file` pattern, Plan 48 §3.1.2). Missing →
   fail closed with a named message; never guess.
2. Verify the `Admins` group exists (`AdminListGroups`). Missing →
   fail closed: "deploy slice A infra first". The script never
   creates pool structure — CDK owns the pool shape.
3. `AdminCreateUser(Username=<email>, UserAttributes=[email,
   email_verified=true], DesiredDeliveryMediums=[EMAIL])` — **no
   `Password=`**: Cognito generates the temporary password and
   emails the invitation. The script never sees, prints, or logs
   any password.
4. `AdminAddUserToGroup(Admins)` — makes the invited user root.
5. Idempotency / pool-reset rerun: `UsernameExistsException` →
   `AdminGetUser` (read-back) → ensure group membership
   (`AdminAddUserToGroup` is safe to re-assert) →
   `AdminResetUserPassword` (Cognito emails a fresh temporary
   password; the account returns to `FORCE_CHANGE_PASSWORD`, so
   the next sign-in must set a new password). `sub` is preserved →
   any `user-settings` rows for the root survive a rerun.
   Delete+recreate is **not** the default path (new `sub` orphans
   settings); it exists only as an explicit operator action
   outside the script (`--recreate` is deliberately absent —
   pool-reset reruns must not silently rotate identity).
6. `--dry-run`: read-only resolution + prints the intended
   actions (create-vs-resend branch, group assertion) and exits
   without mutating calls. Nothing secret is printed in either
   mode (email is the operator's own input; still, output shows
   actions, not credentials — there are none to show).

Pool-reset rerun procedure (operator runbook, recorded here so the
reset story of §D1 is executable): redeploy `CognitoStack` (new
pool id in outputs) → export new `COGNITO_USER_POOL_ID` → run
`dotenvx run -- uv run --no-env-file python scripts/bootstrap_admin.py --dry-run` → run for real → root
receives a fresh invite email → signs in, sets password (§D6) →
re-invites everyone else via the WebUI (§D5). Each step is
operator-run; gates never call live Cognito (§5).

### D4.1 Invitation email template (gate Q2: polish within Cognito's format)

Cognito invitation emails are **HTML-subset, not markdown**: the
`userInvitation` template (`emailSubject` + `emailBody`) accepts
simple markup (`<br/>`, `<b>`, …) plus the `{username}` and
`{####}` (temporary password) placeholders — the exact format
Desafio-1 ships (`infra/lib/api-stack.ts:44-52` on
`fellow/luiz-henrique-desafio-1`, refetched 2026-12-13: pt-BR
subject, body lines joined with `<br/>`, `Usuário: {username}`,
`Senha temporária: {####}`, first-access password-change notice).
Gabriel's starter uses the same shape (`<br/>`-joined lines).

Normative for slice A (pool-owned, CDK `userInvitation` on
`CognitoStack` — portal-level config, no app code):

- Subject: pt-BR invitation subject naming the app (user-facing
  string; identifiers in prose stay English per repo rule —
  subject/body copy itself is end-user copy, exception class 2).
- Body (HTML subset): greets `{username}`, states an administrator
  created the account, shows the temporary password `{####}`,
  and states a new password is required on first sign-in.
  Username **is** the email (sign-in alias, §D3) — plain
  username+password invite per gate Q2; no app URL is hardcoded
  into the template (the deployed frontend origin is an operator
  deploy fact, not a pool constant; the invitee signs in at the
  WebUI they were told about).
- The same template serves bootstrap invites (§D4 script) and
  WebUI invites (§D5) — one format, one place to polish. Resend
  (`AdminResetUserPassword`, §D4 step 5 / §D5) reuses Cognito's
  temporary-password email path.

## D5. Admin invites via WebUI (`POST /admin/invites`)

**Recommendation: one additive backend route on buyer-api,
admin-group enforced server-side from the validated ID token,
Cognito calls behind an injected fakeable seam, least-privilege
IAM on the buyer role scoped to the pool ARN. UI hiding is
cosmetic only.**

### D5.1 Endpoint contract

| Aspect | Normative shape |
|---|---|
| Route | `POST /admin/invites` on the buyer app factory (`main.py`), registered on the APIGW HTTP API under the **same** `HttpJwtAuthorizer` in both buyer stacks. Seller stacks untouched (L48c) |
| Auth | Same `CognitoAuthorizer` dependency as `/chat` (401 before any work, ACC-053 pattern). Then: `"Admins" in claims.get("cognito:groups", [])` else **403** with the existing generic-detail style. Group membership is read **only** from validated claims — never from the request body, never from a client-decoded token |
| Request | Strict JSON (SettingsRequest precedent, `main.py:61`): `{"email": str, "admin": bool = false}`. Email format validated handler-side (single `@`, non-empty local/domain with a dot) → 422 generic; Cognito `InvalidParameterException` → 422 generic. `"admin": true` additionally places the invitee in `Admins`; default false |
| Cognito calls | Create: `AdminCreateUser(Username=email, UserAttributes=[email, email_verified=true], DesiredDeliveryMediums=[EMAIL])` (no password — Cognito-generated invite). If `admin`: `AdminAddUserToGroup(Admins)`. Resend on `UsernameExistsException`: `AdminResetUserPassword` (fresh temporary-password email, `FORCE_CHANGE_PASSWORD`) + group assertion if `admin` requested |
| Responses | `201 {"status": "invited", "email": <submitted>, "admin": bool}` · `200 {"status": "invite_resent", ...}` when the user already existed (idempotent re-invite, Desafio-1 `invite-user.sh` RESEND precedent) · `401` unauthenticated/no `token_use` · `403` non-admin · `422` malformed email · `500` generic for Cognito faults (client maps by status only, never raw server JSON — ACC-066/071 UI legs) |
| Seam | `CognitoAdmin` protocol in buyer-api (methods: `create_user(email) -> "created" \| "exists"`, `reset_password(email)`, `add_to_group(email, group)`), injected via `create_app(..., cognito_admin=...)`. Production boto3 impl wired in `infra/runtime/buyer-api/app.py` (lazy boto3 import, `signer.py`/`_dynamo_client_for` precedent). Seam `None` → endpoint fails closed (generic 500); importing buyer modules never imports boto3 at module load in tests |
| Audit logging | One structured line per attempt: inviter `sub` (from claims), `action=invites.create\|invites.resend`, outcome, and target **fingerprint** `sha256(email)[:12]` — correlatable without storing raw PII. Raw email is never logged together with any token, and never logged at all by this route (the response echoes the admin-submitted email for UI confirmation; logs don't). No token material in any log line, ever (L47 posture) |
| Abuse posture | Admin-only + gateway authorizer is the control; Cognito's own admin-create throttles bound volume. No additional rate limiter in this slice — recorded as accepted risk (§7), revisit if the pool ever faces untrusted admins |

### D5.2 IAM (slice A infra, both buyer stacks)

The buyer-payment role (`KmsStack`, shared by Fargate task role
and Lambda execution role per Plan 52) gains exactly:

```
cognito-idp:AdminCreateUser        ┐
cognito-idp:AdminAddUserToGroup    ├─ Resource: <pool ARN>
cognito-idp:AdminResetUserPassword ┘   (userPool.userPoolArn)
```

`AdminGetUser` is **not** granted to the app role (the backend
never needs it — existence is learned from the create attempt;
the bootstrap *script* runs under operator credentials, not this
role). Policy attached in both buyer stacks via the existing
`cognitoStack` prop (each stack already imports the pool);
seller roles get nothing. Splitting a dedicated invite role out
of the shared buyer-payment role is future hygiene, not slice A.

### D5.3 Frontend invite form (slice B, cosmetic gate)

Visible only when the signed-in ID token's (client-decoded,
**unverified**) `cognito:groups` contains `Admins` — pure UX
hiding (Gabriel `groups` badge pattern). Fields: email input,
"make admin" checkbox, submit. Success: fixed pt-BR copy per
status (`invited` / `invite_resent`); 403 (group revoked
mid-session) → generic no-permission copy; the backend 403/401 is
always the truth. The form never renders for non-admins, and its
absence is never relied on for security.

## D6. Frontend auth UX flow

**Recommendation: embedded sign-in screen in the existing SPA
(no router added), state-machine view switch (Gabriel
`AuthScreen` + `onAuthenticated` callback shape), memory-only ID
token in React state, backend 401 as the session-expired truth.**

States (slice B):

| State | Entry | Exit |
|---|---|---|
| `signIn` (boot state; no restore attempt — memory-only, §D3) | Page load; sign-out; API 401 handler | `signIn()` result routed by pure `routeSignIn` |
| `newPassword` | `CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED` | `confirmSignIn(newPassword)` → re-route |
| `authenticated` (today's chat/settings composition) | `routeSignIn` → signed-in | Sign-out button (`signOut()` + clear state → `signIn`); any API **401** → clear token, back to `signIn` with fixed pt-BR "session expired, sign in again" copy (transcript handling per existing ACC-071 legs: keep local transcript, never leak server detail) |
| `unsupported` (inline error) | Unrecognized challenge step | Back to `signIn` form with named error — never a dead screen |

Flow rules:

- The paste-token field (`App.tsx:198-205`) is **deleted**; the
  token-state plumbing it feeds (`apiClient` `token: string`
  parameter, `SettingsPanel` `resetEpoch`) is reused unchanged —
  the value now comes from `fetchAuthSession()` ID token held in
  `App` state, refreshed through Amplify's session API at send
  time within the page session subject to the §D3 mechanism
  verification. `apiClient.ts` request/error taxonomy is untouched.
- Route guarding is cosmetic (§D5.3): hiding chat behind
  `authenticated` state is demo hygiene; the gateway + backend
  401/403 remain the only enforcement (L71 script still passes
  with `curl` and no browser).
- Sign-up UI: **none** — no form, no link. `VITE_PUBLIC_SIGNUP_ENABLED=false`
  runtime flag mirrors the pool (Gabriel `isPublicSignUpEnabled`);
  the pool flag is the enforcement.
- Copy language: user-facing strings pt-BR (`index.html lang="pt-BR"`
  precedent); identifiers English (AGENTS.md language rule).
  401 copy changes from "verifique o token" (paste-field language)
  to login language ("sua sessão expirou…") — ACC-071's
  generic-error *property* is preserved, its copy evolves (§4).

## D7. Instructor posture — RESOLVED at gate (plain invite)

**Resolved 2026-12-13 (§8 Q2): plain invite, Desafio-1 style.**
The instructor is invited like any other user: username = email,
Cognito-generated temporary password mailed by the invitation
template (§D4.1), forced password change on first login, optional
`Admins` membership only if the inviting admin checks the box
(§D5, Q3). No read-only/demo account semantics, no backend flag —
recorded so no slice invents one.

## 4. Gherkin delta proposal (APPROVED at gate 2026-12-13, §8 Q6)

New file proposed: `features/008-cognito_login_and_invites.feature`,
ids continuing the freeze sequence (ACC-067…071 reserved by Plan 30
§8; features currently freeze through ACC-066). **Zero-delta on
every existing ACC** is expected and stated as a gate requirement:
ACC-053…057/066 semantics are preserved (401-no-side-effects,
per-account isolation); only test *fixtures* gain `token_use: "id"`
claims (§D2).

| Proposed id | Scenario (one line) | Maps to |
|---|---|---|
| ACC-072 | Unauthenticated `POST /admin/invites` → 401, no Cognito call made, no user created | L48b, L71 pattern |
| ACC-073 | Invited non-admin user `POST /admin/invites` → 403, no user created | L48a (invite-only: non-admins cannot mint accounts) |
| ACC-074 | Admin invites a new email → 201 invited; pool (fake seam) holds the user; invite sent via Cognito | L48a |
| ACC-075 | Admin re-invites an existing user → 200 invite_resent (idempotent; no duplicate, no error copy) | Human direction: re-send after reset |
| ACC-076 | Invited user's first sign-in is forced through new-password (`NEW_PASSWORD_REQUIRED`) before any `/chat` token is usable | L48a/L48b flow leg (frontend unit: `routeSignIn`; operator-verified live) |
| ACC-077 | Sign-out / expired session returns the UI to sign-in; chat unreachable without a fresh login (backend 401 remains truth) | L48b frontend leg |
| ACC-078 | Seller offer/payment routes remain reachable with no Cognito token (zero-delta guard; existing seller ACCs carry the detail) | L48c |

Human freezes (edits/approves) this file before slice A coding
starts (ADR 0005 item 3). The specifier does not write the
`.feature` file in this slice.

## 5. Test plan (no live Cognito in gates)

| Layer | Tests (slice) | Seam / harness |
|---|---|---|
| Backend unit | `token_use != "id"` → 401 no-side-effects (A); `/admin/invites`: 401 unauth / 403 non-admin / 201 create / 200 resend / 422 bad email / 500 on seam fault; inviter-groups read from claims only (body-supplied group ignored) (A) | pytest + fake `verify_fn` token map (extend `test_chat.py` pattern) + fake `CognitoAdmin` protocol double. ACC-053…057/066 regression suite unchanged in semantics |
| Bootstrap script | Dry-run prints intended actions, mutates nothing; exists-branch asserts reset+group calls; missing pool/group fails closed (A) | boto3 client injected/faked (script structured for a client factory seam); **no live calls** |
| Infra synth tests | `Admins` group resource exists; pool `deletionProtection`+RETAIN pinned; client flows pinned, no secret; pool `userInvitation` template pinned per §D4.1 (subject set, body carries `{username}` + `{####}` placeholders — gate Q2); `/admin/invites` route under JWT authorizer in both buyer stacks; IAM policy = exactly the 3 actions on pool ARN; seller stacks untouched (A) | Existing `node --test` infra harness (`infra/test/app-stacks.test.ts`, `lambda-stacks.test.ts` patterns) |
| Frontend unit | `routeSignIn` pure routing (signed-in / new-password / unsupported) (B) | **Slice B adds vitest** (pinned devDeps; Gabriel pattern, Plan 54 P1-4): pure-function tests only in B; component tests ride slice C if funded |
| Operator-run verification (NOT gates; human-runbook, §D4) | P0-0 token pin-test (ID vs access at gateway); bootstrap dry-run + real run; root sign-in + forced password change; WebUI invite to a second address; re-invite (resend); non-admin invite attempt → 403; L71 curl script (401 no-token, 200 invited token) on `/chat` **and** `/admin/invites`; pool-reset rerun rehearsal | Human session post-deploy; results recorded in slice handoff, never claimed as gate output |

Gate command is the existing pinned suite (`scripts/gates/check.sh`
family): behavior + mutation + coverage + CRAP<10 + import
direction. A model summary never replaces its output (ADR 0005).

## 6. Slice split (order + path-disjointness)

| Slice | Scope | Paths touched | Depends on |
|---|---|---|---|
| **A** | Pool hardening (group, deletion protection, aliases/template, client flows); `token_use` pin; `/admin/invites` backend + seam + runtime boto3 wiring; gateway route ×2 stacks; IAM; `scripts/bootstrap_admin.py` + tests (§5 A-rows) | `apps/buyer-api/**`, `infra/**` (incl. `infra/runtime/buyer-api/app.py`), `scripts/**`, `.env.example` | Human freeze of §4 + gate answers (§8). P0-0 run before deploy |
| **B** | Embedded Amplify login, `routeSignIn`, sign-out, session-expired → sign-in, admin invite form, runtime `config.js`, dead-dep removal + exact pins, vitest pure-function tests (§5 B-row) | `apps/web/**` only | §D2/D3/D5 contracts frozen here; **path-disjoint from A** → may run in parallel sessions once frozen. Deploy order: A before B (§D2 migration) |
| **C** | Plan 54 P1 polish: safe markdown, thinking indicator, composer ergonomics, welcome/suggestions (§D6 adjacent; Plan 54 P1-1/P1-2) | `apps/web/**` | After B (same paths, sequential by construction) |

Parallel-safety (plan 19 rules): A ∩ B = ∅ on files (contract
surface — `POST /admin/invites` shape, runtime-config keys, ID-token
choice — is frozen by this document, so neither slice waits on the
other's *code*). Shared-file watch-outs: root `pyproject.toml`/
lockfiles if slice A's boto3 usage needs a declared dep in the
buyer prod image (boto3 is already the runtime's lazy-import
precedent — `app.py`/`signer.py` — verify at build, don't add
speculatively); `features/` frozen before both. C shares
`apps/web` with B and therefore never parallel with it.

## 7. Risks & recorded trade-offs

- **R1 — Token-type mismatch at the deployed gateway.** Mitigated
  by the P0-0 operator pin-test *before* the slice-A deploy and
  the A-then-B order (§D2). Residual: if ID tokens are rejected
  by the deployed authorizer contrary to its config, slice A
  stops at the gate — the fix is a config decision, not a deploy
  improvisation.
- **R2 — Amplify v6 memory-only mechanism.** §D3 pins the
  *behavior* (reload ⇒ sign-in); if v6 cannot disable persistence
  cleanly, slice B uses the in-memory storage fallback. Either
  way the acceptance property (no token at rest, reload re-logins)
  is testable in the browser by the human.
- **R3 — Pool reset orphans settings.** New `sub`s strand old
  `user-settings` rows (§D1). Accepted: RETAIN stands, cleanup is
  an explicit operator step, never automatic deletion.
- **R4 — Invite-endpoint abuse surface.** An `Admins` member can
  mint accounts (that is the feature). Server-side group check +
  audit fingerprint logs are the controls; no rate limiter in
  slice A (Cognito throttles bound volume). Revisit if admins are
  ever delegated beyond the operator + instructor.
- **R5 — Shared buyer-payment role.** §D5.2 grants invite actions
  to the existing role (also KMS-sign + ledger). Least-privilege
  *within* the role is exact (3 actions, pool ARN); role-splitting
  is recorded future hygiene, not a slice-A blocker.
- **R6 — SCP unknowns unchanged.** This spec adds no new
  resource *types* beyond Cognito group/route/policy shapes the
  account already deploys (Plan 52 context). Diff review at
  deploy remains the human's cost gate (Plan 48 §3.1.7).

## 8. Human gate resolutions (2026-12-13) — DECIDED

All seven questions answered by the human. Disposition of each
specifier recommendation: **ADOPTED** (recommendation stands as
written), **HUMAN DIRECTION** (human-directed addition/clarification
beyond the original recommendation text), or **HUMAN OVERRIDE**
(recommendation rejected). **No question was overridden** — every
recommendation was adopted; Q1 adds a semantics clarification and
Q2 adds the §D4.1 template decision. These resolutions are frozen
inputs to slices A/B (§6) — changing any of them is a new gate
decision, not a coder improvisation. Human answers verbatim in the
annex below the dispositions.

- **Q1 — Token type (§D2): DECIDED — ID token. [ADOPTED +
  HUMAN CLARIFICATION]** Human clarification: the challenge's
  "access token" means the Cognito/Amplify **login JWT** (x402
  clients never present validated tokens; they use the x402
  payment flow only, L48c). Implementation pin stands: the login
  token sent is the Cognito **ID token** (the JWT carrying
  `aud`=client id + `cognito:groups`); backend enforces
  `token_use=="id"` (slice A), gateway unchanged, P0-0 pin-test
  remains a pre-deploy operator step.
- **Q2 — Instructor posture (§D7): DECIDED — plain invite.
  [ADOPTED default + HUMAN DIRECTION (email)]** Plain
  Desafio-1-style invite: username (email) + Cognito-generated
  temporary password, forced change on first login — standard
  internal pattern. No read-only/demo special casing. Human
  direction added: polish the invitation email within Cognito's
  template format (§D4.1: HTML-subset, Desafio-1 format) —
  specifier verified the format and pinned it; the original
  recommendation had left the template implicit.
- **Q3 — Admin grant on invite (§D5.1): DECIDED — yes. [ADOPTED]**
  The invite form carries the `admin: bool` option (root can mint
  a second admin from the WebUI).
- **Q4 — Auth library (§D3): DECIDED — Amplify. [ADOPTED]** v6
  embedded, exact pins, vitest added in slice B.
- **Q5 — Reload behavior (§D3/D6): DECIDED — memory-only tokens.
  [ADOPTED]** Accepted (re-login per reload) until security
  headers exist.
- **Q6 — Gherkin freeze (§4): DECIDED — approved. [ADOPTED]**
  `features/008-…` + ACC-072…078 as proposed; zero-delta stance
  on ACC-001…071 stands. The `.feature` file is written verbatim
  from §4 by the first coding slice (A) as part of its
  frozen-acceptance setup — this spec slice does not write it.
- **Q7 — Slice order (§6): DECIDED — approved. [ADOPTED]** A
  (backend+infra) and B (frontend) may run in parallel sessions
  post-freeze, path-disjoint; deploy A→B; C after B.

### Annex — human answers verbatim (2026-12-13, this session)

> q1: im thinking access token here means JWT/login token, since
> x402 clients wont use valitated tokens, only the x402 payment
> flow, so it must refer to cognito/amplify login token.
>
> q2: lets keep invite similar to desafio-1, so plain invite with
> username+password, company does this internally its pretty
> standard. but we can think about polishing email, now i don't
> remember if template can understand html, markdown, or what, but
> it does have a format we can see in desafio-1.
>
> q3: yes, on invite form.
>
> q4: amplify
>
> q5: ok
>
> q6: approved
>
> q7: good.

(Spelling preserved verbatim; substance recorded in the
dispositions above. Downstream effects: Q1 → §D2 clarification
paragraph; Q2 → §D4.1 + §D7 rewrite + §5 infra template assertion;
Q6 → slice A writes `features/008` at setup; Q3/Q4/Q5/Q7 → no
decision text changes, slices proceed as specified.)

## 9. Sources

- Challenge: `DONT-MODIFY-desafio-agentic-payments-x402.md:46-48,71`
  (via Plan 54 §0 quotes; file untouched).
- Ours: `infra/src/stacks/{cognito.ts:14-20,buyer-api.ts:52-117,
  buyer-lambda.ts:59-109}`, `infra/src/main.ts:25-39,71-104`,
  `infra/runtime/buyer-api/app.py:46-84`,
  `apps/buyer-api/src/buyer_api/{auth.py,main.py:246-300,stores.py}`,
  `apps/buyer-api/tests/test_chat.py:33-55`,
  `apps/web/{package.json,src/App.tsx:61,198-205,src/apiClient.ts:36-43}`,
  `.env.example` (names only), `features/007-chat_access.feature`
  (ACC-053…057, 066), `docs/plans/30-web-ui.md` §8 (ACC-067…071
  reservation).
- Plans: 54 (PR #45 — P0-0/P0-1, §3.2–3.4, D1–D2), 48 (Desafio-1:
  §1.4 Amplify + `config.json`, §1.6 operator-script user creation,
  §3.1.2/§3.1.4/§3.1.5); Desafio-1 invitation template + client
  flows refetched 2026-12-13 (`api-stack.ts:44-64` on
  `fellow/luiz-henrique-desafio-1`); 52 (Lambda variant + shared role),
  31 §5.5 (bootstrap-off-template), 25 D1 (RETAIN tables).
- Gabriel Missio (`gabrielmissio/aws-agentic-app-starter`, via
  GitHub API 2026-12-13): `chatbot-frontend/package.json`
  (Amplify ^6.20.0), `src/lib/{auth.ts,api.ts,auth-steps.ts}`,
  `src/components/AuthScreen.tsx`,
  `infra/src/stacks/{auth-stack.ts (Admins group, RETAIN +
  deletionProtection, invitation template), bff-stack.ts:331-336,
  426 (ID-token authorizer, group-gated admin routes)}`.
- No secret values, account ids, or email addresses appear in this
  document. `FIRST_ADMIN_EMAIL` is named, never valued.

## 10. Handoff

```
goal: spec-only — Cognito login + email invites + root-admin bootstrap (this doc, Plan 55)
acceptance: ACC-072…078 APPROVED at human gate 2026-12-13 (§8 Q6); features/008 written verbatim by slice A setup, zero-delta on ACC-001…071
diff: docs/plans/55-cognito-login-invites.md only (spec-only; no code)
gates: N/A (no gate claimed for a spec; verification = file anchors in §1/§9 re-checkable at 053dda0)
loops: 0
pending: slices A/B may start post-freeze (parallel, path-disjoint; deploy A→B); P0-0 operator pin-test before slice-A deploy; Plan 54 lands via PR #45 independently
risks: R1–R6 (§7); headline: token type is the load-bearing decision — ID token is forced by the groups claim + pinned jwtAudience, access token cannot carry admin enforcement
```

## 11. Slice A outcome (2026-12-13, appended by gauntlet_main)

Slice A (backend + infra + scripts) implemented under human authorization
2026-12-13 on branch `slice/cognito-login-backend`; delivered as a PR to
`main` (no merge, no deploy by the slice session). `features/008-…` was
written verbatim from §4 before coding (ACC-072…078; unbound in
`features/conftest.py`, so scenarios collect as explicit skips — backend
legs are proven by pytest at the public endpoint, per §5). Zero-delta on
ACC-001…071: the only existing-binding change is the §D2-mandated test
fixture churn (`token_use: "id"` in `features/steps/buyer_steps.py`
`CHAT_TOKENS` and allowed test mirrors). Decisions recorded during the
slice: seam `None`/faults fail closed with the spec'd generic **500**
(not 503); `MessageAction` omitted from `AdminCreateUser` (the boto3 enum
is `RESEND`/`SUPPRESS` only — the frozen §D4/§D5.1 call shape omits it and
the default sends the invite); no `signInAliases` (username **is** the
email, per §D4.1); strict body `extra="forbid"` (non-admin + extra keys
gets FastAPI 422 before the handler 403). Gauntlet: coder → cleaner
(1-line docstring) → architect PASS (deps 4 contracts KEPT) → hardender
→ QA PASS for slice-A scope. Loops: 1 (equivalent-mutant cause, resolved
by a 2-line behavior-preserving `invites.py` restructure). Final gates
(run by the principal, verbatim summary): all six PASS — test, lint,
complexity, deps, duplication, mutation (`survived=0 unchecked=0`).
Infra `npm test`: 73 passed. ACC-076/077 remain slice-B/operator legs;
ACC-078 proven as the zero-delta guard (seller surface untouched). No
live AWS/Cognito calls were made by any gate. **Deploy remains a
coordinator/human step**: P0-0 operator pin-test (§D2) before the
slice-A deploy, then update-on-top deploys (never destroy) — see the
slice handoff/PR for exact commands. KmsStack has no changes in this
slice (deploying it would be a no-op).
