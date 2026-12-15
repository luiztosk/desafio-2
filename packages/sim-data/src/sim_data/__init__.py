"""sim_data — simulated business data (fictitious, per challenge rules)."""

from .catalog import CATALOG, CATEGORY_KEYWORDS
from .coupons import COUPON_DB
from .postal_code_distance import POSTAL_CODE_DISTANCE_KM, postal_distance_km
from .store_profiles import SHIPPING_TABLE, STORE_PROFILES

__all__ = [
    "CATALOG",
    "CATEGORY_KEYWORDS",
    "COUPON_DB",
    "POSTAL_CODE_DISTANCE_KM",
    "SHIPPING_TABLE",
    "STORE_PROFILES",
    "postal_distance_km",
]
