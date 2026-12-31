"""The tree a build writes beside a live one: links for what is unchanged, never a write to it."""

import hashlib
import os
from pathlib import Path

import pytest

from lovspor.publish.inventory import PublishError
from lovspor.publish.tree import Tree
from lovspor.release.build import build_release
from lovspor.release.check import check_envelope
from lovspor.release.errors import EnvelopeError
from lovspor.site.fingerprint import Known
from tests.unit.release_fixtures import World, build, make_world, observer, request_for

NAME = "lov/a/index.html"


@pytest.fixture
def live(tmp_path: Path) -> Path:
    root = tmp_path / "live"
    (root / "lov/a").mkdir(parents=True)
    (root / NAME).write_bytes(b"same")
    return root


def test_unchanged_bytes_are_the_live_file_itself(tmp_path: Path, live: Path) -> None:
    tree = Tree(tmp_path / "new", live)
    tree.write(NAME, b"same")

    assert (tree.root / NAME).samefile(live / NAME)
    assert tree.digests == {NAME: Known(hashlib.sha256(b"same").hexdigest(), None)}


@pytest.mark.parametrize("data", [b"else", b"longer than it was", b""])
def test_changed_bytes_are_a_file_of_their_own(tmp_path: Path, live: Path, data: bytes) -> None:
    tree = Tree(tmp_path / "new", live)
    tree.write(NAME, data)

    assert (tree.root / NAME).read_bytes() == data
    assert (live / NAME).read_bytes() == b"same"
    assert (live / NAME).stat().st_nlink == 1
    assert tree.digests == {NAME: Known(hashlib.sha256(data).hexdigest(), None)}


def test_a_name_that_is_already_there_is_never_opened(tmp_path: Path, live: Path) -> None:
    tree = Tree(tmp_path / "new", live)
    tree.write(NAME, b"same")

    for data in (b"else", b"same"):
        with pytest.raises(PublishError, match="cannot make"):
            tree.write(NAME, data)
    assert (live / NAME).read_bytes() == b"same"


@pytest.mark.parametrize("damage", ["missing", "symlink", "directory", "parent is a file"])
def test_a_live_name_that_is_no_regular_file_is_written_anew(
    tmp_path: Path, live: Path, damage: str
) -> None:
    source = live / NAME
    source.unlink()
    if damage == "symlink":
        (tmp_path / "elsewhere").write_bytes(b"same")
        source.symlink_to(tmp_path / "elsewhere")
    elif damage == "directory":
        source.mkdir()
    elif damage == "parent is a file":
        source.parent.rmdir()
        source.parent.write_bytes(b"")
    tree = Tree(tmp_path / "new", live)
    tree.write(NAME, b"same")

    written = tree.root / NAME
    assert written.read_bytes() == b"same"
    assert not written.is_symlink()
    assert written.stat().st_nlink == 1


def test_a_link_that_cannot_be_made_refuses_the_build(
    tmp_path: Path, live: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_link(*_: object) -> None:
        raise OSError("Too many links")

    monkeypatch.setattr(os, "link", no_link)
    with pytest.raises(PublishError, match="Too many links"):
        Tree(tmp_path / "new", live).write(NAME, b"same")


@pytest.mark.parametrize("beside", [True, False])
def test_a_folder_that_cannot_be_made_refuses_the_build(
    tmp_path: Path, live: Path, beside: bool
) -> None:
    tree = Tree(tmp_path / "new", live if beside else None)
    tree.write("lov/a", b"a file where a folder must be")
    with pytest.raises(PublishError, match="cannot make"):
        tree.write(NAME, b"same")


def test_with_nothing_live_a_file_from_an_earlier_build_is_replaced(tmp_path: Path) -> None:
    tree = Tree(tmp_path / "out")
    tree.write(NAME, b"old")
    tree.write(NAME, b"new")

    assert (tree.root / NAME).read_bytes() == b"new"


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return make_world(tmp_path_factory.mktemp("tree-world"))


def test_a_damaged_live_page_is_made_anew_and_the_live_one_left_alone(
    world: World, tmp_path: Path
) -> None:
    """The damage keeps the size and the times, so only its bytes tell."""
    releases = tmp_path / "releases"
    first = releases / build(world, releases).release_content_id
    page = sorted((first / "corpus/lov").rglob("paragraf/*/index.html"))[0]
    sound, times = page.read_bytes(), page.stat()
    page.write_bytes(sound.replace(b"<", b"(", 1))
    os.utime(page, ns=(times.st_atime_ns, times.st_mtime_ns))
    damaged = page.read_bytes()

    later = observer("2026-08-10T09:00:00Z", ready=False)
    second = releases / build(world, releases, first.name, later).release_content_id

    assert second != first
    remade = second / page.relative_to(first)
    assert remade.read_bytes() == sound
    assert remade.stat().st_nlink == 1
    assert page.read_bytes() == damaged
    assert check_envelope(second).release_content_id == second.name


def test_a_file_changed_on_the_disk_after_it_was_made_is_refused(
    world: World, tmp_path: Path
) -> None:
    """The first id is of the bytes as made; the final check reads the disk and disagrees."""
    releases = tmp_path / "releases"

    def rot(step: str) -> None:
        if step == "linked":
            (staging,) = releases.glob(".build-*")
            robots = staging / "corpus/robots.txt"
            robots.write_bytes(robots.read_bytes() + b"\n")

    with pytest.raises(EnvelopeError, match="the trees hash to"):
        build_release(request_for(world, releases), observer(), None, rot)
    assert not list(releases.iterdir())
