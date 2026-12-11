"""sim_data — simulated business data (fictitious, per challenge rules)."""

from .catalog import CATALOG
from .coupons import COUPON_DB
from .postal_code_distance import POSTAL_CODE_DISTANCE_KM
from .store_profiles import SHIPPING_TABLE, STORE_PROFILES

__all__ = [
    "CATALOG",
    "COUPON_DB",
    "POSTAL_CODE_DISTANCE_KM",
    "SHIPPING_TABLE",
    "STORE_PROFILES",
]
