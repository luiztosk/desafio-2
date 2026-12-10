
ChinaStore
    - slow shipping (free)
    - low price + ICMS

TiendaLibre
    - fast shipping (paid)
    - higher price

LojasMara
    - slow paid shipping
    - high price
    - larger coupons

# Assumptions

1. Coupons are public with the following markers:
    1. `minimum_cart_total` valid from a given cart value
    2. `catalog_category` valid only for one product category
    3. `first_purchase` valid only for the first purchase of the CPF

2. Store offers, shipping per kg + km, postal code/distance are known data (third-party aggregated API)
    1. product: name, category, price, kg
    2. shipping: store, price / (kg + km)
    3. postal code: customer informs, API informs the store's, BrasilAPI informs distance_km (straight line)

3. The customer informs whether it is a first purchase

4. we do not make the purchase (we only inform the customer)

5. the customer or agent pays per query (crypto wallet)


# Flow

0. Initial form:
    0. product and brand (exact model preferred)
    1. pickup (free) or delivery
    2. customer postal code
    3. first purchase at any of these stores?

2. Agent queries store APIs (free) and confirms the exact model

3. Agent queries /agregador/cupons and makes an estimate

4. Agent queries /entregas/cotacoes for the best (e.g. <3) offers

5. Agent confirms the best offer at /loja/cupons/aplicaveis

## fork: specific store

When the user names a specific store in the conversation:

1. Skips `agregador/cupons` (0.01) — comparison between stores is irrelevant.
2. Calls `loja/cupons/aplicaveis(store=...)` (0.03) directly.
3. Calls `entregas/cotacoes(store=...)` (0.02) **only if** `shipping_method != "pickup"`.
4. Calls `commit_order(store=..., product_id=..., coupon_code=...)`.

Net savings vs. the generic path: 0.01 (aggregator) plus 0.02 (shipping, when pickup) = up to 0.03. This branch is the "Sufficient free data" benchmark scenario: the agent must answer correctly with zero paid calls when the user provides sufficient context.

---

### Canonical (source of truth)

Store profiles, catalog, coupons, and the postal code→distance table are now specified as code in `packages/sim-data/src/sim_data/`:
- `store_profiles.py` — `STORE_PROFILES`, `SHIPPING_TABLE`
- `catalog.py` — `CATALOG`
- `coupons.py` — `COUPON_DB`
- `postal_code_distance.py` — `POSTAL_CODE_DISTANCE_KM`

This document is the business record; the code above is the executable specification. In case of conflict, the code wins.
