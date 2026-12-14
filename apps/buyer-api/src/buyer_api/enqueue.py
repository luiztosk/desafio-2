"""Task enqueue seam for async chat turns (Plan 63 S1 §6.2).

The async create endpoint records a queued TASK and hands exactly one
``{"task_id": ...}`` message to this seam; the session id travels only
as the FIFO group id (ordering per session), and the task id doubles
as the FIFO deduplication id. Importing this module constructs no
boto3 resource or client: ``boto3`` is imported lazily inside the
first real ``send_message`` call (``main``/signer precedent).

Fail-closed default decision: when no ``CHAT_TASK_QUEUE_URL`` is
configured, ``FailClosedTaskEnqueuer`` raises instead of pretending to
enqueue. A no-op enqueuer returning 202-queued would silently orphan
the task (Plan 63 R4: no message exists to redeliver, poll-queued
forever). Raising lets the route mark the task ``failed`` with zero
spend and surface a generic 500 — the honest outcome. The sync
``POST /chat`` path never touches this seam.
"""

import json
from typing import Protocol


class TaskEnqueueUnavailable(RuntimeError):
    """The task queue seam is unavailable (internal message only)."""


class TaskEnqueuer(Protocol):
    """Async chat-task enqueue seam (Plan 63 §6.2 FIFO shape)."""

    def enqueue(self, task_id: str, *, session_id: str) -> None:
        """Send the single ``{"task_id"}`` body for ``session_id``."""
        ...


class FailClosedTaskEnqueuer:
    """Default seam: always raise so create fails honestly (see module)."""

    def enqueue(self, task_id: str, *, session_id: str) -> None:
        raise TaskEnqueueUnavailable("task queue unavailable")


class SqsTaskEnqueuer:
    """SQS-FIFO enqueuer; the boto3 client is built on first use only."""

    def __init__(
        self,
        queue_url: str,
        *,
        client: object = None,
        region_name: str | None = None,
        endpoint_url: str | None = None,
    ) -> None:
        self.queue_url = queue_url
        self._client = client
        self._region_name = region_name
        self._endpoint_url = endpoint_url

    def _sqs_client(self) -> object:
        if self._client is None:
            import boto3  # lazy: first real enqueue only (signer precedent)

            self._client = boto3.client(
                "sqs",
                region_name=self._region_name,
                endpoint_url=self._endpoint_url,
            )
        return self._client

    def enqueue(self, task_id: str, *, session_id: str) -> None:
        client = self._sqs_client()
        client.send_message(  # type: ignore[attr-defined]
            QueueUrl=self.queue_url,
            MessageBody=json.dumps({"task_id": task_id}),
            MessageGroupId=session_id,
            MessageDeduplicationId=task_id,
        )
