"""``scripts/quality/run_suite.py``: the deep gate's unit step (issue #864).

Several agent sessions push at once on one Mac that also hosts the CI runners;
each push used to start a full single-core suite. The step now runs the push's
scope, in one of a few machine-wide slots, at nice 10.
"""

import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[2]
QUALITY = REPO / "scripts" / "quality"


def _load() -> ModuleType:
    if str(QUALITY) not in sys.path:
        sys.path.insert(0, str(QUALITY))
    spec = importlib.util.spec_from_file_location("run_suite_under_test", QUALITY / "run_suite.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rs = _load()
Scope = rs.Scope


def _hold(path: Path) -> object:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a")
    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    return handle


class TestQos:
    def test_nice_lowers_the_priority_even_where_taskpolicy_exists(self) -> None:
        """Not `taskpolicy -b`: background QoS pins a process to the efficiency
        cores on Apple Silicon even when the performance cores are idle, which
        made a full suite run at 4:44 CPU in 30 min (#864). Nice yields to
        interactive work and still uses every core when the machine is free."""
        prefix = rs.qos_prefix(lambda name: f"/usr/bin/{name}")

        assert prefix == ["/usr/bin/nice", "-n", "10"]

    def test_without_either_the_suite_runs_plain(self) -> None:
        assert rs.qos_prefix(lambda name: None) == []


class TestArgv:
    def test_the_network_marker_is_two_argv_items(self) -> None:
        """Without them pytest would read `network` as a test path (issue #359)."""
        argv = rs.pytest_argv(Scope(full="x", tests=(), changed=0, python_changed=True))

        assert argv[:3] == [sys.executable, "-m", "pytest"]
        index = argv.index("-m", 3)
        assert argv[index + 1] == "not network"

    def test_a_full_scope_runs_the_unit_directory(self) -> None:
        argv = rs.pytest_argv(Scope(full="x", tests=(), changed=0, python_changed=True))

        assert argv[-1] == "tests/unit/"

    def test_a_narrow_scope_runs_only_its_files(self) -> None:
        scope = Scope(full=None, tests=("tests/unit/test_a.py",), changed=1, python_changed=True)

        argv = rs.pytest_argv(scope)

        assert argv[-1] == "tests/unit/test_a.py"
        assert "tests/unit/" not in argv


class TestRunPytest:
    def test_the_qos_prefix_runs_ahead_of_the_pytest_argv_in_its_own_session(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A missing or reordered prefix would start pytest at full priority,
        exactly the contention issue #864 moved the suite out of; its own session
        is what lets a stalled run be stopped as a group and nothing else."""
        record = tmp_path / "argv"
        script = (
            "import sys, os; "
            f"open({str(record)!r}, 'w').write(repr((sys.argv[1:], os.getsid(0) == os.getpid())))"
        )
        monkeypatch.setattr(rs, "qos_prefix", lambda: [sys.executable, "-c", script])

        code = rs.run_pytest(["-m", "pytest", "tests/unit/test_a.py"], 30, 30)

        assert code == 0
        assert record.read_text() == repr((["-m", "pytest", "tests/unit/test_a.py"], True))

    def test_the_exit_code_is_the_subprocess_returncode(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(rs, "qos_prefix", list)

        assert rs.run_pytest([sys.executable, "-c", "raise SystemExit(7)"], 30, 30) == 7

    def test_the_output_is_passed_on(
        self, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(rs, "qos_prefix", list)

        rs.run_pytest(["sh", "-c", "echo dots; echo errors >&2"], 30, 30)

        out = capfd.readouterr().out
        assert "dots" in out and "errors" in out

    def test_a_slow_run_that_keeps_printing_is_not_stopped(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#1156: a wall-clock limit stopped a whole-suite run still printing at 90 min."""
        monkeypatch.setattr(rs, "qos_prefix", list)
        script = "for i in 1 2 3 4 5 6; do echo .; sleep 0.4; done"

        assert rs.run_pytest(["sh", "-c", script], 30, 1.5) == 0

    def test_a_run_that_prints_nothing_is_stopped_with_everything_it_started(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """#1156: a hung run held a machine-wide slot for hours. The run's whole
        process group goes, and a process outside it is untouched."""
        monkeypatch.setattr(rs, "qos_prefix", list)
        monkeypatch.setattr(rs, "GRACE_SECONDS", 2.0)
        pids = tmp_path / "pids"
        outsider = subprocess.Popen(["sleep", "30"])
        script = f"echo started; sleep 30 & echo $! > {pids}; sleep 30"
        try:
            code = rs.run_pytest(["sh", "-c", script], 60, 1.0)

            assert code == rs.TIMED_OUT
            assert _gone(int(pids.read_text()))
            assert outsider.poll() is None
            out = capsys.readouterr().out
            assert "printed nothing for 1 s" in out and "its slot is free" in out
        finally:
            outsider.kill()
            outsider.wait()

    def test_the_total_limit_stops_even_a_run_that_prints(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(rs, "qos_prefix", list)
        monkeypatch.setattr(rs, "GRACE_SECONDS", 2.0)

        code = rs.run_pytest(["sh", "-c", "while true; do echo .; sleep 0.2; done"], 1.0, 30)

        assert code == rs.TIMED_OUT
        assert "passed 1 s in all" in capsys.readouterr().out


def _gone(pid: int, wait: float = 5.0) -> bool:
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if not rs.alive(pid):
            return True
        time.sleep(0.05)
    return False


class TestTimeoutSetting:
    @pytest.mark.parametrize(
        ("value", "expected"), [(None, 14400.0), ("60", 60.0), ("0", 14400.0), ("soon", 14400.0)]
    )
    def test_the_total_comes_from_the_environment(self, value: str | None, expected: float) -> None:
        env = {} if value is None else {"LOVSPOR_SUITE_TIMEOUT_SECONDS": value}

        assert rs.timeout_seconds(env) == expected

    @pytest.mark.parametrize(
        ("value", "expected"), [(None, 1200.0), ("90", 90.0), ("-1", 1200.0), ("idle", 1200.0)]
    )
    def test_the_idle_limit_comes_from_the_environment(
        self, value: str | None, expected: float
    ) -> None:
        env = {} if value is None else {"LOVSPOR_SUITE_IDLE_SECONDS": value}

        assert rs.idle_seconds(env) == expected


class TestHolderRecords:
    def test_a_held_slot_names_its_holder_and_drops_the_record_on_release(
        self, tmp_path: Path
    ) -> None:
        scope = Scope(full=None, tests=("tests/unit/test_a.py",), changed=1, python_changed=True)
        handle = rs.acquire_slot(tmp_path, 1, poll=0.0, sleep=lambda _: None)
        record = tmp_path / "slot-0.holder.json"

        with rs.recorded(handle, scope):
            data = json.loads(record.read_text(encoding="utf-8"))
            assert data["pid"] == os.getpid()
            assert data["scope"] == "unit scope: 1 test files from 1 changed paths"

        assert not record.exists()
        assert handle.closed

    def test_the_record_goes_even_when_the_run_raises(self, tmp_path: Path) -> None:
        scope = Scope(full="x", tests=(), changed=0, python_changed=True)
        handle = rs.acquire_slot(tmp_path, 1, poll=0.0, sleep=lambda _: None)

        with pytest.raises(KeyboardInterrupt), rs.recorded(handle, scope):
            raise KeyboardInterrupt

        assert not (tmp_path / "slot-0.holder.json").exists()

    def test_a_live_holder_is_described(self, tmp_path: Path) -> None:
        record = tmp_path / "slot-0.holder.json"
        record.write_text(json.dumps({"pid": os.getpid(), "started": 0, "cwd": "/w", "scope": "s"}))

        line = rs.describe_holder(record, now=600.0)

        assert line == f"slot-0.holder.json: pid {os.getpid()}, 10 min, running, /w, s"

    def test_a_holder_whose_process_is_gone_is_called_stale(self, tmp_path: Path) -> None:
        dead = subprocess.Popen(["true"])
        dead.wait()
        record = tmp_path / "slot-1.holder.json"
        record.write_text(json.dumps({"pid": dead.pid, "started": 0, "cwd": "/w", "scope": "s"}))

        assert "process gone (stale record)" in rs.describe_holder(record, now=60.0)

    def test_an_unreadable_record_is_said_to_be_unreadable(self, tmp_path: Path) -> None:
        record = tmp_path / "slot-0.holder.json"
        record.write_text("{", encoding="utf-8")

        assert rs.describe_holder(record, now=0.0) == "slot-0.holder.json: unreadable holder record"

    def test_waiting_names_the_holders_at_once_and_every_minute(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        held = _hold(tmp_path / "slot-0.lock")
        (tmp_path / "slot-0.holder.json").write_text(
            json.dumps({"pid": os.getpid(), "started": 0, "cwd": "/other", "scope": "s"})
        )
        monkeypatch.setattr(rs, "REPORT_EVERY_SECONDS", 10.0)
        sleeps: list[float] = []

        def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            if len(sleeps) == 25:
                held.close()  # type: ignore[attr-defined]

        rs.acquire_slot(tmp_path, 1, poll=1.0, sleep=sleep)

        out = capsys.readouterr().out
        assert out.count("held: slot-0.holder.json") == 3
        assert "/other" in out


class TestScopeLine:
    def test_full(self) -> None:
        scope = Scope(full="pyproject.toml changed", tests=(), changed=3, python_changed=True)

        assert rs.scope_line(scope) == "unit scope: full (pyproject.toml changed)"

    def test_narrow(self) -> None:
        scope = Scope(full=None, tests=("a", "b"), changed=5, python_changed=True)

        assert rs.scope_line(scope) == "unit scope: 2 test files from 5 changed paths"

    def test_nothing(self) -> None:
        scope = Scope(full=None, tests=(), changed=1, python_changed=False)

        assert rs.scope_line(scope) == "unit scope: nothing to run (no Python change)"

    def test_a_python_change_no_test_reaches(self) -> None:
        scope = Scope(full=None, tests=(), changed=1, python_changed=True)

        assert rs.scope_line(scope) == (
            "unit scope: nothing to run (no unit test reaches the change)"
        )


class TestSlots:
    def test_a_free_slot_is_taken_at_once(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        handle = rs.acquire_slot(tmp_path, 2, poll=0.0, sleep=lambda _: None)

        assert handle is not None
        assert "waiting" not in capsys.readouterr().out

    def test_the_second_slot_is_taken_when_the_first_is_held(self, tmp_path: Path) -> None:
        _first = _hold(tmp_path / "slot-0.lock")

        handle = rs.acquire_slot(tmp_path, 2, poll=0.0, sleep=lambda _: None)

        assert Path(handle.name).name == "slot-1.lock"

    def test_with_every_slot_held_it_waits_once_and_takes_the_freed_one(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        held = [_hold(tmp_path / f"slot-{n}.lock") for n in range(2)]
        sleeps: list[float] = []

        def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            if len(sleeps) == 3:
                held.pop(0).close()  # type: ignore[attr-defined]

        handle = rs.acquire_slot(tmp_path, 2, poll=0.01, sleep=sleep)

        assert sleeps == [0.01, 0.01, 0.01]
        assert Path(handle.name).name == "slot-0.lock"
        assert capsys.readouterr().out.count("waiting for a test slot (2 busy)") == 1

    def test_closing_the_handle_releases_the_slot(self, tmp_path: Path) -> None:
        rs.acquire_slot(tmp_path, 1, poll=0.0, sleep=lambda _: None).close()

        assert _hold(tmp_path / "slot-0.lock") is not None

    @pytest.mark.parametrize(("value", "expected"), [(None, 2), ("3", 3), ("0", 1), ("many", 2)])
    def test_the_slot_count_comes_from_the_environment(
        self, value: str | None, expected: int
    ) -> None:
        env = {} if value is None else {"LOVSPOR_SUITE_SLOTS": value}

        assert rs.slot_count(env) == expected

    def test_the_slots_live_in_the_users_cache(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", "/home/someone")

        assert rs.slot_dir() == Path("/home/someone/.cache/lovspor/suite-slots")


class TestMain:
    def test_timeout_settings_reach_runner_and_timeout_releases_slot(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        scope = Scope(full=None, tests=("tests/unit/test_a.py",), changed=1, python_changed=True)
        monkeypatch.setattr(rs.unit_scope, "scope_for_push", lambda root, env: scope)
        monkeypatch.setattr(rs, "slot_dir", lambda: tmp_path)
        seen: list[tuple[float, float]] = []

        def timed_out(argv: list[str], timeout: float, idle: float) -> int:
            seen.append((timeout, idle))
            assert (tmp_path / "slot-0.holder.json").is_file()
            return rs.TIMED_OUT

        monkeypatch.setattr(rs, "run_pytest", timed_out)
        env = {
            "LOVSPOR_SUITE_SLOTS": "1",
            "LOVSPOR_SUITE_TIMEOUT_SECONDS": "42",
            "LOVSPOR_SUITE_IDLE_SECONDS": "7",
        }

        assert rs.main(env) == rs.TIMED_OUT
        assert seen == [(42.0, 7.0)]
        assert not (tmp_path / "slot-0.holder.json").exists()
        handle = rs.try_slot(tmp_path, 1)
        assert handle is not None
        handle.close()

    def test_nothing_to_run_exits_zero_without_a_slot(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        scope = Scope(full=None, tests=(), changed=1, python_changed=False)
        monkeypatch.setattr(rs.unit_scope, "scope_for_push", lambda root, env: scope)
        monkeypatch.setattr(rs, "acquire_slot", pytest.fail)

        assert rs.main({}) == 0
        assert capsys.readouterr().out.strip() == "unit scope: nothing to run (no Python change)"

    @pytest.mark.parametrize(("pytest_code", "expected"), [(0, 0), (1, 1), (5, 0)])
    def test_the_exit_code_is_pytests(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        pytest_code: int,
        expected: int,
    ) -> None:
        """Exit 5 (nothing collected after the marker filter) is not a failure of a scope."""
        scope = Scope(full=None, tests=("tests/unit/test_a.py",), changed=1, python_changed=True)
        seen: list[list[str]] = []
        monkeypatch.setattr(rs.unit_scope, "scope_for_push", lambda root, env: scope)
        monkeypatch.setattr(rs, "slot_dir", lambda: tmp_path)
        monkeypatch.setattr(
            rs, "run_pytest", lambda argv, timeout, idle: seen.append(argv) or pytest_code
        )

        assert rs.main({}) == expected
        assert seen[0][-1] == "tests/unit/test_a.py"

    def test_a_failing_full_run_keeps_exit_five(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A full run that collects nothing is broken, not empty."""
        scope = Scope(full="x", tests=(), changed=0, python_changed=True)
        monkeypatch.setattr(rs.unit_scope, "scope_for_push", lambda root, env: scope)
        monkeypatch.setattr(rs, "slot_dir", lambda: tmp_path)
        monkeypatch.setattr(rs, "run_pytest", lambda argv, timeout, idle: 5)

        assert rs.main({"VERIFY_DEEP_FULL": "1"}) == 5


FULL = Scope(
    full="pyproject.toml is shared infrastructure", tests=(), changed=3, python_changed=True
)


class TestFullScopeHandedToCi:
    """D8 (owner decision 2026-12-06): the whole unit suite runs in CI, not on the dev Mac."""

    def test_the_local_run_is_the_changed_tests_and_the_always_run_list(self) -> None:
        changed = [
            "pyproject.toml",
            "tests/unit/test_quality_run_suite.py",
            "tests/unit/forarbeider_audit_support.py",
            "tests/unit/test_deleted_long_ago.py",
            "src/lovspor/cli.py",
        ]
        always = ("tests/unit/test_quality_ratchets.py", "tests/unit/test_not_on_disk.py")

        local = rs.handed_to_ci(FULL, changed, always)

        assert local.full is None
        assert local.tests == (
            "tests/unit/test_quality_ratchets.py",
            "tests/unit/test_quality_run_suite.py",
        )

    def test_a_full_scope_is_handed_to_ci_and_says_so(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(rs.unit_scope, "scope_for_push", lambda root, env: FULL)
        monkeypatch.setattr(rs.unit_scope, "changed_paths", lambda root, env: ["pyproject.toml"])

        local = rs.local_scope({})

        assert local.full is None
        assert "tests/unit/test_quality_ratchets.py" in local.tests
        out = capsys.readouterr().out
        assert "unit scope: full (pyproject.toml is shared infrastructure)" in out
        assert "the whole unit suite runs in CI" in out

    def test_verify_deep_full_still_runs_everything_here(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        forced = Scope(full="VERIFY_DEEP_FULL=1", tests=(), changed=0, python_changed=True)
        monkeypatch.setattr(rs.unit_scope, "scope_for_push", lambda root, env: forced)

        assert rs.local_scope({"VERIFY_DEEP_FULL": "1"}) == forced

    def test_a_narrow_scope_is_untouched(self, monkeypatch: pytest.MonkeyPatch) -> None:
        narrow = Scope(full=None, tests=("tests/unit/test_a.py",), changed=1, python_changed=True)
        monkeypatch.setattr(rs.unit_scope, "scope_for_push", lambda root, env: narrow)

        assert rs.local_scope({}) == narrow

    def test_main_runs_files_not_the_unit_directory_for_a_full_scope(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: list[list[str]] = []
        monkeypatch.setattr(rs.unit_scope, "scope_for_push", lambda root, env: FULL)
        monkeypatch.setattr(rs.unit_scope, "changed_paths", lambda root, env: None)
        monkeypatch.setattr(rs, "slot_dir", lambda: tmp_path)
        monkeypatch.setattr(rs, "run_pytest", lambda argv, timeout, idle: seen.append(argv) or 0)

        assert rs.main({}) == 0
        assert "tests/unit/" not in seen[0]
        assert "tests/unit/test_quality_ratchets.py" in seen[0]
