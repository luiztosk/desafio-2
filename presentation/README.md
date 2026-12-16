# Presentation — Agentic Payments na AWS

Client-facing deck for a 7-minute pitch (6 min + 1 min Q&A), per the
challenge statement (`DONT-MODIFY-desafio-agentic-payments-x402.md` §
"Apresentação"): **problema 1′ → solução 2′ → resultado 3′ → perguntas 1′**.

Language: slides and script in **pt-BR** (audience language of the
enunciate/demo data). Flip `lang` in `slides/index.html` and translate
`script.md` if presenting in English.

## Run it

Zero dependencies, works offline from a plain file or any static server:

```bash
python3 -m http.server 8000 --directory .
# open http://localhost:8000/presentation/slides/
```

Serve from the repo root: the deck stylesheet imports design tokens
outside `slides/` (`../../../design/identity/tokens.css`), which 404s
when serving from `slides/` alone.

Controls: `→` / `Space` / click — advance (fragments first, then station) ·
`←` — back · `O` / `Esc` — overview map · `S` — speaker notes panel ·
`Home`/`End` — first/last. Hash routing (`#/3`) deep-links a station.
Print stylesheet stacks all stations for PDF handout.

## Files

| Path | What |
|---|---|
| `slides/index.html` | The deck (10 stations on one zoomable canvas) |
| `slides/assets/deck.css` | Design system (dark ink, Base blue + gold, serif display) |
| `slides/assets/deck.js` | Camera engine (impress-style transforms, fragments, notes, hash) |
| `AGENT.md` | Operating instructions for agents editing `presentation/` (caps, excerpts, screenshots) |
| `script.md` | Timed speaker script — bullet points per station |
| `timing.py` | Timed-script estimator (`--wpm`, `--no-fail`, `--selftest`): `python3 presentation/timing.py` |
| `gauntlet.md` | Agent-gauntlet audit companion (recounts, R1–R5 mapping, speaker beats) |
| `data.md` | Every number on the slides + its source (audit trail) |
| `research/trends.md` | 2026 presentation-trend research behind the format choices |
| `assets/` | Plan-B media (video/screenshots) — see `assets/README.md` |

## Timing map (enunciate)

| Time | Station | Slide beat |
|---|---|---|
| 0:00–0:20 | Título | Hook: a melhor oferta toda vez (Sêneca) |
| 0:20–1:20 | Problema (#/2) | Cupons e Frete: um jogo de azar — como é hoje (cupons na sorte, frete no fim); KPI custo médio final/pedido; card: média Z Nano-M R$ 2.097,50 (oráculo, 20 casos) |
| 1:20–3:20 | Solução (#/3) | Diagrama do fluxo (product_catalog grátis → loja específica? → caminho exato / melhores ofertas → apresentar); teto verificado antes de assinar |
| 3:20–6:20 | Resultado (#/4) | Demo AWS + KPI com ferramentas pagas R$ 185,67 vs sem ferramentas R$ 188,27; Galaxy S25 −R$ 585,32; tx real 0xe6ff…a88e |
| (reserva) | Bench 0,05 (#/5) | Bench 0,05 USDC (todos os braços): Z-oráculo R$ 2.097,50; Z 16/20, AB 20/20 (R$ 2.025,79), FULL 18/20 (R$ 1.931,32); oracle_best R$ 1.767,96 (−R$ 329,54) |
| (reserva) | Bench FULL (#/6) | Bench FULL (todos os tetos): 0,05 → 18/20; 0,10 → 20/20 (R$ 1.812,79); 0,20 → 20/20 (R$ 1.802,20); oracle_best R$ 1.767,96 |
| (reserva) | Como (#/7) | Gauntlet horizontal: Specifier → Human freeze → Coder → Cleaner (CRAP < 10) → Architect → Hardender (mutmut survived=0) → QA clean-context → Human sign-off; Merge (coordinator) fecha o loop; engraving ao lado |
| (reserva · perguntas) | Mutação I–II (#/8–9) | 2 slides: operadores/expressões/constantes (signer) → quais testes escrever? (_29 morto pelo teste endurecido); 764 → 3.944 kills, 0 sobreviventes (Plan 74 §3.2) |
| (fechamento) | ROI código (#/10) | E se pagássemos a API? Tabela OpenRouter por modelo + benchmark ≈ US$ 0,23 |
| (fechamento) | ROI operação (#/11) | Rodar custa centavos; breakeven ~39 jornadas/mês; próximo passo KMS/mainnet |
| 6:20–7:00 | Mapa final (#/12) | Zoom-out da jornada → perguntas |

## Honesty rules built into the deck

- Simulated catalog data is labeled on-slide (enunciate requirement).
- Testnet USDC spend (0.01, one real settle) is reported separately from
  simulated prices and from AWS token costs (~US$ 0.23/suite) — see `data.md`.
- Login/Cognito UI: implemented and published
  (`apps/web/src/components/AuthScreen.tsx`, Plan 55 slices A/B, PRs #51/#54;
  S3 web frontend, Plan 73). After the 2026-12-15 sweep, `script.md` presents
  the login as live invite-only; public sign-up remains disabled (invite-only).
- The Fargate/ALB + CloudFront architecture remains in repo for
  unrestricted accounts; this account's SCP forced Lambda + S3 website —
  said out loud in Q&A if asked, detailed in Plan 52.
