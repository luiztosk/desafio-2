"""sim_data — simulated business data (fictitious, per challenge rules)."""

from .store_profiles import STORE_PROFILES, SHIPPING_TABLE
from .catalog import CATALOG
from .coupons import COUPON_DB
from .postal_code_distance import POSTAL_CODE_DISTANCE_KM

__all__ = [
    "STORE_PROFILES",
    "SHIPPING_TABLE",
    "CATALOG",
    "COUPON_DB",
    "POSTAL_CODE_DISTANCE_KM",
]
