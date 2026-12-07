# `docs/plans/07-webui-perfil-cliente.md`

Web UI (Vite + React, `apps/web`) — chat UI, Cognito Hosted UI login, `Opções avançadas` (task cap), and a **side menu with per-store `first_purchase` checkboxes**.

Status: rascunho. Fecha a integração do `customer_profile` entre UI, DynamoDB e `invocation_state`.

---

## 1. Contexto

O `customer_profile` (ex. `{"first_purchase": ["tienda_libre"]}`) controla se cupons `first_purchase_only` (ex. `PRIMEIRA30` na `tienda_libre`) se aplicam. Hoje o benchmark injeta esse perfil via `case.metadata`. Em produção, o perfil vem do `user-settings` do DynamoDB, gravado pelo usuário através da UI, e é re-lido fresh a cada chamada de chat e injetado em `invocation_state.customer_profile` — nunca em `agent.state` (§A.2, §B.4, §C.3 do plano 05).

O usuário controla esse perfil por um **menu lateral com checkboxes, uma por loja**, marcando em quais lojas já fez primeira compra.

---

## 2. Fluxo do perfil de cliente (side menu)

```
1. Usuário abre o menu lateral (ex. "Perfil de compras" / "Minhas lojas").
2. O menu exibe um checkbox por loja do catálogo:
   [ ] ChinaStore   [x] TiendaLibre   [ ] LojasMara
   (label: "Já comprei nesta loja (primeira compra)")
3. Usuário marca/desmarca e salva.
4. O frontend envia PATCH /tasks/{id}/cap (ou endpoint dedicado /profile) com
   customer_profile = {"first_purchase": [lojas marcadas]}.
5. O backend escreve user-settings[user_id].customer_profile no DynamoDB.
   (mesma transação/request que grava o CEP, se houver alteração)
6. Na próxima mensagem do chat, o backend re-lê user-settings fresh do
   DynamoDB e injeta invocation_state.customer_profile.
7. O checkout oracle lê inv.customer_profile ao validar coupon_applies
   (oracle.py:coupon_applies).
```

Regras:
- Checkbox marcado = loja está na lista `first_purchase` do customer_profile.
- Checkbox desmarcado = loja removida da lista.
- Perfil válido: `dict` com chave opcional `first_purchase` (lista de `store_scenario` válidos).
- Nunca gravado em `agent.state` — evita drift entre sessão e DynamoDB.
- Nunca enviado pelo modelo/agente; é configuração do usuário, injetada pelo backend.

---

## 3. Telas do web

| Tela | Responsabilidade |
|---|---|
| Login (Cognito Hosted UI) | `admin_create_user_only = true`; sem cadastro público; convite via admin. |
| Chat | Envia mensagem; recebe `output` do agente; mostra `commit_order` final e `spend_usdc`. |
| Side menu (perfil) | Checkboxes por loja + botão salvar → grava customer_profile no DynamoDB. |
| CEP / entrega | Form de CEP + escolha retirada vs entrega (shipping_method). |
| Opções avançadas | task_cap_usdc (teto da tarefa, gravado no task-ledger pelo backend antes do run). |

---

## 4. Integração com o backend (apps/buyer-api)

Endpoints relevantes (Cognito-protegidos):

- `POST /tasks` — cria tarefa, grava cap no `task-ledger` (pk=TASK#<task_id>), retorna 202.
- `PATCH /tasks/{id}/cap` — atualiza teto (apenas backend controla).
- `PATCH /profile` (novo) — grava `user-settings[user_id]`: `user_cep`, `shipping_method`, `customer_profile`.
- `POST /tasks/{id}/run` — dispara o agent com `invocation_state` montado do `user-settings` fresh.

`invocation_state` montado pelo backend a cada chamada (plano 05 §C.3 / §B.4):
```python
user_config = db.get_user_settings(user_id)  # fresh do DynamoDB
invocation_state = {
    "user_id": user_id,
    "task_id": task_id,
    "user_cep": user_config["user_cep"],
    "shipping_method": user_config["shipping_method"],
    "customer_profile": user_config["customer_profile"],  # {"first_purchase": [...]}
    "usage_limits": user_config["usage_limits"],
}
```

---

## 5. Simulado vs produção

| Camada | Simulado (benchmark) | Produção (buyer-api) |
|---|---|---|
| customer_profile | case.metadata.customer_profile | DynamoDB user-settings |
| user_cep | case.metadata.cep | DynamoDB user-settings |
| shipping_method | case.metadata.shipping_method | DynamoDB user-settings / UI form |
| task_cap | case.metadata.task_cap_usdc | task-ledger, gravado antes do run |

---

## 6. Critérios de aceitação

- [ ] Menu lateral exibe checkbox por loja (`china_tienda_mara`, `tienda_libre`, `lojas_mara`).
- [ ] Marcar/desmarcar e salvar grava `customer_profile` no DynamoDB `user-settings`.
- [ ] CEP e customer_profile são re-lidos fresh do DynamoDB a cada chat e injetados em `invocation_state`.
- [ ] `invocation_state.customer_profile` nunca é gravado em `agent.state`.
- [ ] Oracle valida `first_purchase_only` contra `inv.customer_profile` (ouracle.py `coupon_applies`).
- [ ] Smoke test: usuário sem perfil (lista vazia) não consegue cupom `PRIMEIRA30` na `tienda_libre`; após marcar TiendaLibre no menu e salvar, o cupom se aplica.

---

## 7. Ligação com os planos

- Plano 05 §A.2, §B.4, §C.3 — `customer_profile` em `InvocationState`; injeção via DynamoDB; nunca em `agent.state`.
- Plano 05 §C.5 — oracle lê `inv.customer_profile` para `coupon_applies`.
- Plano 05 §D.1 — DynamoDB `user-settings` keyado por `user_id`.
- Plano 05 §F passo 7 — `apps/web` implementação.
