"""Generation-time per-store price derivation (Plan 60 section 2.3).

This helper runs once at generation time only. Runtime code never derives
prices: the catalogs store the derived literals in ``prices_by_store`` and
runtime lookups read those literals. Re-running the formula with the frozen
anchor snapshot reproduces the committed literals exactly (SHA-256 integer
extraction is language-agnostic; ``hash()`` and unseeded ``random`` are
never used).
"""

import hashlib
from decimal import ROUND_HALF_UP, Decimal, localcontext

_CENT = Decimal("0.01")


def derive_price_brl(store: str, product_id: str, anchor_brl: float) -> float:
    """Derive one per-store price from the product's global anchor (Plan 60 §2.3).

    material = f"{store}:{product_id}" encoded UTF-8; u64 is the first eight
    bytes of its SHA-256 digest read big-endian; u = u64 / 2**64; the
    multiplier is 0.8 + 0.4 * u (uniform in [0.8, 1.2)); the price is the
    anchor times the multiplier quantized to BRL 2dp with ROUND_HALF_UP.
    """
    material = f"{store}:{product_id}".encode()
    u64 = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
    with localcontext() as ctx:
        ctx.prec = 50
        u = Decimal(u64) / Decimal(2**64)
        multiplier = Decimal("0.8") + Decimal("0.4") * u
        price = (Decimal(str(anchor_brl)) * multiplier).quantize(
            _CENT, rounding=ROUND_HALF_UP
        )
    return float(price)
