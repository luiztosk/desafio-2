# Plan B — stills if the live AWS demo fails

Assembled 2026-12-15 from **existing evidence captures only** (no new
recording, no fabricated media). If the live demo fails, walk these
stills in order and narrate the same beats as `../script.md`.

| File | What it shows | Source capture |
|---|---|---|
| `00-login-gate.png` | Cognito login form (empty fields — no credentials visible) | `apps/web/evidence/p2-1/after-login-1280x800.png` |
| `01-frontend-home.png` | Published chat UI, empty state, signed-in session | `apps/web/evidence/p2-1/after-empty-1280x800.png` |
| `02-chat-order.png` | Completed order: Loja TiendaLibre, PRIMEIRA30 applied, `task-ok-1` | `apps/web/evidence/p2-1/after-populated-1280x800.png` |
| `03-error-retry.png` | Generic error/retry state (this is a transport error, **not** a spend-cap refusal) | `apps/web/evidence/p2-1/after-error-1280x800.png` |
| `04-solution-slide.png` | Solution slide with the green/free → blue/paid diagram (slide capture, not app UI) | `presentation/assets/checks-2026-12-15/solucao-3-traces-ao-vivo-r2.png` |

**Honest gaps in this plan B** (recorded, not dressed up):

- No `demo.mp4` was recorded; the stills above are the fallback.
- No Basescan receipt screenshot: the settle proof is the transaction
  record itself (`README.md` “Technical delivery” → x402 integration).
- No true spend-cap-refusal capture exists yet: the blocked-purchase
  proof is the frozen scenario record (ACC-016 / ACC-087…090) cited in
  `README.md`, not a screenshot. `03-error-retry.png` must not be
  presented as that proof.

Redaction: every still here was visually checked — no wallet keys, no
emails, no tokens are visible (login fields are empty).
