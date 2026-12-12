"""FIFO admission to the deep gate's test slots (issue #1286).

Before the queue, every waiter polled the slot locks on its own, so a freed
slot went to whichever process looked first. A run that had just started looks
at once, a long waiter is up to a poll into its sleep, and on 2026-12-11 two
pushes waited about 1h50m while later runs took the slots. These tests run each
waiter as its own process, the way pushes from different worktrees meet.
"""

import fcntl
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import IO

import pytest

REPO = Path(__file__).resolve().parents[2]
CHILD = Path(__file__).resolve().parent / "slot_queue_child.py"
QUALITY = REPO / "scripts" / "quality"
if str(QUALITY) not in sys.path:
    sys.path.insert(0, str(QUALITY))

import run_suite  # noqa: E402
import slot_queue  # noqa: E402

TIMEOUT = 30.0


class Waiter:
    """A child process waiting for a slot; its stdout lines, read as they come."""

    def __init__(self, directory: Path, *args: float) -> None:
        argv = [sys.executable, str(CHILD), str(directory), *(str(a) for a in args)]
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.lines: queue.Queue[str] = queue.Queue()
        self.seen: list[str] = []
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self.lines.put(line.strip())

    def wait_for(self, prefix: str, timeout: float = TIMEOUT) -> str:
        deadline = time.monotonic() + timeout
        while True:
            found = next((line for line in self.seen if line.startswith(prefix)), None)
            if found is not None:
                return found
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(f"pid {self.proc.pid} never printed {prefix!r}: {self.seen}")
            try:
                self.seen.append(self.lines.get(timeout=min(remaining, 0.2)))
            except queue.Empty:
                continue

    def prints_within(self, prefix: str, seconds: float) -> bool:
        try:
            self.wait_for(prefix, timeout=seconds)
        except AssertionError:
            return False
        return True

    def got_at(self) -> float:
        return float(self.wait_for("got").split()[2])

    def release(self) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write("\n")
        self.proc.stdin.flush()


@pytest.fixture
def waiters() -> Iterator[list[Waiter]]:
    started: list[Waiter] = []
    yield started
    for waiter in started:
        if waiter.proc.poll() is None:
            waiter.proc.send_signal(signal.SIGCONT)
            waiter.proc.kill()
        waiter.proc.wait(timeout=TIMEOUT)


def _hold(path: Path) -> IO[str]:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a", encoding="utf-8")
    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    return handle


def _spawn(started: list[Waiter], directory: Path, *args: float) -> Waiter:
    waiter = Waiter(directory, *args)
    started.append(waiter)
    return waiter


def _tickets(directory: Path) -> list[Path]:
    return sorted((directory / slot_queue.QUEUE).glob("*.ticket"))


def _ticket_pids(directory: Path) -> list[int]:
    return [int(path.stem.split("-")[1]) for path in _tickets(directory)]


def _wait_until(predicate: object, timeout: float = TIMEOUT) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():  # type: ignore[operator]
        if time.monotonic() > deadline:
            raise AssertionError("condition never held")
        time.sleep(0.02)


class TestOrder:
    def test_a_late_arrival_does_not_take_the_slot_a_waiter_was_waiting_for(
        self, tmp_path: Path, waiters: list[Waiter]
    ) -> None:
        held = _hold(tmp_path / "slot-0.lock")
        early = _spawn(waiters, tmp_path, 1, 3.0, -1)
        early.wait_for("waiting for a test slot")

        held.close()
        late = _spawn(waiters, tmp_path, 1, 0.05, -1)

        assert not late.prints_within("got", 1.5)
        early.wait_for("got")
        early.release()
        late.wait_for("got")

    def test_waiters_get_the_slot_in_the_order_they_arrived(
        self, tmp_path: Path, waiters: list[Waiter]
    ) -> None:
        held = _hold(tmp_path / "slot-0.lock")
        queued = []
        for _ in range(5):
            waiter = _spawn(waiters, tmp_path, 1, 0.05, 0.05)
            waiter.wait_for("waiting for a test slot")
            queued.append(waiter)

        held.close()

        times = [waiter.got_at() for waiter in queued]
        assert times == sorted(times)

    def test_simultaneous_arrivals_are_served_in_ticket_order(
        self, tmp_path: Path, waiters: list[Waiter]
    ) -> None:
        held = _hold(tmp_path / "slot-0.lock")
        batch = [_spawn(waiters, tmp_path, 1, 0.05, 0.05) for _ in range(6)]
        for waiter in batch:
            waiter.wait_for("waiting for a test slot")
        order = _ticket_pids(tmp_path)

        held.close()

        by_pid = {waiter.proc.pid: waiter.got_at() for waiter in batch}
        assert sorted(by_pid, key=by_pid.__getitem__) == order

    def test_sustained_contention_keeps_two_slots_and_arrival_order(
        self, tmp_path: Path, waiters: list[Waiter]
    ) -> None:
        held = [_hold(tmp_path / f"slot-{n}.lock") for n in range(2)]
        batch = [_spawn(waiters, tmp_path, 2, 0.02, 0.3) for _ in range(8)]
        for waiter in batch:
            waiter.wait_for("waiting for a test slot")
        order = _ticket_pids(tmp_path)

        for handle in held:
            handle.close()

        spans = {w.proc.pid: (w.got_at(), float(w.wait_for("released").split()[1])) for w in batch}
        assert sorted(spans, key=lambda pid: spans[pid][0]) == order
        for start, _ in spans.values():
            assert sum(1 for s, e in spans.values() if s <= start < e) <= 2


class TestFailures:
    def test_a_killed_waiter_does_not_block_the_queue(
        self, tmp_path: Path, waiters: list[Waiter]
    ) -> None:
        held = _hold(tmp_path / "slot-0.lock")
        first = _spawn(waiters, tmp_path, 1, 0.05, -1)
        first.wait_for("waiting for a test slot")
        second = _spawn(waiters, tmp_path, 1, 0.05, -1)
        second.wait_for("waiting for a test slot")

        first.proc.kill()
        first.proc.wait(timeout=TIMEOUT)
        held.close()

        second.wait_for("got")
        _wait_until(lambda: _ticket_pids(tmp_path) == [])

    def test_a_killed_holder_frees_its_slot_for_the_head(
        self, tmp_path: Path, waiters: list[Waiter]
    ) -> None:
        holder = _spawn(waiters, tmp_path, 1, 0.05, -1)
        holder.wait_for("got")
        waiting = _spawn(waiters, tmp_path, 1, 0.05, -1)
        waiting.wait_for("waiting for a test slot")

        holder.proc.kill()

        waiting.wait_for("got")

    @pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
    def test_a_cancelled_waiter_takes_its_ticket_with_it(
        self, tmp_path: Path, waiters: list[Waiter], sig: signal.Signals
    ) -> None:
        held = _hold(tmp_path / "slot-0.lock")
        cancelled = _spawn(waiters, tmp_path, 1, 0.05, -1)
        cancelled.wait_for("waiting for a test slot")
        behind = _spawn(waiters, tmp_path, 1, 0.05, -1)
        behind.wait_for("waiting for a test slot")

        cancelled.proc.send_signal(sig)
        cancelled.proc.wait(timeout=TIMEOUT)

        assert _ticket_pids(tmp_path) == [behind.proc.pid]
        held.close()
        behind.wait_for("got")

    def test_a_stalled_head_is_passed_and_rejoins_when_it_resumes(
        self, tmp_path: Path, waiters: list[Waiter]
    ) -> None:
        held = _hold(tmp_path / "slot-0.lock")
        stopped = _spawn(waiters, tmp_path, 1, 0.05, -1, 1.0)
        stopped.wait_for("waiting for a test slot")
        behind = _spawn(waiters, tmp_path, 1, 0.05, -1, 1.0)
        behind.wait_for("waiting for a test slot")

        stopped.proc.send_signal(signal.SIGSTOP)
        held.close()

        behind.wait_for("got")
        stopped.proc.send_signal(signal.SIGCONT)
        behind.release()
        stopped.wait_for("got")

    def test_tickets_left_by_a_restart_are_cleared(self, tmp_path: Path) -> None:
        queue_dir = tmp_path / slot_queue.QUEUE
        queue_dir.mkdir()
        stale = queue_dir / "000000000001-99999.ticket"
        stale.write_text(json.dumps({"pid": 99999}), encoding="utf-8")
        (queue_dir / "seq").write_text("1", encoding="utf-8")

        handle = run_suite.acquire_slot(tmp_path, 1, poll=0.01, sleep=lambda _: None)

        assert Path(handle.name).name == "slot-0.lock"
        assert not stale.exists()
        assert _tickets(tmp_path) == []

    def test_a_reused_pid_does_not_make_a_dead_ticket_live(self, tmp_path: Path) -> None:
        queue_dir = tmp_path / slot_queue.QUEUE
        queue_dir.mkdir()
        mine = queue_dir / f"000000000001-{os.getpid()}.ticket"
        mine.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")

        handle = run_suite.acquire_slot(tmp_path, 1, poll=0.01, sleep=lambda _: None)

        assert handle is not None
        assert not mine.exists()


class TestQueueFailureNeverBlocksSlots:
    def test_an_unusable_queue_falls_back_to_unordered_waiting(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / slot_queue.QUEUE).write_text("not a directory", encoding="utf-8")

        handle = run_suite.acquire_slot(tmp_path, 1, poll=0.01, sleep=lambda _: None)

        assert Path(handle.name).name == "slot-0.lock"
        assert "slot queue unavailable" in capsys.readouterr().out

    def test_a_stuck_counter_lock_falls_back_after_its_limit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(slot_queue, "SEQ_LOCK_SECONDS", 0.2)
        _stuck = _hold(tmp_path / slot_queue.QUEUE / "seq")

        handle = run_suite.acquire_slot(tmp_path, 1, poll=0.01, sleep=lambda _: None)

        assert Path(handle.name).name == "slot-0.lock"
        assert "slot queue unavailable" in capsys.readouterr().out

    def test_a_ticket_removed_under_a_waiter_falls_back_instead_of_hanging(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        held = _hold(tmp_path / "slot-0.lock")
        sleeps: list[float] = []

        def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            for ticket in _tickets(tmp_path):
                ticket.unlink()
            if len(sleeps) == 3:
                held.close()

        handle = run_suite.acquire_slot(tmp_path, 1, poll=0.01, sleep=sleep)

        assert Path(handle.name).name == "slot-0.lock"
        assert "slot queue unavailable" in capsys.readouterr().out


class TestInterruptedRun:
    def test_an_interrupted_run_stops_its_pytest_group(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def interrupted(*_: object) -> None:
            raise KeyboardInterrupt

        stopped: list[int] = []
        monkeypatch.setattr(run_suite, "pump", interrupted)
        monkeypatch.setattr(run_suite, "stop_group", lambda process: stopped.append(process.pid))

        with pytest.raises(KeyboardInterrupt):
            run_suite.run_pytest([sys.executable, "-c", "pass"])

        assert len(stopped) == 1

    def test_sigterm_becomes_an_exit_that_runs_cleanup(self) -> None:
        previous = signal.getsignal(signal.SIGTERM)
        try:
            run_suite.install_termination()
            with pytest.raises(SystemExit) as exc_info:
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(1.0)
            assert exc_info.value.code == 128 + signal.SIGTERM
        finally:
            signal.signal(signal.SIGTERM, previous)


class TestTickets:
    def test_a_live_earlier_ticket_is_ahead_until_it_stalls(self, tmp_path: Path) -> None:
        first = slot_queue.join(tmp_path)
        second = slot_queue.join(tmp_path)
        try:
            assert slot_queue.ahead(first, time.time()) == 0
            assert slot_queue.ahead(second, time.time()) == 1

            later = time.time() + slot_queue.STALL_SECONDS + 1
            assert slot_queue.ahead(second, later) == 0
            assert first.path.exists()
        finally:
            slot_queue.leave(second)
            slot_queue.leave(first)
        assert _tickets(tmp_path) == []

    def test_a_ticket_gone_from_disk_is_neither_live_nor_waiting(self, tmp_path: Path) -> None:
        missing = tmp_path / "000000000001-1.ticket"

        assert slot_queue._orphaned(missing)
        assert slot_queue._stalled(missing, time.time())

    def test_a_ticket_that_cannot_be_published_leaves_nothing_behind(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(*_: object) -> None:
            raise PermissionError("refused")

        monkeypatch.setattr(Path, "replace", refuse)

        with pytest.raises(PermissionError):
            slot_queue.join(tmp_path)

        assert list((tmp_path / slot_queue.QUEUE).glob(".*.pending")) == []

    def test_numbers_keep_rising_past_a_lost_counter(self, tmp_path: Path) -> None:
        first = slot_queue.join(tmp_path)
        (tmp_path / slot_queue.QUEUE / "seq").write_text("garbage", encoding="utf-8")
        second = slot_queue.join(tmp_path)
        try:
            assert second.path.name > first.path.name
        finally:
            slot_queue.leave(second)
            slot_queue.leave(first)
