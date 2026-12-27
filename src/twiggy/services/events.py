"""In-process pub/sub that fans order events out to open SSE streams (G3).

Single-process by design. For multiple replicas swap `publish` for Redis pub/sub or Postgres NOTIFY;
callers only depend on publish()/subscribe()."""
from __future__ import annotations

import asyncio
import threading
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import AsyncIterator


class Broker:
    def __init__(self) -> None:
        self._subs: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = defaultdict(set)
        self._lock = threading.Lock()

    def publish(self, user_id: str, event: dict) -> None:
        """Thread-safe: callable from worker threads and the simulator."""
        with self._lock:
            targets = list(self._subs.get(user_id, ()))
        for loop, q in targets:
            try:
                loop.call_soon_threadsafe(self._offer, q, event)
            except RuntimeError:  # loop already closed
                self._drop(user_id, loop, q)

    @staticmethod
    def _offer(q: asyncio.Queue, event: dict) -> None:
        if q.full():  # slow consumer: drop the oldest rather than block producers
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:  # pragma: no cover
                pass
        q.put_nowait(event)

    def _drop(self, user_id: str, loop, q) -> None:
        with self._lock:
            self._subs[user_id].discard((loop, q))
            if not self._subs[user_id]:
                self._subs.pop(user_id, None)

    @asynccontextmanager
    async def subscribe(self, user_id: str) -> AsyncIterator[asyncio.Queue]:
        loop, q = asyncio.get_running_loop(), asyncio.Queue(maxsize=100)
        with self._lock:
            self._subs[user_id].add((loop, q))
        try:
            yield q
        finally:
            self._drop(user_id, loop, q)


broker = Broker()
