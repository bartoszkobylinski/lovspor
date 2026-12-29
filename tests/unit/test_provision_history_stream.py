"""The scan of removed headings reads git's log as a stream (#1261).

The log of every change is larger than the text of the corpus, and it used to be held whole.
These tests hold the stream against that reading: the same answer for every kind of history, no
answer at all when git fails or is cut off, and a peak that does not follow the log's size.
"""

import os
import subprocess
import tracemalloc
from collections.abc import Iterator
from pathlib import Path

import pytest

from lovspor.publish import provision_history
from lovspor.publish.provision_history import (
    _REMOVED_HEADINGS_LOG,
    _git_lines,
    parse_removed_pids,
    removed_pids_by_path,
)
from tests.unit.test_publish_redirects import _doc, _git, _head, _repo

LOG = "git log --first-parent --no-renames --diff-filter=DM -p -U0 --no-color --no-ext-diff"

A = "lover/a.md"

ONE_HEADING = (
    "diff --git a/lover/a.md b/lover/a.md\n--- a/lover/a.md\n@@ -1 +0,0 @@\n-### § 1. En\n"
)
"""A log that is whole as far as it goes."""


def _held_whole(repo: Path, sha: str) -> dict[str, frozenset[str]]:
    """The reading before #1261: the whole log as one string, then its lines."""
    command = [*LOG.split(), "--format=", sha, "--", "lover", "forskrifter"]
    command[1:1] = ["-c", "core.quotePath=false"]
    log = subprocess.run(command, cwd=repo, capture_output=True, encoding="utf-8", check=True)
    return parse_removed_pids(log.stdout)


def _commit(repo: Path, day: int, files: dict[str, str | None]) -> None:
    """One commit that writes these files; ``None`` deletes one."""
    for name, text in files.items():
        if text is None:
            (repo / name).unlink()
        else:
            (repo / name).write_bytes(text.encode("utf-8"))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", f"day {day}", day=day)


def _act(*pids: str) -> str:
    return _doc("A", "lov/2020-01-01-1", pids)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _repo(tmp_path)


# --- the same answer as before ---


def test_every_kind_of_change_is_read_as_before(repo: Path) -> None:
    deleted, old, new, rule = "lover/x.md", "lover/old.md", "lover/new.md", "forskrifter/b.md"
    first = {A: _act("1", "2", "35 a"), deleted: _act("7"), old: _act("4"), rule: _act("1", "9")}
    _commit(repo, 1, {**first, "README.md": _act("88")})
    _commit(repo, 2, {A: _act("1", "35 a"), rule: _act("1", "9", "10")})
    _git(repo, "mv", old, new)
    _commit(repo, 3, {deleted: None})
    _commit(repo, 4, {rule: _act("10"), "README.md": None})

    removed = removed_pids_by_path(repo, _head(repo))

    assert removed == {
        A: frozenset({"2"}),
        deleted: frozenset({"7"}),
        old: frozenset({"4"}),
        rule: frozenset({"1", "9"}),
    }
    assert list(removed.items()) == list(_held_whole(repo, _head(repo)).items())


@pytest.mark.parametrize(
    "between",
    [
        "Tekst\u2028-### § 90. Linjeskille\n",
        "Tekst\x0c-### § 91. Sideskift\n",
        "Tekst\x85-### § 92. Neste linje\n",
        "Tekst\x1ediff --git a/lover/x.md b/lover/x.md\n",
        "Vognretur\r-### § 93. Alene\n",
        "Vognretur\r\n### § 94. Med linjeskift\r\n",
        "-- a/lover/annen.md\n",
        "@@ -1 +1 @@\n",
        "diff --git a/lover/x.md b/lover/x.md\n",
        "Æøå, §§ og \u2013 «tegn» \u00a0 \ufeff\n",
    ],
)
def test_a_line_ends_where_it_ended_before(repo: Path, between: str) -> None:
    """Text of the corpus can look like a line break or like git's own words."""
    path = "lover/blåbær.md"
    _commit(repo, 1, {path: f"### § 1. En\n\n{between}\n### § 2. To, uten linjeslutt"})
    _commit(repo, 2, {path: "### § 3. Tre"})
    _commit(repo, 3, {path: None})

    removed = removed_pids_by_path(repo, _head(repo))

    assert removed[path] >= {"1", "2", "3"}
    assert removed == _held_whole(repo, _head(repo))


def test_scan_stops_at_the_requested_commit(repo: Path) -> None:
    _commit(repo, 1, {A: _act("1", "2", "3")})
    _commit(repo, 2, {A: _act("1", "3")})
    earlier = _head(repo)
    _commit(repo, 3, {A: _act("3")})

    assert removed_pids_by_path(repo, earlier) == {A: frozenset({"2"})}
    assert removed_pids_by_path(repo, _head(repo)) == {A: frozenset({"1", "2"})}


def test_a_history_that_removed_nothing_is_empty(repo: Path) -> None:
    _commit(repo, 1, {A: _act("1")})
    _commit(repo, 2, {})

    assert removed_pids_by_path(repo, _head(repo)) == _held_whole(repo, _head(repo)) == {}


def test_a_clone_without_its_older_history_gives_what_it_holds(repo: Path, tmp_path: Path) -> None:
    """As before: nothing is made up for the part that is not there, and nothing fails."""
    _commit(repo, 1, {A: _act("1", "2")})
    _commit(repo, 2, {A: _act("1")})
    _commit(repo, 3, {A: _act("3")})
    shallow = tmp_path / "shallow"
    _git(tmp_path, "clone", "-q", "--depth", "2", repo.as_uri(), str(shallow))

    removed = removed_pids_by_path(shallow, _head(shallow))

    assert removed == _held_whole(shallow, _head(shallow)) == {A: frozenset({"1"})}
    assert removed_pids_by_path(repo, _head(repo)) == {A: frozenset({"1", "2"})}


# --- no answer from a log that is not whole ---


def test_a_failure_of_git_is_not_an_empty_history(repo: Path) -> None:
    _commit(repo, 1, {A: _act("1")})

    with pytest.raises(subprocess.CalledProcessError) as failure:
        removed_pids_by_path(repo, "f" * 40)

    assert failure.value.returncode == 128
    assert "bad object" in failure.value.stderr


def test_a_history_with_a_lost_version_gives_no_answer(repo: Path) -> None:
    """Git writes what the last commit removed, and then fails at the version it cannot read."""
    _commit(repo, 1, {A: _act("1", "2")})
    lost = _file_of(repo, f"HEAD:{A}")
    _commit(repo, 2, {A: _act("1")})
    _commit(repo, 3, {A: _act("3")})
    lost.unlink()

    lines = _git_lines(repo, [*_REMOVED_HEADINGS_LOG, _head(repo)])
    assert "-### § 1. Tittel" in [next(lines) for _ in range(6)]
    with pytest.raises(subprocess.CalledProcessError) as failure:
        removed_pids_by_path(repo, _head(repo))
    assert "unable to read" in failure.value.stderr


def _file_of(repo: Path, version: str) -> Path:
    """Where git keeps one version of a file that was just committed."""
    command = ["git", "rev-parse", version]
    sha = subprocess.run(command, cwd=repo, capture_output=True, text=True, check=True).stdout
    return repo / ".git" / "objects" / sha[:2] / sha[2:].strip()


def _stand_in(folder: Path, monkeypatch: pytest.MonkeyPatch, log: bytes, end: str) -> None:
    """A git that writes ``log`` and then does what ``end`` says."""
    (folder / "log").write_bytes(log)
    program = folder / "git"
    program.write_text(f"#!/bin/sh\ncat '{folder}/log'\n{end}\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder), prepend=os.pathsep)


@pytest.mark.parametrize(
    "end",
    ["echo 'fatal: out of memory' >&2; exit 128", "kill -9 $$", "echo; exit 1", "exit 0"],
)
def test_a_log_that_is_cut_off_gives_no_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: str
) -> None:
    """One heading was read already when the log ends inside a character."""
    _stand_in(tmp_path, monkeypatch, f"{ONE_HEADING}-På".encode()[:-1], end)

    with pytest.raises((subprocess.CalledProcessError, UnicodeDecodeError)):
        removed_pids_by_path(tmp_path, "HEAD")


@pytest.mark.parametrize(
    ("end", "code"),
    [
        ("exit 1", 1),
        ("kill -9 $$", -9),
        ("exec 1>&-; sleep 0.3; exit 3", 3),
    ],
    ids=["fails", "killed", "fails a moment after its last line"],
)
def test_whole_lines_from_a_git_that_did_not_finish_give_no_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: str, code: int
) -> None:
    """Nothing in the text shows that the rest is missing: only git's end tells it."""
    _stand_in(tmp_path, monkeypatch, ONE_HEADING.encode(), f"echo 'no memory' >&2; {end}")

    with pytest.raises(subprocess.CalledProcessError) as failure:
        removed_pids_by_path(tmp_path, "HEAD")

    assert (failure.value.returncode, failure.value.stderr) == (code, "no memory\n")


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> "list[subprocess.Popen[str]]":
    """The processes that the scan starts."""
    processes: list[subprocess.Popen[str]] = []
    real = subprocess.Popen

    def remember(*args: object, **more: object) -> "subprocess.Popen[str]":
        processes.append(real(*args, **more))  # type: ignore[call-overload]
        return processes[-1]

    monkeypatch.setattr(provision_history.subprocess, "Popen", remember)
    return processes


def test_a_reader_that_stops_ends_git_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: "list[subprocess.Popen[str]]"
) -> None:
    """Git can be busy for long with nothing to write, so nobody waits for its next line."""
    _stand_in(tmp_path, monkeypatch, ONE_HEADING.encode(), "exec sleep 5")
    lines = _git_lines(tmp_path, ["log"])

    next(lines)
    running = [process.poll() for process in started]
    lines.close()

    assert running == [None]
    assert started[0].returncode == -9


def test_a_reader_that_fails_leaves_no_git_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: "list[subprocess.Popen[str]]"
) -> None:
    """Not even while the error, and with it every frame it went through, is still held."""

    def fail(lines: Iterator[str]) -> dict[str, frozenset[str]]:
        raise ValueError(next(lines))

    _stand_in(tmp_path, monkeypatch, ONE_HEADING.encode(), "exec sleep 5")
    monkeypatch.setattr(provision_history, "_removed_pids", fail)

    with pytest.raises(ValueError, match="diff --git") as held:
        removed_pids_by_path(tmp_path, "HEAD")

    assert (held.type, started[0].returncode) == (ValueError, -9)


# --- the memory ---


def _peak_of(repo: Path, lines: int) -> int:
    """Bytes that Python holds at most while it reads a log of ``lines`` removed lines."""
    text = f"{'Tekst. ' * 12}\n" * lines
    _commit(repo, 1, {A: f"### § 1. En\n{text}### § 2. To\n"})
    _commit(repo, 2, {A: None})
    tracemalloc.start()
    try:
        assert removed_pids_by_path(repo, _head(repo)) == {A: frozenset({"1", "2"})}
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_the_peak_does_not_follow_the_size_of_the_log(tmp_path: Path) -> None:
    """A log of 8 MB. Held whole, it takes that and its lines on top."""
    small, large = _repo(tmp_path / "small"), _repo(tmp_path / "large")

    assert _peak_of(large, 100_000) < _peak_of(small, 1_000) + 300_000


def test_git_is_told_to_keep_its_own_memory_small() -> None:
    """Options of git itself, so they stand before its command. They change no output."""
    options = _REMOVED_HEADINGS_LOG[: _REMOVED_HEADINGS_LOG.index("log")]

    assert options == (
        "-c",
        "core.packedGitWindowSize=8m",
        "-c",
        "core.packedGitLimit=64m",
        "-c",
        "core.deltaBaseCacheLimit=16m",
    )
