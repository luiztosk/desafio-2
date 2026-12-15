# Precomputed postal code -> distance (km) from store origin. Simulated; no live API.
POSTAL_CODE_DISTANCE_KM: dict[str, float] = {
    "01310-000": 5.0,
    "01001-000": 1.0,
    "20000-000": 430.0,
    "30130-000": 45.0,
    "90000-000": 120.0,
}

SHIPPING_COST_PER_KM: dict[str, float] = {
    "china_store": 0.09,
    "libre_store": 0.13,
    "mara_stores": 0.02,
}

SHIPPING_BASE: dict[str, float] = {
    "china_store": 9.90,
    "libre_store": 14.90,
    "mara_stores": 0.00,
}

MARA_STORES_FREE_SHIPPING_THRESHOLD = 199.0

INVALID_POSTAL_CODE_DETAIL = "CEP inválido: informe 8 dígitos (ex.: 01310-000)"


def postal_distance_km(postal_code) -> float:
    """Deterministic simulated distance (km) for a Brazilian CEP.

    Normalizes to ``NNNNN-NNN`` (hyphenated or 8 bare digits, surrounding
    and internal spaces ignored). Known CEPs keep their table values from
    ``POSTAL_CODE_DISTANCE_KM``. Any other valid CEP derives a simulated
    distance from its first five digits: ``5.0 + float(int(raw[:5]) %
    430)`` — a deterministic 5..434 km range with no live API; the same
    CEP always yields the same distance. Anything else raises
    ``ValueError`` with a user-clear pt-BR detail.
    """
    raw = str(postal_code).strip().replace(" ", "")
    if len(raw) == 9 and raw[5] == "-" and (raw[:5] + raw[6:]).isdigit():
        normalized = raw
    elif len(raw) == 8 and raw.isdigit():
        normalized = f"{raw[:5]}-{raw[5:]}"
    else:
        raise ValueError(INVALID_POSTAL_CODE_DETAIL)
    if normalized in POSTAL_CODE_DISTANCE_KM:
        return POSTAL_CODE_DISTANCE_KM[normalized]
    return 5.0 + float(int(raw[:5]) % 430)
