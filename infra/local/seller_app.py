# LOCAL-ONLY composition shim (Plan 36 D3). Never used in production/AWS.
# The fake facilitator moves no Sepolia money: verify/settle are in-process returns.
from seller_api.main import SettleResult, VerifyResult, create_app


class LocalFakeFacilitator:
    """Mirrors apps/seller-api/tests/conftest.py FakeFacilitator defaults:
    verify valid echoing requirements; settle success. No network, no money."""

    def verify(self, payload, requirements):
        return VerifyResult(is_valid=True, requirements=requirements)

    def settle(self, payload, requirements):
        return SettleResult(success=True)


app = create_app(facilitator=LocalFakeFacilitator())
