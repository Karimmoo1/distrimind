"""In-process fan-out of persisted execution events to SSE subscribers.

Events are always written to PostgreSQL first; this bus is only a live-delivery
accelerator and is safe to lose on restart because streams replay stored events.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import defaultdict
from typing import Any

from app.core.logging import logger

QUEUE_SIZE = 256


class ExecutionEventBus:
    def __init__(self, maxsize: int = QUEUE_SIZE) -> None:
        self._maxsize = maxsize
        self._subscribers: dict[uuid.UUID, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    def subscribe(self, execution_id: uuid.UUID) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self._maxsize)
        self._subscribers[execution_id].add(queue)
        return queue

    def unsubscribe(self, execution_id: uuid.UUID, queue: asyncio.Queue[dict[str, Any]]) -> None:
        queues = self._subscribers.get(execution_id)
        if queues is None:
            return
        queues.discard(queue)
        if not queues:
            self._subscribers.pop(execution_id, None)

    def publish(self, execution_id: uuid.UUID, event: dict[str, Any]) -> None:
        for queue in tuple(self._subscribers.get(execution_id, ())):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                queue.put_nowait(event)
                logger.warning(
                    "slow SSE subscriber; dropped oldest event",
                    extra={"execution_id": str(execution_id)},
                )

    def subscriber_count(self, execution_id: uuid.UUID) -> int:
        return len(self._subscribers.get(execution_id, ()))


execution_event_bus = ExecutionEventBus()


def sse_frame(
    event: str,
    payload: dict[str, Any],
    *,
    event_id: str | None = None,
) -> str:
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    lines.append(f"data: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}")
    return "\n".join(lines) + "\n\n"
