"""Buyer chat-task worker entrypoint (Plan 63 S3).

Delegates lazily to ``buyer_api.worker.handler`` (claim-once
execution, Plan 63 §6.3). ``buyer_api`` is never imported at module
top level: the signer reads env at import time (Plan 52 D4), so
``buyer_api.worker._build_default_worker`` owns the secrets-loader
ordering before any heavy import. The delegation therefore narrows
its catch to the one expected absence -- ``buyer_api.worker`` itself
not importable -- and re-raises every other ``ImportError`` (a broken
worker module must be loud, not silently acked as unimplemented).
"""


def worker_handler(event, context=None):
    """Delegate to ``buyer_api.worker.handler`` when it is importable."""
    try:
        from buyer_api.worker import handler
    except ImportError as exc:
        if exc.name != "buyer_api.worker":
            raise
        record_count = (
            len(event.get("Records") or []) if isinstance(event, dict) else 0
        )
        return {"status": "not_implemented", "record_count": record_count}
    return handler(event, context)
