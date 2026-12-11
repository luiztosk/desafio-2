"""ACC-025: free /offers lists the three paid routes (Plan 18 §2.1 exact shape)."""

from conftest import TEST_SELLER, build_client


def test_offers_exact_body_without_authentication():
    client, _fake, _store = build_client()

    response = client.get("/offers")

    assert response.status_code == 200
    assert response.json() == {
        "routes": [
            {
                "route": "/agregador/cupons",
                "price_usdc": 0.01,
                "coverage": "all_stores",
                "refresh": "static",
            },
            {
                "route": "/loja/cupons/aplicaveis",
                "price_usdc": 0.03,
                "coverage": "per_store_cart",
                "refresh": "static",
            },
            {
                "route": "/entregas/cotacoes",
                "price_usdc": 0.02,
                "coverage": "per_store_postal_code",
                "refresh": "static",
            },
        ],
        "currency": "USDC",
        "network": "eip155:84532",
        "seller": TEST_SELLER,
    }
