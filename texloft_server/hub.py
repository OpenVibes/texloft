"""The command channel to the presses. The server never connects in: each press long-polls `GET /press/poll`,
takes the commands waiting for its computer, runs them in a small thread pool and posts each result back.

A command counts as delivered only when its result arrives. One handed to a connection that turned out to be dead
(the press was restarted, the network dropped) is handed out again when the press says hello; the press skips ids it
has already seen, so nothing runs twice.

`await hub.call(computer_id, type, args, timeout=20)` returns a Result or raises Offline, Timeout or PressError.
Everything here is thread- and loop-safe: callers may be request handlers, worker threads or another event loop.
"""

from __future__ import annotations

import asyncio
import concurrent.futures as cf
import itertools
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

ONLINE_S = 60
MAX_PER_POLL = 16


@dataclass
class Result:
    data: dict[str, Any]
    body: bytes | None = None


class Offline(Exception):
    pass


class Timeout(Exception):
    pass


class PressError(Exception):
    def __init__(self, code: str, message: str, data: dict[str, Any] | None = None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data or {}


class Hub:
    def __init__(self, on_seen: Callable[[int, float], None] | None = None):
        self._lock = threading.Lock()
        self.pending: dict[int, deque[dict[str, Any]]] = {}
        self.sent: dict[int, dict[str, dict[str, Any]]] = {}      # handed out, no result yet
        self.polls: dict[int, int] = {}                           # the newest poll of each computer
        self.waiters: dict[int, list[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}
        self.futures: dict[str, tuple[int, cf.Future]] = {}
        self.seen: dict[int, float] = {}
        self.on_seen = on_seen
        self._ids = itertools.count(1)
        self._salt = secrets.token_hex(3)

    # ------------------------------------------------------------------ presence

    def online(self, computer_id: int) -> bool:
        return time.time() - self.seen.get(computer_id, 0) < ONLINE_S

    def touch(self, computer_id: int) -> None:
        t = time.time()
        before = self.seen.get(computer_id, 0)
        self.seen[computer_id] = t
        if self.on_seen and t - before > 10:
            self.on_seen(computer_id, t)

    def forget(self, computer_id: int) -> None:
        with self._lock:
            self.seen.pop(computer_id, None)
            self.pending.pop(computer_id, None)
            self.sent.pop(computer_id, None)
            mine = [k for k, (cid, _) in self.futures.items() if cid == computer_id]
            futs = [self.futures.pop(k)[1] for k in mine]
        for f in futs:
            if not f.done():
                f.set_exception(Offline())

    # ------------------------------------------------------------------ server side

    async def call(self, computer_id: int, type: str, args: dict[str, Any], timeout: float = 20) -> Result:
        fut = self.send(computer_id, type, args)
        try:
            return await asyncio.wait_for(asyncio.wrap_future(fut), timeout)
        except asyncio.TimeoutError:
            self._drop(fut)
            raise Timeout() from None

    def call_sync(self, computer_id: int, type: str, args: dict[str, Any], timeout: float = 20) -> Result:
        """For worker threads: the same as `call`, blocking."""
        fut = self.send(computer_id, type, args)
        try:
            return fut.result(timeout)
        except cf.TimeoutError:
            self._drop(fut)
            raise Timeout() from None

    def send(self, computer_id: int, type: str, args: dict[str, Any]) -> cf.Future:
        if not self.online(computer_id):
            raise Offline()
        cmd_id = f"c{self._salt}{next(self._ids)}"
        fut: cf.Future = cf.Future()
        fut.cmd_id = cmd_id  # type: ignore[attr-defined]
        with self._lock:
            self.futures[cmd_id] = (computer_id, fut)
            self.pending.setdefault(computer_id, deque()).append({"id": cmd_id, "type": type, "args": args})
            waiters = self.waiters.pop(computer_id, [])
        for loop, ev in waiters:
            loop.call_soon_threadsafe(ev.set)
        return fut

    def _drop(self, fut: cf.Future) -> None:
        cmd_id = getattr(fut, "cmd_id", "")
        with self._lock:
            got = self.futures.pop(cmd_id, None)
            if got:
                self.sent.get(got[0], {}).pop(cmd_id, None)
                q = self.pending.get(got[0])
                if q:
                    for c in list(q):
                        if c["id"] == cmd_id:
                            q.remove(c)

    # ------------------------------------------------------------------ press side

    def take(self, computer_id: int) -> list[dict[str, Any]]:
        with self._lock:
            q = self.pending.get(computer_id)
            out = []
            while q and len(out) < MAX_PER_POLL:
                cmd = q.popleft()
                out.append(cmd)
                self.sent.setdefault(computer_id, {})[cmd["id"]] = cmd
            return out

    def hello(self, computer_id: int) -> None:
        """The press (re)connected: whatever it was sent without an answer goes out again, oldest first."""
        with self._lock:
            self.polls[computer_id] = self.polls.get(computer_id, 0) + 1
            lost = [c for c in self.sent.pop(computer_id, {}).values() if c["id"] in self.futures]
            if lost:
                self.pending.setdefault(computer_id, deque()).extendleft(reversed(lost))

    async def poll(self, computer_id: int, wait: float) -> list[dict[str, Any]]:
        self.touch(computer_id)
        with self._lock:
            mine = self.polls[computer_id] = self.polls.get(computer_id, 0) + 1
        got = self.take(computer_id)
        if got or wait <= 0:
            return got
        ev = asyncio.Event()
        with self._lock:
            self.waiters.setdefault(computer_id, []).append((asyncio.get_running_loop(), ev))
        try:
            await asyncio.wait_for(ev.wait(), wait)
        except asyncio.TimeoutError:
            pass
        finally:
            with self._lock:
                lst = self.waiters.get(computer_id, [])
                self.waiters[computer_id] = [w for w in lst if w[1] is not ev]
        if self.polls.get(computer_id) != mine:     # a newer poll (or hello) took over: nobody reads this answer
            return []
        self.touch(computer_id)
        return self.take(computer_id)

    def resolve(self, computer_id: int, cmd_id: str, ok: bool, data: dict[str, Any] | None = None,
                body: bytes | None = None, error: str | None = None, code: str | None = None) -> bool:
        with self._lock:
            got = self.futures.get(cmd_id)
            if not got or got[0] != computer_id:
                return False
            self.futures.pop(cmd_id, None)
            self.sent.get(computer_id, {}).pop(cmd_id, None)
        fut = got[1]
        if fut.done():
            return False
        if ok:
            fut.set_result(Result(data or {}, body))
        else:
            fut.set_exception(PressError(code or "error", error or "The computer couldn't do that.", data))
        return True
