"""Cancellation, pause and approval primitives shared by the agent and its tools."""
from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, field
from typing import Callable


class Cancelled(Exception):
    """Raised inside the agent when the user stops the task."""


class TaskControl:
    """Stop / pause signals checked between (and inside) every operation."""

    def __init__(self):
        self._cancel = threading.Event()
        self._running = threading.Event()
        self._running.set()

    # stop
    def cancel(self) -> None:
        self._cancel.set()
        self._running.set()          # wake a paused task so it can exit

    def reset(self) -> None:
        self._cancel.clear()
        self._running.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    # pause
    def pause(self) -> None:
        self._running.clear()

    def resume(self) -> None:
        self._running.set()

    @property
    def paused(self) -> bool:
        return not self._running.is_set()

    def checkpoint(self) -> None:
        """Block while paused; raise Cancelled when stopped."""
        if self._cancel.is_set():
            raise Cancelled()
        while not self._running.wait(0.2):
            if self._cancel.is_set():
                raise Cancelled()
        if self._cancel.is_set():
            raise Cancelled()

    def sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.checkpoint()
            time.sleep(min(0.1, max(0.0, end - time.monotonic())))


@dataclass
class ApprovalRequest:
    id: int
    title: str
    detail: str
    options: list[tuple[str, str]]          # (value, label)
    decision: str | None = None
    event: threading.Event = field(default_factory=threading.Event)


APPROVE_ONCE = "once"
APPROVE_ALWAYS = "always"
DENY = "deny"


class ApprovalBroker:
    """Lets the agent thread wait for the user's decision on a sensitive action."""

    _ids = itertools.count(1)

    def __init__(self, notify: Callable[[ApprovalRequest], None], closed: Callable[[int], None],
                 control: TaskControl):
        self._notify = notify
        self._closed = closed
        self._control = control
        self._pending: dict[int, ApprovalRequest] = {}
        self._lock = threading.Lock()

    def request(self, title: str, detail: str, allow_always: bool = False, timeout: float | None = None) -> str:
        opts = [(APPROVE_ONCE, "Approve")]
        if allow_always:
            opts.append((APPROVE_ALWAYS, "Always allow"))
        opts.append((DENY, "Deny"))
        req = ApprovalRequest(next(self._ids), title, detail, opts)
        with self._lock:
            self._pending[req.id] = req
        self._notify(req)
        start = time.monotonic()
        try:
            while not req.event.wait(0.2):
                if self._control.cancelled:
                    raise Cancelled()
                if timeout and time.monotonic() - start > timeout:
                    req.decision = DENY
                    break
        finally:
            with self._lock:
                self._pending.pop(req.id, None)
            self._closed(req.id)
        return req.decision or DENY

    def resolve(self, req_id: int, decision: str) -> bool:
        with self._lock:
            req = self._pending.get(req_id)
        if req is None:
            return False
        req.decision = decision if decision in (APPROVE_ONCE, APPROVE_ALWAYS, DENY) else DENY
        req.event.set()
        return True

    def deny_all(self) -> None:
        with self._lock:
            pending = list(self._pending.values())
        for req in pending:
            req.decision = DENY
            req.event.set()
