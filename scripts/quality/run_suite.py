#!/usr/bin/env python
"""The deep gate's unit step: the push's scope, in a machine-wide slot (issue #864).

Several agent sessions push at once on one 8-core Mac that also hosts the CI
runners; a full single-core suite per push drove the load to 12 and a 15-minute
gate past an hour. This step runs only the unit test files the push reaches
(``unit_scope.py``; the whole suite on a shared-infrastructure change or with
``VERIFY_DEEP_FULL=1``), and at most ``LOVSPOR_SUITE_SLOTS`` (default 2) of
these runs at a time across every worktree, each at a lower nice value (nice 10).

Not the network-marked tests: they answer for the operator's third-party
credential, not for the change being pushed (issue #359).

A change that reaches everything (shared infrastructure, a doubt) no longer runs
the whole unit suite here (owner decision D8, 2026-12-06): it took 75-110 min
serially on the contended dev Mac, and CI runs it anyway, fast-ci on the pull
request and the required ``test (3.x)`` before merge. Here such a push runs the
changed unit test files and the repository-wide list
(``scripts/quality/always_run.txt``). ``VERIFY_DEEP_FULL=1`` still runs the
whole suite locally.

A run that stops making progress is stopped (#1156). pytest -q prints as it goes,
so a hung test is a run with no output: after ``LOVSPOR_SUITE_IDLE_SECONDS``
(default 20 min) without one byte, or ``LOVSPOR_SUITE_TIMEOUT_SECONDS`` in all
(default 4 h, a backstop), this step stops its own pytest process group, frees
its slot and fails with a message saying so. A plain wall-clock limit was tried
first and stopped a whole-suite run that was still printing at 90 min.

Slots go to waiters in arrival order (``slot_queue.py``, #1286): a run that
has just started never takes a slot ahead of one that was already waiting.

While it waits for a slot it names every holder every minute:
pid, age, worktree, scope, and whether that process is still alive. It never
stops a process it did not start; another session's run is that session's to end.

CI runs the whole suite on every PR and stays authoritative.

Usage::

    uv run python scripts/quality/run_suite.py
"""

from __future__ import annotations

import fcntl
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import IO, NoReturn, TextIO

import slot_queue
import unit_scope
from unit_scope import Scope

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SLOTS = 2
POLL_SECONDS = 5.0
NO_TESTS_COLLECTED = 5
# The longest unit test takes ~30 s on a hosted runner; 20 min without output is
# no test running slowly. The total is only a backstop: whole-suite serial runs on
# the contended dev Mac passed 90 min while still printing (#1156).
DEFAULT_IDLE_SECONDS = 1200
DEFAULT_TIMEOUT_SECONDS = 14400
TIMED_OUT = 124
GRACE_SECONDS = 10.0
REPORT_EVERY_SECONDS = 60.0

__all__ = ["Scope", "main"]


def qos_prefix(which: Callable[[str], str | None] = shutil.which) -> list[str]:
    """A lower nice value, else nothing.

    Never ``taskpolicy -b``: background QoS pins the suite to the efficiency
    cores on Apple Silicon even when the performance cores are idle (#864).
    """
    nice = which("nice")
    return [nice, "-n", "10"] if nice else []


def slot_dir() -> Path:
    return Path.home() / ".cache" / "lovspor" / "suite-slots"


def slot_count(env: Mapping[str, str]) -> int:
    try:
        return max(1, int(env.get("LOVSPOR_SUITE_SLOTS", DEFAULT_SLOTS)))
    except ValueError:
        return DEFAULT_SLOTS


def try_slot(directory: Path, count: int) -> TextIO | None:
    """The first free slot's open lock file, held; None when all are taken."""
    directory.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        handle = (directory / f"slot-{index}.lock").open("a", encoding="utf-8")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            continue
        return handle
    return None


def acquire_slot(
    directory: Path,
    count: int,
    poll: float = POLL_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> TextIO:
    """Wait for a slot in arrival order (#1286); the lock is held until the handle closes."""
    waiter = _Waiter(directory, count, _join(directory))
    try:
        handle = waiter.attempt()
        if handle is None:
            print(f"waiting for a test slot ({count} busy)", flush=True)
            report_holders(directory, count)
        waited = 0.0
        while handle is None:
            sleep(poll)
            waited += poll
            handle = waiter.attempt()
            if handle is None and waited >= REPORT_EVERY_SECONDS:
                report_holders(directory, count)
                waited = 0.0
        return handle
    finally:
        waiter.leave()


def _join(directory: Path) -> slot_queue.Ticket | None:
    try:
        return slot_queue.join(directory)
    except OSError as error:
        _unordered(error)
        return None


def _unordered(error: OSError) -> None:
    print(f"deep gate: slot queue unavailable ({error}); waiting without arrival order (#1286)")


@dataclass
class _Waiter:
    """One waiter's turn: only the earliest live ticket tries the slot locks."""

    directory: Path
    count: int
    ticket: slot_queue.Ticket | None

    def attempt(self) -> TextIO | None:
        if self.ticket is not None:
            try:
                slot_queue.refresh(self.ticket)
                if slot_queue.ahead(self.ticket, time.time()):
                    return None
            except OSError as error:
                self.leave()
                _unordered(error)
        return try_slot(self.directory, self.count)

    def leave(self) -> None:
        if self.ticket is not None:
            slot_queue.leave(self.ticket)
            self.ticket = None


def holder_path(lock: Path) -> Path:
    return lock.with_suffix(".holder.json")


def alive(pid: int) -> bool:
    """Whether ``pid`` is a running process (signal 0 checks, sends nothing)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def describe_holder(record: Path, now: float) -> str:
    """One line about a slot's recorded holder; a record whose process is gone says so."""
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
        pid, started = int(data["pid"]), float(data["started"])
    except (OSError, ValueError, KeyError, TypeError):
        return f"{record.name}: unreadable holder record"
    state = "running" if alive(pid) else "process gone (stale record)"
    minutes = (now - started) / 60
    where = f"{data.get('cwd')}, {data.get('scope')}"
    return f"{record.name}: pid {pid}, {minutes:.0f} min, {state}, {where}"


def report_holders(directory: Path, count: int, now: Callable[[], float] = time.time) -> None:
    for index in range(count):
        record = holder_path(directory / f"slot-{index}.lock")
        if record.is_file():
            print(f"  held: {describe_holder(record, now())}", flush=True)


@contextmanager
def recorded(handle: TextIO, scope: Scope) -> Iterator[None]:
    """Hold the slot with a record of who holds it; the record goes when the slot does."""
    record = holder_path(Path(handle.name))
    data = {
        "pid": os.getpid(),
        "started": time.time(),
        "cwd": str(ROOT),
        "scope": scope_line(scope),
    }
    record.write_text(json.dumps(data), encoding="utf-8")
    try:
        yield
    finally:
        record.unlink(missing_ok=True)
        handle.close()


def _seconds(env: Mapping[str, str], name: str, default: float) -> float:
    try:
        value = float(env.get(name, default))
    except ValueError:
        return float(default)
    return value if value > 0 else float(default)


def timeout_seconds(env: Mapping[str, str]) -> float:
    return _seconds(env, "LOVSPOR_SUITE_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)


def idle_seconds(env: Mapping[str, str]) -> float:
    return _seconds(env, "LOVSPOR_SUITE_IDLE_SECONDS", DEFAULT_IDLE_SECONDS)


def pytest_argv(scope: Scope) -> list[str]:
    targets = ["tests/unit/"] if scope.full is not None else list(scope.tests)
    return [sys.executable, "-m", "pytest", "-q", "-m", "not network", *targets]


def scope_line(scope: Scope) -> str:
    if scope.full is not None:
        return f"unit scope: full ({scope.full})"
    if scope.tests:
        return f"unit scope: {len(scope.tests)} test files from {scope.changed} changed paths"
    if scope.python_changed:
        return "unit scope: nothing to run (no unit test reaches the change)"
    return "unit scope: nothing to run (no Python change)"


def run_pytest(
    argv: list[str],
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    idle: float = DEFAULT_IDLE_SECONDS,
) -> int:
    """pytest's exit code, or TIMED_OUT after stopping its whole process group.

    Its own session, so the group holds pytest and whatever it started, and
    nothing of any other session. Its output is passed on as it arrives.
    """
    argv = [*qos_prefix(), *argv]
    process = subprocess.Popen(  # noqa: S603 -- list argv, no shell
        argv, cwd=ROOT, start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    try:
        stalled = pump(process.stdout, timeout, idle) if process.stdout else None
    except (KeyboardInterrupt, SystemExit):
        # Its own session, so Ctrl-C never reaches it: left alone it would keep
        # running after the slot it was counted against is released.
        stop_group(process)
        raise
    if stalled is None:
        return process.wait()
    stop_group(process)
    print(
        f"\ndeep gate: the unit run {stalled} and was stopped; its slot is free. Re-run the"
        " push, or raise LOVSPOR_SUITE_IDLE_SECONDS / LOVSPOR_SUITE_TIMEOUT_SECONDS (#1156).",
        flush=True,
    )
    return TIMED_OUT


def pump(stream: IO[bytes], timeout: float, idle: float) -> str | None:
    """Copy the run's output until it ends; why it was stalled, or None when it finished."""
    started = last = time.monotonic()
    while True:
        ready, _, _ = select.select([stream], [], [], 1.0)
        now = time.monotonic()
        if ready:
            chunk = os.read(stream.fileno(), 65536)
            if not chunk:
                return None
            sys.stdout.buffer.write(chunk)
            sys.stdout.flush()
            last = now
        if now - last > idle:
            return f"printed nothing for {idle:.0f} s"
        if now - started > timeout:
            return f"passed {timeout:.0f} s in all"


def stop_group(process: subprocess.Popen[bytes]) -> None:
    """SIGTERM to the run's own process group, SIGKILL after a grace period."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=GRACE_SECONDS)
            return
        except subprocess.TimeoutExpired:
            continue


def handed_to_ci(scope: Scope, changed: list[str], always: tuple[str, ...]) -> Scope:
    """A whole-suite scope as the local gate runs it (D8): changed tests and the always-run list."""
    tests = {path for path in changed if path.startswith(unit_scope.UNIT) and path.endswith(".py")}
    tests = {path for path in tests if path.rsplit("/", 1)[-1].startswith("test_")}
    tests |= set(always)
    kept = tuple(sorted(path for path in tests if (ROOT / path).is_file()))
    return Scope(full=None, tests=kept, changed=scope.changed, python_changed=True)


def local_scope(env: Mapping[str, str]) -> Scope:
    """The push's scope; a whole-suite one is left to CI unless VERIFY_DEEP_FULL=1."""
    scope = unit_scope.scope_for_push(ROOT, env)
    print(scope_line(scope), flush=True)
    if scope.full is None or env.get("VERIFY_DEEP_FULL") == "1":
        return scope
    changed = unit_scope.changed_paths(ROOT, env) or []
    local = handed_to_ci(scope, changed, unit_scope.always_run(ROOT))
    print(
        f"deep gate: the whole unit suite runs in CI (fast-ci, then test (3.x) before merge);"
        f" here {len(local.tests)} files: the changed tests and {unit_scope.ALWAYS_RUN}."
        " VERIFY_DEEP_FULL=1 runs everything here (D8).",
        flush=True,
    )
    return local


def install_termination() -> None:
    """SIGTERM unwinds like Ctrl-C, so the ticket, the holder record and the run are cleaned up."""

    def terminated(signum: int, _frame: FrameType | None) -> NoReturn:
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminated)


def main(env: Mapping[str, str]) -> int:
    install_termination()
    scope = local_scope(env)
    if scope.full is None and not scope.tests:
        return 0
    with recorded(acquire_slot(slot_dir(), slot_count(env)), scope):
        code = run_pytest(pytest_argv(scope), timeout_seconds(env), idle_seconds(env))
    # A scope whose files hold only network-marked tests collects nothing; a
    # full run that collects nothing is broken.
    return 0 if code == NO_TESTS_COLLECTED and scope.full is None else code


if __name__ == "__main__":
    sys.exit(main(os.environ))
