"""Many files of one snapshot through one git process (``CorpusSnapshot.batch``, #1261)."""

import subprocess
from pathlib import Path

import pytest

from lovspor.snapshot import CorpusSnapshot, StateIntegrityError

FILES = {
    "lover/vanlig.md": b"# Lov\n\n### \xc2\xa7 1. En\n",
    "lover/tom.md": b"",
    "lover/uten-linjeslutt.md": b"slutt",
    "lover/crlf.md": b"en\r\nto\rtre\n",
    "lover/blåbær og møre.md": "Blåbær\u2028 og \U0001d11e\n".encode(),
    "lover/som-et-svar.md": b"0123456789 blob 5\nabcde\n missing\n",
    "lover/bare-linjer.md": b"\n\n\n",
}


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return done.stdout.strip()


@pytest.fixture
def snapshot(tmp_path: Path) -> CorpusSnapshot:
    _git(tmp_path, "init", "-q")
    for name, data in FILES.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    _git(tmp_path, "add", "-A")
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    _git(tmp_path, *identity, "commit", "-qm", "state")
    return CorpusSnapshot(tmp_path, _git(tmp_path, "rev-parse", "HEAD"))


def test_every_file_reads_as_it_does_alone(snapshot: CorpusSnapshot) -> None:
    with snapshot.batch() as files:
        read = {name: files.read_text(name) for name in FILES}

    assert read == {name: snapshot.read_text(name) for name in FILES}
    assert read["lover/crlf.md"] == "en\nto\ntre\n"


def test_answers_follow_the_question_in_any_order_and_again(snapshot: CorpusSnapshot) -> None:
    asked = [*sorted(FILES), "lover/borte.md", *sorted(FILES, reverse=True)]
    with snapshot.batch() as files:
        read = [files.read_text(name) for name in asked]

    assert read == [snapshot.read_text(name) for name in asked]


def test_a_file_changed_after_the_commit_is_read_as_committed(snapshot: CorpusSnapshot) -> None:
    (snapshot.repo_path / "lover/vanlig.md").write_text("endret", encoding="utf-8")
    with snapshot.batch() as files:
        assert files.read_text("lover/vanlig.md") == FILES["lover/vanlig.md"].decode()


def test_a_missing_file_is_none_only_in_a_commit_git_has(snapshot: CorpusSnapshot) -> None:
    with snapshot.batch() as files:
        assert files.read_text("lover/borte.md") is None
    with (
        CorpusSnapshot(snapshot.repo_path, "f" * 40).batch() as files,
        pytest.raises(subprocess.CalledProcessError),
    ):
        files.read_text("lover/vanlig.md")


def test_a_folder_is_not_a_file(snapshot: CorpusSnapshot) -> None:
    with snapshot.batch() as files, pytest.raises(StateIntegrityError, match="tree"):
        files.read_text("lover")


def test_a_name_of_two_lines_is_refused_before_git_is_asked(snapshot: CorpusSnapshot) -> None:
    with snapshot.batch() as files:
        with pytest.raises(StateIntegrityError, match="cannot ask"):
            files.read_text("lover/tom.md\nlover/vanlig.md")
        assert files.read_text("lover/tom.md") == ""


def test_a_name_with_a_carriage_return_is_refused(snapshot: CorpusSnapshot) -> None:
    """Git drops it from the end of the question and would answer for another file."""
    with snapshot.batch() as files, pytest.raises(StateIntegrityError, match="cannot ask"):
        files.read_text("lover/tom.md\r")


@pytest.mark.parametrize("damage", ["junk", "gone"])
def test_a_file_git_lost_is_an_error_and_never_an_absent_file(
    snapshot: CorpusSnapshot, damage: str
) -> None:
    """``cat-file --batch`` answers "missing" for a damaged object as for no file at all."""
    oid = _git(snapshot.repo_path, "rev-parse", "HEAD:lover/vanlig.md")
    stored = snapshot.repo_path / ".git" / "objects" / oid[:2] / oid[2:]
    stored.unlink()
    if damage == "junk":
        stored.write_bytes(b"junk")
    with snapshot.batch() as files, pytest.raises(StateIntegrityError, match="cannot read it"):
        files.read_text("lover/vanlig.md")


def test_a_name_is_looked_up_as_it_is_written(snapshot: CorpusSnapshot) -> None:
    """``lover/*.md`` names no file here, and is not a pattern that finds others."""
    with snapshot.batch() as files:
        assert files.read_text("lover/*.md") is None


def test_after_an_answer_that_is_no_file_nothing_more_is_read(snapshot: CorpusSnapshot) -> None:
    with snapshot.batch() as files:
        with pytest.raises(StateIntegrityError, match="tree"):
            files.read_text("lover")
        with pytest.raises(StateIntegrityError, match="git"):
            files.read_text("lover/vanlig.md")


def test_text_that_is_not_utf8_is_an_error(snapshot: CorpusSnapshot) -> None:
    repo = snapshot.repo_path
    (repo / "lover/tom.md").write_bytes(b"\xff\xfe")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qam", "bad")
    with (
        CorpusSnapshot(repo, _git(repo, "rev-parse", "HEAD")).batch() as files,
        pytest.raises(UnicodeDecodeError),
    ):
        files.read_text("lover/tom.md")


def test_a_git_that_stopped_is_an_error_and_never_an_absent_file(snapshot: CorpusSnapshot) -> None:
    with snapshot.batch() as files:
        files._proc.kill()
        files._proc.wait()
        with pytest.raises(StateIntegrityError, match="git"):
            files.read_text("lover/vanlig.md")


def test_an_answer_cut_short_is_an_error(
    snapshot: CorpusSnapshot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stub = tmp_path / "bin" / "git"
    stub.parent.mkdir()
    stub.write_text("#!/bin/sh\nread q\nprintf 'abc blob 9\\nhalf'\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub.parent}:/usr/bin:/bin")
    with snapshot.batch() as files, pytest.raises(StateIntegrityError, match="stopped inside"):
        files.read_text("lover/vanlig.md")


def test_the_process_is_gone_after_the_block_also_when_it_fails(snapshot: CorpusSnapshot) -> None:
    with pytest.raises(RuntimeError), snapshot.batch() as files:
        raise RuntimeError
    assert files._proc.poll() is not None
