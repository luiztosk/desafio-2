# `docs/plans/07-web-ui-customer-profile.md`

Web UI (Vite + React, `apps/web`) — chat UI, Cognito Hosted UI login, `Opções avançadas` (Advanced options; task cap), and a **side menu with per-store `first_purchase` checkboxes**.

Status: draft. Closes the integration of `customer_profile` between the UI, DynamoDB, and `invocation_state`.

---

## 1. Context

The `customer_profile` (e.g. `{"first_purchase": ["libre_store"]}`) controls whether `first_purchase_only` coupons (e.g. `PRIMEIRA30` at `libre_store`) apply. Today the benchmark injects this profile via `case.metadata`. In production, the profile comes from the DynamoDB `user-settings`, written by the user through the UI, and is re-read fresh on each chat call and injected into `invocation_state.customer_profile` — never into `agent.state` (§A.2, §B.4, §C.3 of plan 05).

The user controls this profile through a **side menu with checkboxes, one per store**, checking the stores where they have already made their first purchase.

---

## 2. Customer profile flow (side menu)

```
1. User opens the side menu (e.g. "Perfil de compras" (Shopping profile) / "Minhas lojas" (My stores)).
2. The menu displays one checkbox per catalog store:
   [ ] ChinaStore   [x] TiendaLibre   [ ] LojasMara
   (label: "Já comprei nesta loja (primeira compra)" (I have already purchased at this store (first purchase)))
3. User checks/unchecks and saves.
4. The frontend sends PATCH /tasks/{id}/cap (or the dedicated /profile endpoint) with
   customer_profile = {"first_purchase": [checked stores]}.
5. The backend writes user-settings[user_id].customer_profile to DynamoDB.
   (same transaction/request that writes the postal code (CEP), if changed)
6. On the next chat message, the backend re-reads user-settings fresh from
   DynamoDB and injects invocation_state.customer_profile.
7. The checkout oracle reads inv.customer_profile when validating coupon_applies
   (oracle.py:coupon_applies).
```

Rules:
- Checked checkbox = the store is in the `first_purchase` list of the customer_profile.
- Unchecked checkbox = the store is removed from the list.
- Valid profile: a `dict` with an optional `first_purchase` key (a list of valid `store_scenario` values).
- Never written to `agent.state` — avoids drift between the session and DynamoDB.
- Never sent by the model/agent; it is user configuration, injected by the backend.

---

## 3. Web screens

| Screen | Responsibility |
|---|---|
| Login (Cognito Hosted UI) | `admin_create_user_only = true`; no public signup; invitation via admin. |
| Chat | Sends a message; receives the agent's `output`; shows the final `commit_order` and `spend_usdc`. |
| Side menu (profile) | Per-store checkboxes + save button → writes customer_profile to DynamoDB. |
| Postal code (CEP) / shipping | Postal code form + choice of pickup vs delivery (shipping_method). |
| `Opções avançadas` (Advanced options) | task_cap_usdc (task cap, written to the task-ledger by the backend before the run). |

---

## 4. Integration with the backend (apps/buyer-api)

Relevant endpoints (Cognito-protected):

- `POST /tasks` — creates a task, writes the cap to the `task-ledger` (pk=TASK#<task_id>), returns 202.
- `PATCH /tasks/{id}/cap` — updates the cap (only the backend controls it).
- `PATCH /profile` (new) — writes `user-settings[user_id]`: `user_postal_code`, `shipping_method`, `customer_profile`.
- `POST /tasks/{id}/run` — triggers the agent with `invocation_state` built from the fresh `user-settings`.

`invocation_state` built by the backend on each call (plan 05 §C.3 / §B.4):
```python
user_config = db.get_user_settings(user_id)  # fresh from DynamoDB
invocation_state = {
    "user_id": user_id,
    "task_id": task_id,
    "user_postal_code": user_config["user_postal_code"],
    "shipping_method": user_config["shipping_method"],
    "customer_profile": user_config["customer_profile"],  # {"first_purchase": [...]}
    "usage_limits": user_config["usage_limits"],
}
```

---

## 5. Simulated vs production

| Layer | Simulated (benchmark) | Production (buyer-api) |
|---|---|---|
| customer_profile | case.metadata.customer_profile | DynamoDB user-settings |
| user_postal_code | case.metadata.postal_code | DynamoDB user-settings |
| shipping_method | case.metadata.shipping_method | DynamoDB user-settings / UI form |
| task_cap | case.metadata.task_cap_usdc | task-ledger, written before the run |

---

## 6. Acceptance criteria

- [ ] Side menu displays a checkbox per store (`china_libre_mara`, `libre_store`, `mara_stores`).
- [ ] Checking/unchecking and saving writes `customer_profile` to the DynamoDB `user-settings`.
- [ ] The postal code and customer_profile are re-read fresh from DynamoDB on each chat and injected into `invocation_state`.
- [ ] `invocation_state.customer_profile` is never written to `agent.state`.
- [ ] The oracle validates `first_purchase_only` against `inv.customer_profile` (oracle.py `coupon_applies`).
- [ ] Smoke test: a user without a profile (empty list) cannot get the `PRIMEIRA30` coupon at `libre_store`; after checking TiendaLibre in the menu and saving, the coupon applies.

---

## 7. Links to the plans

- Plan 05 §A.2, §B.4, §C.3 — `customer_profile` in `InvocationState`; injection via DynamoDB; never in `agent.state`.
- Plan 05 §C.5 — the oracle reads `inv.customer_profile` for `coupon_applies`.
- Plan 05 §D.1 — DynamoDB `user-settings` keyed by `user_id`.
- Plan 05 §F step 7 — `apps/web` implementation.
