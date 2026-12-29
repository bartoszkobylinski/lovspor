"""Refreshing a corpus clone: ask first, then fetch, judge, and only then switch.

A running server reads the files a refresh writes, so these tests pin what a
refresh leaves behind as much as what it returns: nothing at all when nothing
was published, the new revision when a sealed one was, and the old one, whole,
after every failure before the switch.
"""

import contextlib
import json
import os
import shlex
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import pytest

from lovspor.corpus_fetch import CorpusFetchError, fetch_corpus, is_corpus
from lovspor.errors import LovsporError
from lovspor.publication_seal import SealVerificationError
from lovspor.site.capabilities import CapabilityDocument, Checkout
from lovspor.storage.manifest import MANIFEST_VERSION
from lovspor.temporal_attestation import read_attestation
from tests.unit.corpus_publication_support import (
    LAW,
    Consumer,
    new_publication,
    watch_git,
)
from tests.unit.publication_seal_support import attest, git, new_signer, requires_ssh_keygen
from tests.unit.release_fixtures import build, make_world, observer, rename_document

pytestmark = requires_ssh_keygen

_ADDED = LAW.with_name("lov-2.md")
_GUIDE = Path(__file__).resolve().parents[2] / "deploy" / "digitalocean" / "README.md"


@pytest.fixture
def clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Consumer:
    return new_publication(tmp_path, monkeypatch)


def _commands(clone: Consumer, name: str) -> list[list[str]]:
    return [command for command in clone.commands if command[0] == name]


# --- nothing new ---


def test_an_unchanged_remote_costs_one_question_and_writes_nothing(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It compares revisions and reads no corpus file: here none can be opened."""
    for name in (Path("manifest.json"), LAW):
        (clone.path / name).chmod(0o000)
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


# --- a new publication ---


def test_a_sealed_publication_is_activated(clone: Consumer) -> None:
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


def test_several_publications_at_once_are_one_refresh(clone: Consumer) -> None:
    clone.publisher.publish("second")
    head = clone.publisher.publish("third")

    assert clone.refresh().action == "updated"
    assert (clone.head, clone.text) == (head, "third")


def test_a_new_attestation_alone_is_fetched_without_touching_the_files(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sync that publishes no commit can still attest the head again
    (ADR-0012 point 2a): equal heads alone do not mean there is nothing to get."""
    attest(clone.publisher.origin, clone.head, parser_version=4)
    manifest = (clone.path / "manifest.json").stat().st_mtime_ns
    watch_git(monkeypatch, clone)

    assert clone.refresh().action == "unchanged"
    assert _commands(clone, "merge") == []
    assert read_attestation(clone.path, clone.head, 4) is not None
    assert (clone.path / "manifest.json").stat().st_mtime_ns == manifest


def test_what_is_judged_is_what_is_activated_when_the_remote_moves(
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


def test_a_second_fetch_between_verdict_and_switch_changes_nothing(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The commit judged is the commit switched to, by id: not whatever the
    clone's remote-tracking ref says by then."""
    judged = clone.publisher.publish("second")

    def move_the_tracking_ref(command: list[str]) -> None:
        if command[-1:] == ["refs/tags/sync/"]:
            clone.publisher.publish("third", sealed=False)
            git(clone.path, "fetch", "origin")

    watch_git(monkeypatch, clone, move_the_tracking_ref)

    assert clone.refresh().action == "updated"
    assert git(clone.path, "rev-parse", "@{upstream}") != judged
    assert (clone.head, clone.text) == (judged, "second")


# --- a publication that must not be activated ---


def _refused(clone: Consumer, error: type[LovsporError], reason: str) -> None:
    head, text = clone.head, clone.text
    with pytest.raises(error, match=reason):
        clone.refresh()
    assert (clone.head, clone.text) == (head, text)
    assert git(clone.path, "status", "--porcelain") == ""


def test_a_head_whose_seal_has_not_landed_yet_is_held_and_taken_next_time(clone: Consumer) -> None:
    """The seal is pushed a little after main: a check in between holds."""
    head = clone.publisher.publish("second", sealed=False)

    _refused(clone, SealVerificationError, f"no refs/tags/sync/\\* tag points at {head}")
    clone.publisher.seal(head)

    assert clone.refresh().action == "updated"
    assert clone.head == head


def test_a_later_seal_does_not_vouch_for_the_commit_that_arrived(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sealed publication fetched between reading the commit and judging it."""
    clone.publisher.publish("second", sealed=False)

    def fetch_a_sealed_third(command: list[str]) -> None:
        if command == ["rev-parse", "@{upstream}"]:
            clone.publisher.publish("third")
            git(clone.path, "fetch", "origin")

    watch_git(monkeypatch, clone, fetch_a_sealed_third)

    _refused(clone, SealVerificationError, r"no refs/tags/sync/\* tag points at")


def test_a_seal_by_an_unknown_key_is_refused(clone: Consumer, tmp_path: Path) -> None:
    head = clone.publisher.publish("second", sealed=False)
    clone.publisher.seal(head, new_signer(tmp_path / "thief"))

    _refused(clone, SealVerificationError, "signature not accepted")


def test_a_rewritten_history_is_refused_even_when_sealed(clone: Consumer) -> None:
    clone.publisher.publish("second")
    clone.refresh()
    git(clone.publisher.origin, "reset", "-q", "--hard", "HEAD~1")
    clone.publisher.publish("another second")

    _refused(clone, CorpusFetchError, "does not descend from the served")


def test_a_remote_rolled_back_to_an_older_sealed_head_is_refused(clone: Consumer) -> None:
    """``merge --ff-only`` alone calls this "already up to date" and exits 0."""
    clone.publisher.publish("second")
    clone.refresh()
    git(clone.publisher.origin, "reset", "-q", "--hard", "HEAD~1")

    _refused(clone, CorpusFetchError, "does not descend from the served")


@pytest.mark.parametrize(
    ("manifest", "reason"),
    [
        (None, r"git show \w+:manifest\.json"),
        ('{"generated_at": "2026-12-02T00:00:00Z", "docu', "Invalid JSON"),
        (
            f'{{"version": {MANIFEST_VERSION + 1}, "generated_at": "2026-12-02T00:00:00Z"}}',
            f"unsupported manifest version {MANIFEST_VERSION + 1}",
        ),
    ],
    ids=["absent", "cut short", "a newer version"],
)
def test_a_sealed_revision_the_server_could_not_read_is_refused(
    clone: Consumer, manifest: str | None, reason: str
) -> None:
    """Every answer starts from the manifest, so switching would take every tool down."""
    (clone.publisher.origin / "manifest.json").unlink()
    if manifest is not None:
        (clone.publisher.origin / "manifest.json").write_text(manifest, encoding="utf-8")
    clone.publisher.push("second")

    _refused(clone, CorpusFetchError, reason)

    clone.publisher.publish("third")
    assert clone.refresh().action == "updated"
    assert clone.text == "third"


def test_a_pinned_clone_is_never_moved(clone: Consumer) -> None:
    """A detached HEAD is how a clone is pinned to one revision."""
    git(clone.path, "checkout", "-q", "--detach")
    clone.publisher.publish("second")

    _refused(clone, CorpusFetchError, "HEAD does not point to a branch")


def test_without_a_signers_file_any_fast_forward_is_taken(clone: Consumer) -> None:
    head = clone.publisher.publish("second", sealed=False)

    result = fetch_corpus(
        clone.path, repo_url=f"file://{clone.publisher.origin}", full_history=True
    )

    assert (result.action, clone.head) == ("updated", head)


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


_SEND_A_PART = """
import os, subprocess, sys
left = 100_000
with subprocess.Popen(["git", "upload-pack", *sys.argv[1:]], stdout=subprocess.PIPE) as sender:
    while left > 0 and (part := os.read(sender.stdout.fileno(), left)):
        left -= os.write(1, part)
    sender.kill()
"""


def test_a_connection_lost_during_the_download_leaves_the_served_files(clone: Consumer) -> None:
    """The question is answered; then the sender dies 100 kB into the pack."""
    (clone.publisher.origin / "large.bin").write_bytes(os.urandom(400_000))
    head = clone.publisher.publish("second")
    sender = shlex.join([sys.executable, "-c", _SEND_A_PART])
    git(clone.path, "config", "remote.origin.uploadpack", sender)

    _refused(clone, CorpusFetchError, "git fetch origin")

    git(clone.path, "config", "--unset", "remote.origin.uploadpack")
    assert clone.refresh().action == "updated"
    assert clone.head == head


@pytest.mark.parametrize("kept", [None, 10], ids=["missing", "damaged"])
def test_a_publication_with_a_broken_object_is_never_switched_to(
    clone: Consumer, kept: int | None
) -> None:
    """git proves every object it receives; the repaired publication is then taken."""
    head = clone.publisher.publish("second")
    origin = clone.publisher.origin
    law = git(origin, "rev-parse", f"{head}:{LAW.as_posix()}")
    stored = origin / ".git" / "objects" / law[:2] / law[2:]
    whole = stored.read_bytes()
    stored.unlink()
    if kept is not None:
        stored.write_bytes(whole[:kept])

    _refused(clone, CorpusFetchError, "git fetch origin")

    stored.write_bytes(whole)
    assert clone.refresh().action == "updated"
    assert (clone.head, clone.text) == (head, "second")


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


def _switch_cut_short(clone: Consumer) -> Path:
    """What git leaves when it is killed while writing files: some of the new
    revision's, changed and added ones, under the old HEAD and index, and its lock."""
    (clone.publisher.origin / _ADDED).write_text("a new act", encoding="utf-8")
    clone.publisher.publish("second")
    (clone.path / LAW).write_text("second", encoding="utf-8")
    (clone.path / _ADDED).write_text("a new act", encoding="utf-8")
    lock = clone.path / ".git" / "index.lock"
    lock.touch()
    return lock


def test_a_switch_cut_short_is_reported_and_never_overwritten(clone: Consumer) -> None:
    """Restoring the files is the operator's step, so every later run refuses."""
    head = clone.head
    lock = _switch_cut_short(clone)

    with pytest.raises(CorpusFetchError, match=r"index\.lock"):
        clone.refresh()
    lock.unlink()
    with pytest.raises(CorpusFetchError, match="would be overwritten by merge"):
        clone.refresh()

    assert (clone.head, clone.text) == (head, "second")
    assert (clone.path / _ADDED).exists()


def test_the_documented_repair_lets_the_next_run_finish(clone: Consumer) -> None:
    """``reset --hard`` keeps the files the new revision added, and they alone
    would stop every later run."""
    guide = _GUIDE.read_text(encoding="utf-8")
    _switch_cut_short(clone).unlink()

    for command in ("reset --hard HEAD", "clean -f -d"):
        assert f"git -C /opt/lovspor/.cache/lovverk {command}" in guide
        git(clone.path, *command.split())

    assert git(clone.path, "status", "--porcelain") == ""
    assert clone.refresh().action == "updated"
    assert (clone.text, (clone.path / _ADDED).read_text("utf-8")) == ("second", "a new act")


def test_a_switch_that_wrote_every_file_but_not_the_head_is_finished_by_the_next_run(
    clone: Consumer,
) -> None:
    """git moves HEAD last. The files are the verified ones, whole, so the next
    run needs no operator to complete it."""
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


# --- the first clone ---


def _first_clone(clone: Consumer, dest: Path, full_history: bool = True) -> str:
    return fetch_corpus(
        dest,
        repo_url=f"file://{clone.publisher.origin}",
        full_history=full_history,
        allowed_signers=clone.publisher.signer.signers,
    ).action


@pytest.mark.parametrize("full_history", [True, False])
def test_a_first_clone_of_a_sealed_head_holds_the_corpus(
    clone: Consumer, tmp_path: Path, full_history: bool
) -> None:
    dest = tmp_path / "fresh"

    assert _first_clone(clone, dest, full_history) == "cloned"
    assert json.loads((dest / "manifest.json").read_text(encoding="utf-8"))["text"] == "first"
    assert git(dest, "status", "--porcelain") == ""


def test_a_first_clone_of_an_unsealed_head_leaves_no_corpus_to_serve(
    clone: Consumer, tmp_path: Path
) -> None:
    clone.publisher.publish("second", sealed=False)
    dest = tmp_path / "fresh"

    with pytest.raises(SealVerificationError):
        _first_clone(clone, dest)

    assert not is_corpus(dest)
    assert [path.name for path in dest.iterdir()] == [".git"]


def _fresh_clone_overtaken(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch, *, sealed: bool
) -> tuple[Consumer, str]:
    """A first clone whose download brings "second", and whose fetch after it
    already brings "third": exactly one of the two is sealed."""
    downloaded = clone.publisher.publish("second", sealed=sealed)
    fresh = Consumer(clone.path.with_name("fresh"), clone.publisher)

    def publish_a_third(command: list[str]) -> None:
        if command[:2] == ["config", "--add"]:
            clone.publisher.publish("third", sealed=not sealed)

    watch_git(monkeypatch, fresh, publish_a_third)
    return fresh, downloaded


def test_a_first_clone_writes_the_head_it_judged(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    fresh, downloaded = _fresh_clone_overtaken(clone, monkeypatch, sealed=True)

    assert fresh.refresh().action == "cloned"
    assert (fresh.head, fresh.text) == (downloaded, "second")


def test_a_later_seal_does_not_vouch_for_the_head_of_a_first_clone(
    clone: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    fresh, downloaded = _fresh_clone_overtaken(clone, monkeypatch, sealed=False)

    with pytest.raises(SealVerificationError, match=f"tag points at {downloaded}"):
        fresh.refresh()
    assert not is_corpus(fresh.path)


# --- a site build at the same time ---


def test_a_release_built_while_the_clone_moves_is_the_one_of_its_pinned_commit(
    tmp_path: Path,
) -> None:
    """The build resolves the corpus commit once and emits from its objects."""
    world = make_world(tmp_path / "world")
    git(world.corpus, "branch", "-M", "main")
    clone = tmp_path / "clone"
    refresh = partial(fetch_corpus, clone, repo_url=f"file://{world.corpus}", full_history=True)
    refresh()
    served = world._replace(corpus=clone)
    moved: list[str] = []

    def move_the_clone_then_observe(checkout: Checkout) -> CapabilityDocument:
        rename_document(world)
        moved.append(refresh().action)
        return observer()(checkout)

    undisturbed = build(served, tmp_path / "quiet")
    disturbed = build(served, tmp_path / "busy", observe=move_the_clone_then_observe)

    assert moved == ["updated"]
    assert disturbed.release_content_id == undisturbed.release_content_id
