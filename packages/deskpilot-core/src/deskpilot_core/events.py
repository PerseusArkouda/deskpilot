from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class Event(BaseModel):
    """Typed realtime event envelope broadcast over the internal EventBus and WebSockets."""

    type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class EventBus:
    """Non-blocking async pub/sub event bus with wildcard ('*') support."""

    def __init__(self, queue_maxsize: int = 256) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[Event]]] = defaultdict(set)
        self._queue_maxsize = queue_maxsize

    def subscribe(self, event_type: str = "*") -> asyncio.Queue[Event]:
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=self._queue_maxsize)
        self._subscribers[event_type].add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[Event], event_type: str | None = None) -> None:
        if event_type is not None:
            self._subscribers[event_type].discard(queue)
            return
        for listeners in self._subscribers.values():
            listeners.discard(queue)

    async def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> Event:
        event = Event(type=event_type, payload=payload or {})
        targets = list(self._subscribers.get(event_type, ())) + list(
            self._subscribers.get("*", ())
        )
        for queue in targets:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass
        return event
