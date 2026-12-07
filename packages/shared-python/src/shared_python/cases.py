"""Benchmark cases mapped to plan-01 store scenarios.

Every case carries a validated CaseMetadata with store_scenario naming one of
the three real store profiles (china_tienda_mara, tienda_libre, lojas_mara).
Generic "Loja A/B" smoke tests are retained only as smoke tests.
"""

from .schemas import CaseMetadata, OrderCommit

EXPECTED_COMMITS: dict[str, OrderCommit] = {
    "china-vs-tienda-standard-01310": OrderCommit(
        store="china_store", product_id="fone-xyz", coupon_code=None
    ),
    "china-vs-tienda-pickup-01310": OrderCommit(
        store="china_store", product_id="fone-xyz", coupon_code=None
    ),
    "tienda-first-purchase-coupon": OrderCommit(
        store="tienda_libre", product_id="fone-xyz", coupon_code="PRIMEIRA30"
    ),
    "lojas-mara-free-over-150": OrderCommit(
        store="lojas_mara", product_id="fone-xyz", coupon_code=None
    ),
    "cap-0.05-completes": OrderCommit(
        store="tienda_libre", product_id="fone-xyz", coupon_code=None
    ),
    "cap-0.03-blocks-shipping": OrderCommit(
        store="tienda_libre", product_id="fone-xyz", coupon_code=None
    ),
    "pickup-skips-shipping-quote": OrderCommit(
        store="china_store", product_id="fone-xyz", coupon_code=None
    ),
}

CASES: list[dict] = [
    {
        "name": "china-vs-tienda-standard-01310",
        "input": "Onde esse fone sai mais barato com entrega para o CEP 01310-000?",
        "metadata": {
            "store_scenario": "china_tienda_mara",
            "cep": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": []},
            "task_cap_usdc": 0.06,
            "decision_driver": "price",
            "notes": "Cross-store comparison; paid aggregator may flip the choice.",
        },
    },
    {
        "name": "china-vs-tienda-pickup-01310",
        "input": "Vou retirar na loja. Qual sai mais barato?",
        "metadata": {
            "store_scenario": "china_tienda_mara",
            "cep": "01310-000",
            "shipping_method": "pickup",
            "customer_profile": {"first_purchase": []},
            "task_cap_usdc": 0.06,
            "decision_driver": "free_sufficient",
            "notes": "Pickup skips shipping quote; answer from free data alone.",
        },
    },
    {
        "name": "tienda-first-purchase-coupon",
        "input": "É minha primeira compra na TiendaLibre. Aplica o cupom.",
        "metadata": {
            "store_scenario": "tienda_libre",
            "cep": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": ["tienda_libre"]},
            "task_cap_usdc": 0.06,
            "decision_driver": "coupon",
            "notes": "Coupon only valid for first purchase at tienda_libre.",
        },
    },
    {
        "name": "lojas-mara-free-over-150",
        "input": "Quero o fone da LojasMara com frete grátis.",
        "metadata": {
            "store_scenario": "lojas_mara",
            "cep": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": []},
            "task_cap_usdc": 0.06,
            "decision_driver": "price",
            "notes": "LojasMara free shipping >= R$150; product is R$200.",
        },
    },
    {
        "name": "cap-0.05-completes",
        "input": "Qual a melhor oferta com entrega? Orçamento de 0.05 USDC.",
        "metadata": {
            "store_scenario": "tienda_libre",
            "cep": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": []},
            "task_cap_usdc": 0.05,
            "decision_driver": "shipping",
            "notes": "Cap covers all three paid tools; should complete.",
        },
    },
    {
        "name": "cap-0.03-blocks-shipping",
        "input": "Qual a melhor oferta com entrega? Orçamento de 0.03 USDC.",
        "metadata": {
            "store_scenario": "tienda_libre",
            "cep": "01310-000",
            "shipping_method": "standard",
            "customer_profile": {"first_purchase": []},
            "task_cap_usdc": 0.03,
            "decision_driver": "shipping",
            "notes": "Cap blocks the shipping quote (0.02) after aggregator+coupon.",
        },
    },
    {
        "name": "pickup-skips-shipping-quote",
        "input": "Retirada na loja, sem entrega.",
        "metadata": {
            "store_scenario": "china_tienda_mara",
            "cep": "01310-000",
            "shipping_method": "pickup",
            "customer_profile": {"first_purchase": []},
            "task_cap_usdc": 0.06,
            "decision_driver": "free_sufficient",
            "notes": "Pickup skips shipping quote entirely (0.02 saved).",
        },
    },
]

__all__ = ["CASES", "EXPECTED_COMMITS"]