"""In-process delivery of scoped staff workspace invalidations."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
from typing import Literal

from backend.core.schemas import ExecutiveRole, StaffProfile

StaffEventName = Literal[
    "queue_updated", "case_claimed", "case_completed", "help_requested", "recurrence_detected",
]
KEEPALIVE_SECONDS = 15


@dataclass(frozen=True)
class StaffEvent:
    name: StaffEventName
    incident_id: int
    department_id: str
    helper_department_ids: frozenset[str]
    executive_owner_role: ExecutiveRole | None = None

    def visible_to(self, profile: StaffProfile) -> bool:
        if self.executive_owner_role:
            return profile.can_read_inbox_case(self.executive_owner_role, self.department_id)
        if profile.role == "employee":
            return (profile.department_id == self.department_id
                    or profile.department_id in self.helper_department_ids)
        return self.department_id in profile.scope_department_ids


class LiveEvents:
    def __init__(self):
        self._lock = Lock()
        self._subscribers: dict[asyncio.Queue, tuple[asyncio.AbstractEventLoop, StaffProfile]] = {}

    @contextmanager
    def subscribe(self, profile: StaffProfile) -> Iterator[asyncio.Queue]:
        queue = asyncio.Queue(maxsize=32)
        with self._lock:
            self._subscribers[queue] = (asyncio.get_running_loop(), profile)
        try:
            yield queue
        finally:
            with self._lock:
                del self._subscribers[queue]

    def publish(self, event: StaffEvent):
        with self._lock:
            for queue, (loop, profile) in self._subscribers.items():
                if event.visible_to(profile):
                    loop.call_soon_threadsafe(self._enqueue, queue, event)

    @staticmethod
    def _enqueue(queue: asyncio.Queue, event: StaffEvent):
        if queue.full():
            # The payload is an invalidation. The newest update still prompts a refresh.
            queue.get_nowait()
        queue.put_nowait(event)
