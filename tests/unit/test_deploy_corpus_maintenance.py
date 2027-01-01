"""The droplet merges the small packs of its corpus clone in a unit of its own (#1445).

Git's own housekeeping, started by a refresh, dies with the refresh unit's
control group. These tests run the script of the maintenance unit, as it stands in
the repository, on real clones; the largest pack of a test clone stands for the
2.2 GB one, so only ``--batch-size=`` is scaled down.
"""

import os
import re
import shlex
import subprocess
import time
from pathlib import Path

import pytest

from lovspor.corpus_fetch import fetch_corpus

_DEPLOY = Path(__file__).resolve().parents[2] / "deploy" / "digitalocean"
_SERVICE = _DEPLOY / "lovspor-corpus-maintenance.service"
_TIMER = _DEPLOY / "lovspor-corpus-maintenance.timer"
_SCRIPT = _DEPLOY / "maintain-corpus.sh"
_REFRESH = "lovspor-fetch-corpus.service"
_RELEASE = "lovspor-publish.service"
_NOTES = "temporal-attestations"
_PUBLICATIONS = 6


def _directive(path: Path, name: str) -> list[str]:
    return re.findall(rf"^{name}=(.*)$", path.read_text(encoding="utf-8"), flags=re.MULTILINE)


def _git(repo: Path, *args: str, stdin: str | None = None) -> str:
    done = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True, input=stdin
    )
    return done.stdout


def _publish(origin: Path, name: str, size: int) -> None:
    """A commit with one file git cannot compress, and the note that attests it."""
    (origin / name).write_bytes(os.urandom(size))
    _git(origin, "add", name)
    _git(origin, "commit", "-qm", f"sync: {name}")
    _git(origin, "notes", "--ref", _NOTES, "add", "-m", f"attests {name}")


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    path = tmp_path / "origin"
    path.mkdir()
    _git(path, "init", "-qb", "main")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test")
    _git(path, "config", "commit.gpgsign", "false")
    (path / "manifest.json").write_text("{}", encoding="utf-8")
    _git(path, "add", "manifest.json")
    _publish(path, "base.bin", 400_000)
    return path


@pytest.fixture
def clone(origin: Path, tmp_path: Path) -> Path:
    """One large pack and a small one from every later refresh; auto maintenance as git ships it.

    It is switched on last. When it runs is the version's own choice: git 2.43 waits
    for 50 packs, git 2.56 merged these few while the clone was still being prepared.
    What it does from then on stays in the foreground, so no test races it.
    """
    path = tmp_path / "clone"
    _refresh(origin, path)
    _git(path, "config", "fetch.unpackLimit", "1")
    for number in range(_PUBLICATIONS):
        _publish(origin, f"law-{number}.md", 2_000)
        _refresh(origin, path)
    for name in ("fetch.unpackLimit", "gc.auto", "maintenance.auto"):
        _git(path, "config", "--unset-all", name)
    for name in ("gc.autoDetach", "maintenance.autoDetach"):
        _git(path, "config", name, "false")
    assert len(_packs(path)) == _PUBLICATIONS + 1
    return path


def _refresh(origin: Path, clone: Path) -> None:
    fetch_corpus(clone, repo_url=f"file://{origin}", full_history=True)


def _maintain(clone: Path) -> None:
    """One run of the unit's script in the unit's working directory."""
    text = _SCRIPT.read_text(encoding="utf-8")
    assert text.count("--batch-size=256m") == 1
    script = text.replace("--batch-size=256m", "--batch-size=100k")
    subprocess.run(["bash", "-c", script], cwd=clone, check=True, capture_output=True)


def _packs(clone: Path) -> dict[str, int]:
    return {p.name: p.stat().st_size for p in (clone / ".git/objects/pack").glob("*.pack")}


def _objects(clone: Path) -> set[str]:
    listed = _git(clone, "cat-file", "--batch-all-objects", "--batch-check")
    return set(listed.splitlines())


class TestTheMerge:
    def test_small_packs_become_one_and_the_largest_is_not_rewritten(self, clone: Path) -> None:
        before = _packs(clone)
        largest = max(before, key=lambda name: before[name])
        assert len(before) > _PUBLICATIONS

        _maintain(clone)
        _maintain(clone)

        after = _packs(clone)
        assert len(after) == 2
        assert after[largest] == before[largest]

    def test_a_merged_pack_stays_until_the_next_run(self, clone: Path) -> None:
        """A reader that opened the clone before the run may still turn to it."""
        before = _packs(clone)

        _maintain(clone)

        assert before.items() <= _packs(clone).items()

    def test_history_notes_and_unreachable_objects_survive(self, clone: Path) -> None:
        """What a rewritten origin no longer reaches is evidence too, never garbage."""
        dropped = _git(clone, "rev-parse", "HEAD~2").strip()
        _git(clone, "update-ref", "refs/remotes/origin/main", dropped)
        _git(clone, "reset", "-q", "--hard", dropped)
        _git(clone, "reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all")
        objects, log = _objects(clone), _git(clone, "log", "-p", "--binary", "--all")
        notes = _git(clone, "notes", "--ref", _NOTES, "list")

        _maintain(clone)
        _maintain(clone)

        assert _objects(clone) == objects
        assert _git(clone, "log", "-p", "--binary", "--all") == log
        assert _git(clone, "notes", "--ref", _NOTES, "list") == notes
        assert len(notes.splitlines()) == _PUBLICATIONS + 1
        _git(clone, "fsck", "--full", "--strict")

    def test_a_reader_opened_before_two_runs_still_reads_every_object(self, clone: Path) -> None:
        """The MCP's and the build's `cat-file --batch` can outlive the packs they started with."""
        names = [line.split()[0] for line in sorted(_objects(clone))]
        with subprocess.Popen(
            ["git", "cat-file", "--batch-check"],
            cwd=clone,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as reader:
            assert reader.stdin is not None
            assert reader.stdout is not None
            reader.stdin.write(names[0] + "\n")
            reader.stdin.flush()
            first = reader.stdout.readline()
            _maintain(clone)
            _maintain(clone)
            rest, _ = reader.communicate("\n".join(names[1:]) + "\n")

        assert {first.strip(), *rest.splitlines()} == _objects(clone)

    def test_only_a_stale_leftover_of_a_killed_git_is_removed(self, clone: Path) -> None:
        folder = clone / ".git/objects/pack"
        stale, fresh = folder / "tmp_pack_stale", folder / "tmp_pack_fresh"
        for leftover in (stale, fresh):
            leftover.write_bytes(b"half a pack")
        two_days_ago = time.time() - 2 * 86_400
        os.utime(stale, (two_days_ago, two_days_ago))
        for pack in folder.glob("pack-*"):
            os.utime(pack, (two_days_ago, two_days_ago))
        packs = _packs(clone)

        _maintain(clone)

        assert not stale.exists()
        assert fresh.exists()
        assert packs.items() <= _packs(clone).items()


class TestTheRefreshAfterwards:
    @pytest.mark.parametrize("maintained", [False, True])
    def test_a_refresh_starts_gits_own_housekeeping_only_before_the_first_run(
        self, origin: Path, clone: Path, maintained: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The unmaintained case is #1445 itself: what the refresh unit starts and then kills."""
        if maintained:
            _maintain(clone)
        _publish(origin, "next.md", 2_000)
        trace = clone.parent / "trace"
        monkeypatch.setenv("GIT_TRACE", str(trace))

        _refresh(origin, clone)

        assert ("maintenance run --auto" in trace.read_text(encoding="utf-8")) is not maintained

    def test_a_small_refresh_adds_no_loose_objects(self, origin: Path, clone: Path) -> None:
        """Nothing packs them any more, so they would pile up instead of the packs."""
        _maintain(clone)
        _publish(origin, "next.md", 2_000)
        loose = _git(clone, "count-objects")

        _refresh(origin, clone)

        assert _git(clone, "count-objects") == loose
        assert (clone / "next.md").is_file()


def _stub(folder: Path, name: str, body: str) -> None:
    path = folder / name
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def _condition(tmp_path: Path, *answers: str, code: int = 3) -> int:
    """The unit's one ExecCondition=, as systemd hands it to sh ($$ is $).

    The stub gives the first question the first answer, the second question the
    second one, and is silent after the last. Every question is a line in ``asked``.
    """
    replies = "\n".join(f"{n}) printf '{answer}';;" for n, answer in enumerate(answers, 1))
    _stub(
        tmp_path,
        "systemctl",
        f'[ "$*" = "is-active {_REFRESH} {_RELEASE}" ] || exit 64\n'
        f'echo asked >> "{tmp_path}/asked"\n'
        f'case $(grep -c "" "{tmp_path}/asked") in\n{replies}\nesac\nexit {code}',
    )
    (tmp_path / "asked").unlink(missing_ok=True)
    if not Path("/usr/bin/timeout").exists():  # a Mac (#1453); Linux runs the real one
        _stub(tmp_path, "timeout", 'shift 3\nexec "$@"')
    (condition,) = _directive(_SERVICE, "ExecCondition")
    command = shlex.split(condition.replace("$$", "$"))
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin"}
    return subprocess.run(command, env=env, check=False, capture_output=True).returncode


_BUSY = ("activating", "active", "reloading", "refreshing", "deactivating", "maintenance")


class TestOneHeavyJobAtATime:
    @pytest.mark.parametrize("busy", _BUSY)
    def test_a_running_refresh_or_release_skips_the_run(self, tmp_path: Path, busy: str) -> None:
        """1-254 skips the unit without a failure, so nobody is alerted (systemd.service(5))."""
        assert _condition(tmp_path, f"{busy}\\ninactive\\n") == 1
        assert _condition(tmp_path, f"failed\\n{busy}\\n") == 1
        assert _condition(tmp_path, f"{busy}\\n{busy}\\n", code=0) == 1

    @pytest.mark.parametrize("idle", ["inactive", "failed"])
    def test_an_idle_box_lets_it_run(self, tmp_path: Path, idle: str) -> None:
        assert _condition(tmp_path, f"{idle}\\ninactive\\n") == 0

    @pytest.mark.parametrize(
        "answer",
        [
            "",
            "inactive\\n",
            "unknown\\nunknown\\n",
            "inactive\\nunknown\\n",
            "Failed to connect\\n",
        ],
        ids=["silent", "one-of-two", "unknown", "one-unknown", "message"],
    )
    @pytest.mark.parametrize("code", [0, 1, 4])
    def test_a_status_that_cannot_be_read_fails_the_unit(
        self, tmp_path: Path, answer: str, code: int
    ) -> None:
        """255 is a failure: the run does not start, and the operator is told."""
        assert _condition(tmp_path, answer, code=code) == 255

    @pytest.mark.parametrize("later", ["", "inactive\\n"], ids=["silent", "one-of-two"])
    def test_systemd_is_asked_once(self, tmp_path: Path, later: str) -> None:
        """Of two questions the second could go unanswered, and that read as a skip:
        the run was left out for a week and nobody was told."""
        assert _condition(tmp_path, "inactive\\ninactive\\n", later) == 0
        assert (tmp_path / "asked").read_text(encoding="utf-8") == "asked\n"

    @pytest.mark.parametrize("busy_line", ["activating\\n", "activating\\nunknown\\n"])
    def test_a_busy_unit_beside_an_unreadable_one_is_not_a_skip(
        self, tmp_path: Path, busy_line: str
    ) -> None:
        assert _condition(tmp_path, busy_line) == 255

    @pytest.mark.parametrize(
        "answer", ["inactive\\ninactive\\ninactive\\n", "active\\nfailed\\ninactive\\n"]
    )
    def test_extra_known_statuses_fail_the_unit(self, tmp_path: Path, answer: str) -> None:
        """Exactly two states are required, even when every reported state is known."""
        _stub(tmp_path, "timeout", 'shift 3\nexec "$@"')
        assert _condition(tmp_path, answer) == 255

    @pytest.mark.parametrize("code", [1, 2, 127, 137])
    def test_a_broken_classifier_fails_the_unit(self, tmp_path: Path, code: int) -> None:
        """systemd reads 1-254 as a skip, so a tool's own error code must not get out."""
        _stub(tmp_path, "awk", f"exit {code}")

        assert _condition(tmp_path, "inactive\\ninactive\\n") == 255

    def test_a_refresh_and_a_release_wait_for_a_running_one(self) -> None:
        assert _directive(_SERVICE, "Before") == [f"{_REFRESH} {_RELEASE}"]
        assert not _directive(_SERVICE, "Conflicts")

    def test_the_whole_unit_ends_before_the_drift_check(self) -> None:
        """Started at 02:47 (a minute late at worst), it is over by 03:17.

        systemd grants TimeoutStartSec= to each command, so there is one ExecStart=;
        the condition bounds itself. Ending a run that timed out can take
        TimeoutStopSec= four times: SIGTERM and SIGKILL, each for the stop and the
        final phase (service.c)."""
        (condition,) = _directive(_SERVICE, "ExecCondition")
        (start,) = _directive(_SERVICE, "TimeoutStartSec")
        (stop,) = _directive(_SERVICE, "TimeoutStopSec")
        assert len(_directive(_SERVICE, "ExecStart")) == 1
        assert condition.startswith("/bin/sh -c 'timeout -k 5 30 systemctl ")
        assert not _directive(_SERVICE, "Exec(?:StartPre|StartPost|Stop|StopPost)")

        seconds = 35 + int(start.removesuffix("min")) * 60
        seconds += 4 * int(stop.removesuffix("s"))

        assert _directive(_TIMER, "OnCalendar") == ["Sun *-*-* 02:47:00 UTC"]
        assert seconds < 24 * 60
        assert 48 * 60 + seconds < (60 + 17) * 60


class TestSystemdRunsIt:
    def test_it_is_a_oneshot_that_runs_the_script_of_the_checkout(self) -> None:
        """Before= holds the others back for the length of the run only for a oneshot."""
        unit, service = _SERVICE.read_text(encoding="utf-8").split("\n[Service]\n")

        assert "\nType=oneshot\n" in f"\n{service}"
        assert f"\nExecStart=/opt/lovspor/app/deploy/digitalocean/{_SCRIPT.name}\n" in service
        assert os.access(_SCRIPT, os.X_OK)
        assert "ExecStart=" not in unit

    def test_it_is_skipped_only_where_there_is_no_clone(self) -> None:
        (corpus,) = _directive(_SERVICE, "WorkingDirectory")

        assert corpus == "/opt/lovspor/.cache/lovverk"
        assert _directive(_SERVICE, "ConditionPathExists") == [f"{corpus}/.git"]

    def test_every_dollar_is_escaped_and_no_specifier_is_used(self) -> None:
        """systemd rewrites a single $ and any % before the command sees them."""
        for name in ("ExecCondition", "ExecStart"):
            (line,) = _directive(_SERVICE, name)
            assert not re.search(r"[$%]", line.replace("$$", ""))


class TestItsLimits:
    def test_the_server_keeps_the_processor_and_the_memory(self) -> None:
        assert _directive(_SERVICE, "CPUWeight") == ["idle"]
        assert _directive(_SERVICE, "MemoryMax") == ["512M"]
        assert _directive(_SERVICE, "MemorySwapMax") == ["0"]

    def test_it_can_write_gits_directory_and_nothing_else(self) -> None:
        (corpus,) = _directive(_SERVICE, "WorkingDirectory")

        assert _directive(_SERVICE, "ProtectSystem") == ["strict"]
        assert _directive(_SERVICE, "ReadWritePaths") == [f"{corpus}/.git"]
        assert _directive(_SERVICE, "User") == ["lovspor"]

    def test_a_failure_alerts_and_a_missed_run_waits_a_week(self) -> None:
        """Catching up at boot would meet the server's warm-up, its memory peak."""
        assert _directive(_SERVICE, "OnFailure") == ["lovspor-alert@%n.service"]
        assert not _directive(_TIMER, "Persistent")

    def test_provisioning_enables_the_timer(self) -> None:
        text = (_DEPLOY / "provision.sh").read_text(encoding="utf-8")

        assert "systemctl enable --now lovspor-corpus-maintenance.timer" in text
