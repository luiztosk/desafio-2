# LOCAL-ONLY composition shim (Plan 36 D4). Never used in
# production/AWS: accepts any Bearer token and never calls an LLM.
# Plan 39 / PR #27: the local Dynamo dialect adapter was removed;
# the ledger now resolves exactly like production (env-driven
# production resource/Table dialect via buyer_api.main). Remaining
# fakes stay LOCAL-ONLY, never production: local_verify_fn (any
# non-empty Bearer) and LocalDeterministicRunner (no LLM).
from buyer_api.main import create_app
from buyer_api.turn_runner import TurnOutcome


def local_verify_fn(token: str) -> dict:
    """verify_fn contract (auth.py:35): token -> claims with sub.
    Mirrors tests/test_chat.py:52-55 fake_verify's contract; locally ANY
    non-empty token maps to the fixed local subject. Missing Bearer is
    still rejected 401 by CognitoAuthorizer before this is called."""
    if not token.strip():
        raise ValueError("invalid token")
    return {"sub": "local-user"}


class LocalDeterministicRunner:
    """Mirrors SpyRunner/CapturingRunner (test_chat.py:82-103):
    one canned outcome, no LLM, no tools, no payment, no commits."""

    def run(self, request):
        return TurnOutcome(text="local smoke: deterministic turn complete")


app = create_app(verify_fn=local_verify_fn, turn_runner=LocalDeterministicRunner(), remaining_credits=1000)
