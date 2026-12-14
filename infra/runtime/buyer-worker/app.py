"""Buyer chat-task worker stub (Plan 63 S2).

S3 contract: ``buyer_api.worker.handler(event, context)`` implements
claim-once execution (Plan 63 §6.3). This stub delegates lazily when
that module is importable and otherwise returns a structured
not-implemented event. ``buyer_api`` is never imported at module top
level: the signer reads env at import time (Plan 52 D4), so the real
handler must own its secrets-loader ordering.
"""


def worker_handler(event, context=None):
    """Delegate to ``buyer_api.worker.handler`` when S3 lands it."""
    try:
        from buyer_api.worker import handler
    except ImportError:
        record_count = (
            len(event.get("Records") or []) if isinstance(event, dict) else 0
        )
        return {"status": "not_implemented", "record_count": record_count}
    return handler(event, context)
