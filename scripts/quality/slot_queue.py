"""First-come admission to the deep gate's test slots (issue #1286).

``run_suite.py`` waiters used to poll the slot locks independently, so a freed
slot went to whichever process looked first: a run that had just started looks
at once, while a long waiter is up to a poll into its sleep. On 2026-12-11 two
pushes waited about 1h50m while later runs took both slots.

Each waiter now holds a ticket, a file in ``<slots>/queue/`` named by a number
drawn from a counter under ``flock``, and only the earliest live ticket tries
the slot locks. Liveness is the kernel's, never a pid: a waiter holds an
exclusive ``flock`` on its own ticket, so a ticket that another process can lock
belongs to a process that has ended (killed, crashed, a reboot) and is removed
on sight. A reused pid therefore cannot keep a dead ticket alive.

The queue must never be what blocks the slots. A waiter refreshes its ticket's
mtime on every poll; a ticket that has not been refreshed for ``STALL_SECONDS``
(a stopped process, a suspended terminal) is passed over, and its owner takes
its place back when it resumes. Any failure to use the queue (the directory, the
counter lock held past ``SEQ_LOCK_SECONDS``, a ticket removed by hand) drops the
waiter back to the old unordered polling, with a message saying so.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

QUEUE = "queue"
STALL_SECONDS = 120.0
SEQ_LOCK_SECONDS = 10.0
_SEQ_POLL_SECONDS = 0.05
_WIDTH = 12


@dataclass(frozen=True)
class Ticket:
    path: Path
    handle: TextIO


def join(directory: Path) -> Ticket:
    """Take the next number and hold a ticket for it; OSError when the queue is unusable."""
    queue = directory / QUEUE
    queue.mkdir(parents=True, exist_ok=True)
    name = f"{_next_number(queue):0{_WIDTH}d}-{os.getpid()}"
    pending = queue / f".{name}.pending"
    handle = pending.open("w", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        handle.write(
            json.dumps({"pid": os.getpid(), "joined": time.time(), "cwd": str(Path.cwd())})
        )
        handle.flush()
        # Locked before it is visible, so no other waiter can mistake it for an orphan.
        ticket = queue / f"{name}.ticket"
        pending.replace(ticket)
    except OSError:
        handle.close()
        pending.unlink(missing_ok=True)
        raise
    return Ticket(ticket, handle)


def leave(ticket: Ticket) -> None:
    """Unlink while still holding the lock, so nobody can see it half-gone."""
    ticket.path.unlink(missing_ok=True)
    ticket.handle.close()


def refresh(ticket: Ticket) -> None:
    """Mark the ticket as still waiting; OSError when it was removed from under us."""
    os.utime(ticket.path)


def ahead(ticket: Ticket, now: float) -> int:
    """How many live, waiting tickets are queued before this one; orphans are removed."""
    count = 0
    for path in sorted(ticket.path.parent.glob("*.ticket")):
        if path == ticket.path:
            return count
        if not _orphaned(path) and not _stalled(path, now):
            count += 1
    raise FileNotFoundError(ticket.path)


def _orphaned(path: Path) -> bool:
    try:
        handle = path.open("r", encoding="utf-8")
    except FileNotFoundError:
        return True
    with handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        path.unlink(missing_ok=True)
        return True


def _stalled(path: Path, now: float) -> bool:
    try:
        return now - path.stat().st_mtime > STALL_SECONDS
    except FileNotFoundError:
        return True


def _next_number(queue: Path) -> int:
    with (queue / "seq").open("a+", encoding="utf-8") as counter:
        _lock_within(counter, SEQ_LOCK_SECONDS)
        counter.seek(0)
        text = counter.read().strip()
        number = max(int(text) if text.isdigit() else 0, _highest(queue)) + 1
        counter.seek(0)
        counter.truncate()
        counter.write(str(number))
        counter.flush()
        return number


def _highest(queue: Path) -> int:
    numbers = [int(p.name[:_WIDTH]) for p in queue.glob("*.ticket") if p.name[:_WIDTH].isdigit()]
    return max(numbers, default=0)


def _lock_within(handle: TextIO, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() > deadline:
                raise TimeoutError(f"slot queue counter locked for over {seconds:.0f} s") from None
            time.sleep(_SEQ_POLL_SECONDS)
