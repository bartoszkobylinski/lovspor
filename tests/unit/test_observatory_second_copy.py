"""docs/operations.md, "a second copy of the evidence": the commands themselves are run.

The blocks are taken out of the document and only their paths are replaced, so the document
cannot say one thing and the archive do another.
"""

import os
import re
import subprocess
import sys
import textwrap
from datetime import UTC, datetime
from pathlib import Path

import pytest

from lovspor.observatory.log import verify_snapshot
from lovspor.observatory.model import Tombstone
from lovspor.observatory.storage import ENV_CORPUS_ROOT
from tests.unit.test_observatory_log import make_log, observation

_OPERATIONS_DOC = Path(__file__).parents[2] / "docs" / "operations.md"
_CHECKED = "artifacts checked: {}\nsnapshot ok\n"
_MISSING = "records are missing or changed: {}\n"
_GONE = "only in the older copy: {}\n"
_MAKE, _COMPARE, _REMOVALS, _REGISTRY, _DECISIONS = range(5)
"""The blocks of the section, in order: they share the variables of the first."""


def _blocks() -> list[str]:
    section = _OPERATIONS_DOC.read_text(encoding="utf-8").partition(
        "## Observatory: a second copy of the evidence\n"
    )[2]
    blocks = re.findall(r"```bash\n(.*?)```", section.partition("\n## ")[0], re.DOTALL)
    return [textwrap.dedent(block) for block in blocks]


def _run(tmp_path: Path, block: int, **paths: Path | str) -> subprocess.CompletedProcess[str]:
    """One block with these paths, and an ``uv`` that starts the engine under test.

    What stands in ``bin`` already counts before the commands of the system.
    """
    given = "".join(f'{name}="{path}"\n' for name, path in paths.items())
    script = given + re.sub(r'(?m)^[A-Z]+=".*"\n', "", _blocks()[block])
    tools = tmp_path / "bin"
    tools.mkdir(exist_ok=True)
    start = 'shift 2; exec "$PYTHON" -c "from lovspor.cli import app; app()" "$@"'
    _tool(tools / "uv", start)
    env = {k: v for k, v in os.environ.items() if k != ENV_CORPUS_ROOT}
    env |= {"PATH": f"{tools}:{env['PATH']}", "PYTHON": sys.executable}
    return subprocess.run(
        ["bash", "-c", script], check=False, capture_output=True, text=True, env=env, cwd=tmp_path
    )


def _tool(path: Path, command: str) -> None:
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"#!/bin/sh\n{command}\n", encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    """Two pages, in a folder with a blank in its name."""
    root = tmp_path / "the archive"
    root.mkdir()
    log = make_log(root)
    for page in (b"a", b"b"):
        log.append_artifact(observation(page), page)
    (root / "sources.json").write_text("{}\n", encoding="utf-8")
    return root


def _files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


# --- the copy ---


def test_the_copy_holds_every_file_and_is_checked(tmp_path: Path, archive: Path) -> None:
    copy = tmp_path / "another disk copy 1"

    done = _run(tmp_path, _MAKE, ORIGINAL=archive, COPY=copy)

    assert done.returncode == 0, done.stderr
    assert done.stdout.endswith(_CHECKED.format(2))
    assert _files(copy) == _files(archive)


def test_the_disks_of_the_archive_and_the_copy_are_named(tmp_path: Path, archive: Path) -> None:
    copy = tmp_path / "copy"
    _tool(tmp_path / "bin" / "df", 'printf "disk of %s\\n" "$@"')

    done = _run(tmp_path, _MAKE, ORIGINAL=archive, COPY=copy)

    assert done.stdout.startswith(f"disk of {archive}\ndisk of {copy}\n")


def test_pages_kept_in_another_place_are_copied_and_not_their_link(
    tmp_path: Path, archive: Path
) -> None:
    pages = tmp_path / "pages"
    (archive / "blobs").rename(pages)
    (archive / "blobs").symlink_to(pages)
    copy = tmp_path / "copy"

    done = _run(tmp_path, _MAKE, ORIGINAL=archive, COPY=copy)

    assert done.returncode == 0, done.stderr
    assert not (copy / "blobs").is_symlink()
    assert len(_files(copy / "blobs")) == 2


def test_a_page_the_original_has_lost_is_found_in_the_copy(tmp_path: Path, archive: Path) -> None:
    log = make_log(archive)
    log.blob_path(observation(b"b").sha256).unlink()

    done = _run(tmp_path, _MAKE, ORIGINAL=archive, COPY=tmp_path / "copy")

    assert done.returncode == 1
    assert "1 blobs gone with no tombstone" in done.stdout


def test_a_copy_that_is_not_equal_is_not_called_good(tmp_path: Path, archive: Path) -> None:
    """As when ``cp`` could not read a file, or a sweep wrote on while it ran."""
    copy = tmp_path / "copy"
    _tool(tmp_path / "bin" / "cp", f'/bin/cp "$@"; : > "{copy}/sources.json"')

    done = _run(tmp_path, _MAKE, ORIGINAL=archive, COPY=copy)

    assert done.returncode != 0
    assert "sources.json" in done.stdout
    assert "snapshot ok" not in done.stdout


def test_a_copy_that_failed_is_not_called_good(tmp_path: Path, archive: Path) -> None:
    _tool(tmp_path / "bin" / "cp", '/bin/cp "$@"; exit 1')

    done = _run(tmp_path, _MAKE, ORIGINAL=archive, COPY=tmp_path / "copy")

    assert done.returncode != 0
    assert "snapshot ok" not in done.stdout


def test_an_older_copy_is_never_written_over(tmp_path: Path, archive: Path) -> None:
    """The original may be the damaged one."""
    copy = tmp_path / "copy"
    assert _run(tmp_path, _MAKE, ORIGINAL=archive, COPY=copy).returncode == 0
    before = _files(copy)
    make_log(archive).log_path.write_bytes(b"")

    again = _run(tmp_path, _MAKE, ORIGINAL=archive, COPY=copy)

    assert "File exists" in again.stderr
    assert "snapshot ok" not in again.stdout
    assert _files(copy) == before


@pytest.mark.parametrize("missing", ["ORIGINAL", "COPY"])
def test_an_empty_path_copies_nothing(tmp_path: Path, archive: Path, missing: str) -> None:
    """``cp`` from an empty path would read the whole disk, so it is not the real one here."""
    called = tmp_path / "called"
    _tool(tmp_path / "bin" / "cp", f'touch "{called}"')
    paths = {"ORIGINAL": str(archive), "COPY": str(tmp_path / "copy")} | {missing: ""}

    done = _run(tmp_path, _MAKE, **paths)

    assert done.returncode != 0
    assert "snapshot ok" not in done.stdout
    assert not called.exists()


def test_a_disk_that_is_not_there_gets_no_copy(tmp_path: Path, archive: Path) -> None:
    copy = tmp_path / "unmounted" / "copy"

    done = _run(tmp_path, _MAKE, ORIGINAL=archive, COPY=copy)

    assert done.returncode != 0
    assert "snapshot ok" not in done.stdout
    assert not copy.parent.exists()


# --- before an older copy is deleted ---


@pytest.fixture
def older(tmp_path: Path, archive: Path) -> Path:
    """A copy with two records; the archive has a third since then."""
    copy = tmp_path / "older copy"
    assert _run(tmp_path, _MAKE, ORIGINAL=archive, COPY=copy).returncode == 0
    make_log(archive).append_artifact(observation(b"c"), b"c")
    return copy


def test_a_log_that_has_only_grown_says_nothing(tmp_path: Path, archive: Path, older: Path) -> None:
    done = _run(tmp_path, _COMPARE, OLDER=older, COPY=archive)

    assert (done.stdout, done.stderr) == ("", "")


def test_a_log_that_lost_records_is_named(tmp_path: Path, archive: Path, older: Path) -> None:
    log = make_log(archive).log_path
    first, _second, third = log.read_bytes().splitlines(keepends=True)
    log.write_bytes(first)

    shorter = _run(tmp_path, _COMPARE, OLDER=older, COPY=archive)
    log.write_bytes(first + third)
    without_one = _run(tmp_path, _COMPARE, OLDER=older, COPY=archive)

    assert shorter.stdout == without_one.stdout == _MISSING.format("observations.jsonl")


def test_an_archive_that_lost_its_newest_page_and_record_is_only_found_out_here(
    tmp_path: Path, archive: Path, older: Path
) -> None:
    """It holds together by itself, so ``verify`` calls it sound."""
    lost = make_log(archive).blob_path(observation(b"b").sha256)
    log = make_log(archive).log_path
    log.write_bytes(b"".join(log.read_bytes().splitlines(keepends=True)[::2]))
    lost.unlink()
    lost.parent.rmdir()
    assert verify_snapshot(make_log(archive)).ok

    done = _run(tmp_path, _COMPARE, OLDER=older, COPY=archive)

    named = _MISSING.format("observations.jsonl") + _GONE.format(lost.relative_to(archive))
    assert (done.stdout, done.stderr) == (named, "")


def test_a_log_that_is_gone_is_named(tmp_path: Path, archive: Path, older: Path) -> None:
    (older / "source-events.jsonl").write_text("{}\n", encoding="utf-8")

    done = _run(tmp_path, _COMPARE, OLDER=older, COPY=archive)

    log = "source-events.jsonl"
    assert done.stdout == _MISSING.format(log) + _GONE.format(log)


@pytest.mark.parametrize("slash", ["", "/"])
def test_a_folder_that_is_gone_is_named(
    tmp_path: Path, archive: Path, older: Path, slash: str
) -> None:
    """``verify`` reads the pages and their log, not the surveys beside them."""
    survey = Path("survey") / "2026-09-19.jsonl"
    (older / survey).parent.mkdir()
    (older / survey).write_text("{}\n", encoding="utf-8")

    done = _run(tmp_path, _COMPARE, OLDER=f"{older}{slash}", COPY=archive)

    assert done.stdout == _MISSING.format(survey) + _GONE.format(survey)


def test_an_emptied_log_in_a_folder_is_named(tmp_path: Path, archive: Path, older: Path) -> None:
    survey = Path("survey") / "2026-09-19.jsonl"
    for root, text in ((older, "{}\n"), (archive, "")):
        (root / survey).parent.mkdir()
        (root / survey).write_text(text, encoding="utf-8")

    done = _run(tmp_path, _COMPARE, OLDER=older, COPY=archive)

    assert done.stdout == _MISSING.format(survey)


def test_an_emptied_log_behind_a_link_is_named(tmp_path: Path, archive: Path, older: Path) -> None:
    """An older copy that was made in another way can hold a folder as a link."""
    survey = Path("survey") / "2026-09-19.jsonl"
    elsewhere = tmp_path / "elsewhere"
    for folder, text in ((elsewhere, "{}\n"), (archive / "survey", "")):
        folder.mkdir()
        (folder / survey.name).write_text(text, encoding="utf-8")
    (older / "survey").symlink_to(elsewhere)

    done = _run(tmp_path, _COMPARE, OLDER=older, COPY=archive)

    assert done.stdout == _MISSING.format(survey)


def test_a_folder_in_the_place_of_a_file_is_named(
    tmp_path: Path, archive: Path, older: Path
) -> None:
    (older / "index.json").write_text("{}\n", encoding="utf-8")
    (archive / "index.json").mkdir()

    done = _run(tmp_path, _COMPARE, OLDER=older, COPY=archive)

    assert done.stdout == _GONE.format("index.json")


def test_an_emptied_registry_is_shown(tmp_path: Path, archive: Path, older: Path) -> None:
    (archive / "sources.json").write_bytes(b"")

    assert "< {}" in _run(tmp_path, _COMPARE, OLDER=older, COPY=archive).stdout


# --- the restored archive ---


def _remove(archive: Path, page: bytes) -> str:
    """The page goes and a tombstone stays, as the takedown of ADR-0010 wants it."""
    log, removed = make_log(archive), observation(page).sha256
    log.append(
        Tombstone(
            sha256=removed,
            removed_at=datetime(2026, 12, 1, tzinfo=UTC),
            basis="personal data",
            authorised_by="owner",
        )
    )
    log.blob_path(removed).unlink()
    return removed


def _hashes(archive: Path) -> list[str | None]:
    return [getattr(record, "sha256", None) for record in make_log(archive).records()]


def test_a_page_removed_since_the_copy_stays_removed(
    tmp_path: Path, archive: Path, older: Path
) -> None:
    """The damaged archive alone knows of the removal, and of a page that came later."""
    before, removed = _hashes(older), _remove(archive, b"a")

    done = _run(tmp_path, _REMOVALS, DAMAGED=archive, COPY=older)

    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert _hashes(older) == [*before, removed]
    assert verify_snapshot(make_log(older)).unremoved_tombstones == (removed,)
    make_log(older).blob_path(removed).unlink()
    assert verify_snapshot(make_log(older)).ok


def test_a_page_that_came_and_went_since_the_copy_is_brought_over_whole(
    tmp_path: Path, archive: Path, older: Path
) -> None:
    """A tombstone alone would name a page that was never observed, for good."""
    before, removed = _hashes(older), _remove(archive, b"c")

    done = _run(tmp_path, _REMOVALS, DAMAGED=archive, COPY=older)

    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert _hashes(older) == [*before, removed, removed]
    assert verify_snapshot(make_log(older)).ok


def test_a_removal_is_found_behind_a_damaged_line(
    tmp_path: Path, archive: Path, older: Path
) -> None:
    """``grep`` takes a file with a zero byte for a binary one and prints a sentence instead."""
    with make_log(archive).log_path.open("ab") as log:
        log.write(bytes(64) + b"\n")
    before, removed = _hashes(older), _remove(archive, b"a")

    _run(tmp_path, _REMOVALS, DAMAGED=archive, COPY=older)

    assert _hashes(older) == [*before, removed]


def test_without_a_removal_the_log_stays_as_it_was_copied(
    tmp_path: Path, archive: Path, older: Path
) -> None:
    before = _files(older)

    done = _run(tmp_path, _REMOVALS, DAMAGED=archive, COPY=older)

    assert "the damaged log names no removal" in done.stderr
    assert _files(older) == before


def test_a_registry_that_has_changed_since_the_copy_is_shown(
    tmp_path: Path, archive: Path, older: Path
) -> None:
    """Without this the restored archive takes up a source whose clearance was withdrawn."""
    (archive / "sources.json").write_text('{"withdrawn": true}\n', encoding="utf-8")

    done = _run(tmp_path, _REGISTRY, DAMAGED=archive, COPY=older)

    assert '> {"withdrawn": true}' in done.stdout


def test_the_decisions_taken_since_the_copy_are_brought_over(
    tmp_path: Path, archive: Path, older: Path
) -> None:
    """Else an approval counts again that was taken back."""
    (older / "promotions.jsonl").write_text("approve\n", encoding="utf-8")
    (archive / "promotions.jsonl").write_text("approve\nreject\n", encoding="utf-8")

    done = _run(tmp_path, _DECISIONS, DAMAGED=archive, COPY=older)

    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert _files(older)["promotions.jsonl"] == b"approve\nreject\n"
