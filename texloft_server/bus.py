"""Live events for browsers (Server-Sent Events). Every event is addressed to account ids, and a subscriber only
ever receives events addressed to its own account.

`publish` may be called from any thread. Each subscriber has a bounded queue; a slow browser drops old events.
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable


@dataclass(eq=False)
class Sub:
    user_id: int
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=2000))


class Bus:
    def __init__(self, after: Callable[[Callable[[], Any]], None] | None = None) -> None:
        self.after = after or (lambda fn: fn())     # DB.after: nobody hears of a change before it is saved
        self.loop: asyncio.AbstractEventLoop | None = None
        self.subs: set[Sub] = set()
        self._lock = threading.Lock()

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def subscribe(self, user_id: int) -> Sub:
        s = Sub(user_id)
        with self._lock:
            self.subs.add(s)
        return s

    def unsubscribe(self, s: Sub) -> None:
        with self._lock:
            self.subs.discard(s)

    def publish(self, user_ids: Iterable[int | None], event: dict[str, Any]) -> None:
        to = {u for u in user_ids if u is not None}
        if to and self.loop is not None:
            self.after(lambda: self._send(to, event))

    def _send(self, to: set[int], event: dict[str, Any]) -> None:
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._deliver(to, event)
        else:
            loop.call_soon_threadsafe(self._deliver, to, event)

    def _deliver(self, to: set[int], event: dict[str, Any]) -> None:
        with self._lock:
            subs = [s for s in self.subs if s.user_id in to]
        for s in subs:
            if s.queue.full():
                try:
                    s.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            s.queue.put_nowait(event)
