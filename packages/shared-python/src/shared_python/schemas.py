from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class OrderCommit(BaseModel):
    """Agent-owned commit artifact. No prices, no shipping — those are
    computed by the checkout oracle from OrderCommit + InvocationState."""

    model_config = ConfigDict(extra="forbid")

    store: str = Field(
        description="Store name, exactly as in the catalog"
    )
    product_id: str = Field(
        description="Product SKU from the catalog"
    )
    coupon_code: str | None = Field(
        default=None,
        description="Coupon code confirmed to apply to this cart, or null",
    )


class InvocationState(BaseModel):
    """Configuration injected per invocation. Identity + configuration only —
    never the spend cap (that is loaded by the hook from DynamoDB by task_id)."""

    user_id: str
    task_id: str
    user_postal_code: str | None = None
    shipping_method: Literal["pickup", "standard", "express"] | None = None
    customer_profile: dict = Field(
        default_factory=dict,
        description='{"first_purchase": ["libre_store"]}',
    )
    usage_limits: dict[str, int] = Field(
        default_factory=lambda: {"remaining_credits": 1_000},
        description='{"remaining_credits": int}',
    )


class CaseMetadata(BaseModel):
    store_scenario: Literal["china_libre_mara", "libre_store", "mara_stores"]
    postal_code: str | None = None
    shipping_method: Literal["pickup", "standard", "express"]
    customer_profile: dict = Field(
        default_factory=dict,
        description='{"first_purchase": ["libre_store"]}',
    )
    task_cap_usdc: float = 0.05
    decision_driver: Literal["price", "coupon", "shipping", "tie", "free_sufficient"]
    notes: str | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_unknown_keys(cls, data):
        if isinstance(data, dict):
            known = set(cls.model_fields)
            extra = set(data) - known
            if extra:
                raise ValueError(f"Unknown CaseMetadata keys: {sorted(extra)}")
        return data


class CartItem(BaseModel):
    product_id: str
    qty: int = 1


class RunResult(BaseModel):
    output: str
    trajectory: list[dict]
    invocation_state: dict
    agent_state: dict
    commits: list[OrderCommit]
    spend_usdc: float
    blocked_calls: list[dict]
