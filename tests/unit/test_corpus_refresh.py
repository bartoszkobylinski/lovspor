"""Refreshing a corpus clone: ask first, then fetch, and only then switch.

A running server reads the files a refresh writes, so these tests pin what a
refresh leaves behind as much as what it returns: nothing at all when nothing
was published, the new revision when one was, and the old one, whole, after
every kind of failure.
"""

import contextlib
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from lovspor.corpus_fetch import CorpusFetchError
from lovspor.errors import LovsporError
from lovspor.temporal_attestation import read_attestation
from tests.unit.corpus_publication_support import (
    LAW,
    Consumer,
    new_publication,
    watch_git,
)
from tests.unit.publication_seal_support import attest, git, requires_ssh_keygen

pytestmark = requires_ssh_keygen


@pytest.fixture
def clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Consumer:
    return new_publication(tmp_path, monkeypatch)


def _commands(clone: Consumer, name: str) -> list[list[str]]:
    return [command for command in clone.commands if command[0] == name]


# --- nothing new ---


def test_an_unchanged_remote_costs_one_question_and_writes_nothing(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = clone.files()
    watch_git(monkeypatch, clone)

    result = clone.refresh()

    assert result.action == "unchanged"
    assert len(_commands(clone, "ls-remote")) == 1
    assert {command[0] for command in clone.commands} <= {
        "config",
        "rev-parse",
        "ls-remote",
        "show-ref",
    }
    assert clone.files() == before


def test_an_unchanged_check_reads_no_corpus_file(clone: Consumer) -> None:
    """Nor does it need to: the check compares revisions, and here neither the
    manifest nor the law could be read."""
    git(clone.path, "update-index", "--assume-unchanged", "manifest.json", str(LAW))
    (clone.path / "manifest.json").write_bytes(b"\xff not json")
    (clone.path / LAW).chmod(0o000)

    assert clone.refresh().action == "unchanged"


# --- a new publication ---


def test_a_publication_is_activated(clone: Consumer) -> None:
    head = clone.publisher.publish("second")

    result = clone.refresh()

    assert result.action == "updated"
    assert (clone.head, clone.text) == (head, "second")
    assert read_attestation(clone.path, head, 3) is not None
    assert git(clone.path, "status", "--porcelain") == ""


def test_the_manifest_is_written_after_the_laws_it_describes(clone: Consumer) -> None:
    """The running server drops its caches when the manifest changes. Were a law
    written after it, the old text could be read and kept until the next revision."""
    clone.publisher.publish("second")
    clone.refresh()

    law, manifest = (clone.path / LAW).stat(), (clone.path / "manifest.json").stat()
    assert law.st_mtime_ns <= manifest.st_mtime_ns
    assert LAW.parts[0] < "manifest.json"


def test_several_publications_at_once_are_one_refresh(clone: Consumer) -> None:
    clone.publisher.publish("second")
    head = clone.publisher.publish("third")

    assert clone.refresh().action == "updated"
    assert (clone.head, clone.text) == (head, "third")


def test_a_new_attestation_alone_is_fetched_without_touching_the_files(clone: Consumer) -> None:
    """A sync that publishes no commit can still attest the head again
    (ADR-0012 point 2a): equal heads alone do not mean there is nothing to get."""
    attest(clone.publisher.origin, clone.head, parser_version=4)
    manifest = (clone.path / "manifest.json").stat().st_mtime_ns

    assert clone.refresh().action == "unchanged"
    assert read_attestation(clone.path, clone.head, 4) is not None
    assert (clone.path / "manifest.json").stat().st_mtime_ns == manifest


def test_what_is_fetched_is_what_is_activated_when_the_remote_moves(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two publications land mid-run: one after the question, one after the fetch."""
    clone.publisher.publish("second")
    later = {"ls-remote": "third", "fetch": "fourth"}
    heads: dict[str, str] = {}

    def publish_after(command: list[str]) -> None:
        if text := later.pop(command[0], None):
            heads[text] = clone.publisher.publish(text)

    watch_git(monkeypatch, clone, publish_after)

    assert clone.refresh().action == "updated"
    assert (clone.head, clone.text) == (heads["third"], "third")
    assert clone.refresh().action == "updated"
    assert (clone.head, clone.text) == (heads["fourth"], "fourth")


# --- a publication that must not be activated ---


def _refused(clone: Consumer, error: type[LovsporError], reason: str) -> None:
    head, text = clone.head, clone.text
    with pytest.raises(error, match=reason):
        clone.refresh()
    assert (clone.head, clone.text) == (head, text)
    assert git(clone.path, "status", "--porcelain") == ""


def test_a_pinned_clone_is_never_moved(clone: Consumer) -> None:
    """A detached HEAD is how a clone is pinned to one revision."""
    git(clone.path, "checkout", "-q", "--detach")
    clone.publisher.publish("second")

    _refused(clone, CorpusFetchError, "HEAD does not point to a branch")


# --- a remote that cannot be read ---


def test_an_unreachable_remote_changes_nothing_and_the_next_run_recovers(clone: Consumer) -> None:
    head = clone.publisher.publish("second")
    origin = clone.publisher.origin
    away = origin.rename(origin.with_name("away"))
    before = clone.files()

    with pytest.raises(CorpusFetchError, match="git ls-remote origin"):
        clone.refresh()
    assert clone.files() == before

    away.rename(origin)
    assert clone.refresh().action == "updated"
    assert clone.head == head


def test_a_connection_lost_during_the_download_leaves_the_served_files(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone.publisher.publish("second")
    origin = clone.publisher.origin
    away = origin.with_name("away")
    lost = iter(["lost"])

    def lose_it(command: list[str]) -> None:
        if command[0] == "ls-remote" and next(lost, None):
            origin.rename(away)

    watch_git(monkeypatch, clone, lose_it)
    _refused(clone, CorpusFetchError, "git fetch origin")

    away.rename(origin)
    assert clone.refresh().action == "updated"


def test_a_remote_without_a_main_branch_is_an_error(clone: Consumer) -> None:
    git(clone.publisher.origin, "branch", "-m", "main", "other")

    _refused(clone, CorpusFetchError, "publishes no refs/heads/main")


# --- an interrupted run ---


def test_a_run_stopped_between_download_and_switch_is_finished_by_the_next(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    head = clone.publisher.publish("second")
    stop = iter(["stop"])

    def stopped(command: list[str]) -> None:
        if command[0] == "fetch" and next(stop, None):
            raise KeyboardInterrupt

    watch_git(monkeypatch, clone, stopped)
    with pytest.raises(KeyboardInterrupt):
        clone.refresh()
    assert clone.text == "first"

    assert clone.refresh().action == "updated"
    assert (clone.head, clone.text) == (head, "second")


def test_a_switch_cut_short_is_reported_and_never_overwritten(clone: Consumer) -> None:
    """Killed while git was writing files: some are new, HEAD is still old.
    Restoring them is the operator's step, so the next run refuses."""
    head = clone.head
    clone.publisher.publish("second")
    (clone.path / LAW).write_text("half of the second", encoding="utf-8")

    with pytest.raises(CorpusFetchError, match="would be overwritten by merge"):
        clone.refresh()

    assert (clone.head, clone.text) == (head, "half of the second")


def test_a_lock_left_by_a_killed_git_stops_the_switch(clone: Consumer) -> None:
    clone.publisher.publish("second")
    lock = clone.path / ".git" / "index.lock"
    lock.touch()

    with pytest.raises(CorpusFetchError, match=r"index\.lock"):
        clone.refresh()
    assert clone.text == "first"

    lock.unlink()
    assert clone.refresh().action == "updated"


def test_a_switch_that_wrote_every_file_but_not_the_head_is_finished_by_the_next_run(
    clone: Consumer,
) -> None:
    """git moves HEAD last. The files are the new ones, whole, so the next run
    needs no operator to complete it."""
    head = clone.publisher.publish("second")
    lock = clone.path / ".git" / "refs" / "heads" / "main.lock"
    lock.touch()

    with pytest.raises(CorpusFetchError, match=r"main\.lock"):
        clone.refresh()
    assert (clone.head != head, clone.text) == (True, "second")

    lock.unlink()
    assert clone.refresh().action == "updated"
    assert (clone.head, clone.text) == (head, "second")
    assert git(clone.path, "status", "--porcelain") == ""


def test_two_runs_at_once_leave_a_whole_revision_and_the_next_run_the_published_one(
    clone: Consumer,
) -> None:
    """systemd never runs the unit twice at once, but an operator may start the
    command beside it. git's own locks then fail a run, or both, and mix nothing."""
    old = clone.head
    new = clone.publisher.publish("second")

    def attempt(_number: int) -> None:
        with contextlib.suppress(CorpusFetchError):
            clone.refresh()

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(attempt, range(2)))

    assert (clone.head, clone.text) in {(old, "first"), (new, "second")}
    assert git(clone.path, "status", "--porcelain") == ""
    clone.refresh()
    assert (clone.head, clone.text) == (new, "second")


# --- a site build at the same time ---


def test_a_build_pinned_to_the_old_revision_reads_it_through_a_refresh(clone: Consumer) -> None:
    """A release emits from the objects of the commit it resolved at its start."""
    pinned = clone.head
    clone.publisher.publish("second")
    read = ["git", "cat-file", "--batch"]
    with subprocess.Popen(
        read, cwd=clone.path, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as build:
        assert clone.refresh().action == "updated"
        out, _ = build.communicate(f"{pinned}:{LAW}\n")

    assert out.splitlines()[1] == "first"
