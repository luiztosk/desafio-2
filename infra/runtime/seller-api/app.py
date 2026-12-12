# PRODUCTION entrypoint (Plan 45 D2). Real HttpFacilitatorAdapter via
# seller_api.main's module-level app; env-driven, no fakes.
from seller_api.main import app  # noqa: F401  (uvicorn app:app target)
