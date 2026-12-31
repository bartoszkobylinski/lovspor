"""Observable continuity and history contracts for the reported mutation surface."""

import json
import subprocess
from pathlib import Path

import pytest

from lovspor.publish.check import check_continuity
from lovspor.publish.inventory import PublishError, body_lines
from lovspor.publish.provision_history import (
    _git_lines,
    once_publishable_pids,
    parse_removed_pids,
    servable_pids_by_path,
)
from lovspor.snapshot import CorpusSnapshot, StateIntegrityError
from tests.unit.test_publish_redirects import _doc, _git, _head, _repo


def _git_text(repo: Path, args: list[str]) -> str:
    return "".join(f"{line}\n" for line in _git_lines(repo, args))


def _blob(repo: Path, spec: str) -> list[str]:
    with CorpusSnapshot(repo, "HEAD").batch() as files:
        text = files.read_at(*spec.split(":", 1))
    return [] if text is None else body_lines(text)


def _tree(root: Path, redirects: dict[str, str], gone: list[str]) -> Path:
    root.mkdir()
    (root / "lov/base").mkdir(parents=True)
    (root / "lov/base/index.html").write_text("base")
    (root / "lov/base/index.json").write_text("{}")
    (root / "redirect-map.json").write_text(
        json.dumps(
            {"redirects": [{"from": k, "to": v} for k, v in redirects.items()], "gone": gone}
        ),
        encoding="utf-8",
    )
    return root


def test_previous_redirects_are_counted_individually(tmp_path: Path) -> None:
    # Each page redirect travels with its twin's redirect, as the generator
    # emits them: URL contract §3 refuses a 301 page whose twin answers 404.
    redirects = {
        "/old-a/": "/new/",
        "/old-a/index.json": "/new/index.json",
        "/old-b/": "/new/",
        "/old-b/index.json": "/new/index.json",
    }
    previous = _tree(tmp_path / "previous", redirects, [])
    current = _tree(tmp_path / "current", redirects, [])
    (current / "new").mkdir()
    (current / "new/index.html").write_text("live")
    (current / "new/index.json").write_text("{}")
    report = check_continuity(previous, current)
    assert (report.live, report.moved, report.gone) == (2, 4, 0)


def test_twin_mismatch_names_both_actual_fates(tmp_path: Path) -> None:
    previous = _tree(tmp_path / "previous", {}, [])
    (previous / "lov/a").mkdir(parents=True)
    (previous / "lov/a/index.html").write_text("old")
    current = _tree(tmp_path / "current", {"/lov/a/index.json": "/lov/base/index.json"}, [])
    (current / "lov/a").mkdir(parents=True)
    (current / "lov/a/index.html").write_text("live")
    with pytest.raises(PublishError) as error:
        check_continuity(previous, current)
    assert str(error.value) == (
        "/lov/a/ answers live but its JSON twin answers moved: "
        "HTML and JSON name one entity and must share one fate"
    )


@pytest.mark.parametrize("fate", ["live", "moved", "gone"])
def test_previous_unpaired_redirect_counts_its_current_fate(tmp_path: Path, fate: str) -> None:
    # A standalone JSON source has no page source to account for it as a pair.
    source = "/old/index.json"
    previous = _tree(tmp_path / "previous", {source: "/lov/base/index.json"}, [])
    current = _tree(
        tmp_path / "current",
        {source: "/lov/base/index.json"} if fate == "moved" else {},
        ["/old/"] if fate == "gone" else [],
    )
    if fate == "live":
        (current / "old").mkdir()
        (current / "old/index.json").write_text("{}", encoding="utf-8")

    report = check_continuity(previous, current)

    assert (report.live, report.moved, report.gone) == {
        "live": (3, 0, 0),
        "moved": (2, 1, 0),
        "gone": (2, 0, 1),
    }[fate]


@pytest.mark.parametrize("path", ["lover/a.md ", "lover/aX"])
def test_removed_heading_preserves_path_characters(path: str) -> None:
    assert parse_removed_pids(f"--- a/{path}\t\n@@ -1 +0,0 @@\n-### § 3. T\n") == {
        path: frozenset({"3"})
    }


def test_hunk_without_old_path_is_not_evidence() -> None:
    assert parse_removed_pids("@@ -1 +0,0 @@\n-### § 3. T\n") == {}


def test_initial_header_and_heading_levels() -> None:
    assert parse_removed_pids("--- a/lover/a.md\n@@ -1 +0,0 @@\n-## § 3. T\n") == {
        "lover/a.md": frozenset({"3"})
    }


def test_git_errors_are_not_empty_history(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    with pytest.raises(subprocess.CalledProcessError):
        once_publishable_pids(repo, "missing-revision", "lover/a.md")


def test_git_paths_and_blob_text_are_unicode(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    path = "lover/blå.md"
    (repo / path).write_text(_doc("Blå", "lov/2020-01-01-1", ("3",)), encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "document", day=1)
    sha = _head(repo)
    assert _git_text(repo, ["ls-tree", "--name-only", "-r", sha]) == path + "\n"
    assert any("Blå" in line for line in _blob(repo, f"{sha}:{path}"))
    assert once_publishable_pids(repo, sha, path) == frozenset({"3"})
    assert _blob(repo, f"{sha}:lover/absent.md") == []


def test_history_commit_ids_cannot_be_shadowed_by_short_named_refs(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    path = "lover/a.md"
    document = repo / path
    document.write_text(_doc("A", "lov/2020-01-01-1", ("1",)), encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "first", day=1)
    first = _head(repo)
    document.write_text(_doc("A", "lov/2020-01-01-1", ("2",)), encoding="utf-8")
    _git(repo, "commit", "-qam", "second", day=2)
    sha = _head(repo)
    short = _git_text(repo, ["rev-parse", "--short", sha]).strip()
    _git(repo, "tag", short, first)
    assert once_publishable_pids(repo, sha, path) == frozenset({"1", "2"})


def test_empty_redirect_target_does_not_resolve_to_an_unrelated_file(tmp_path: Path) -> None:
    previous = _tree(tmp_path / "previous", {"/old/": "/lov/base/"}, [])
    current = _tree(tmp_path / "current", {"/old/": ""}, [])
    (current / "XXXX").write_text("unrelated")
    with pytest.raises(PublishError, match="which is not a live page"):
        check_continuity(previous, current)


def _commit_versions(repo: Path, path: str, versions: tuple[str, ...]) -> str:
    for day, pid in enumerate(versions, start=1):
        (repo / path).parent.mkdir(exist_ok=True)
        (repo / path).write_text(_doc("A", "lov/2020-01-01-1", (pid,)), encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", pid, day=day)
    return _head(repo)


@pytest.mark.parametrize("path", ['lover/q"q.md', "lover/t\tt.md", "lover/b\\s.md", "lover/ø *.md"])
def test_versions_are_found_under_names_git_would_quote(tmp_path: Path, path: str) -> None:
    repo = _repo(tmp_path)
    sha = _commit_versions(repo, path, ("1", "2"))
    assert once_publishable_pids(repo, sha, path) == frozenset({"1", "2"})


@pytest.mark.parametrize(
    ("setting", "value"),
    [("log.showRoot", "false"), ("log.follow", "true"), ("diff.orderFile", "/no/such/file")],
)
def test_the_settings_of_the_machine_change_no_version(
    tmp_path: Path, setting: str, value: str
) -> None:
    repo = tmp_path / "rooted"
    (repo / "lover").mkdir(parents=True)
    _git(repo, "init", "-q")
    _commit_versions(repo, "lover/a.md", ("1",))
    _git(repo, "mv", "lover/a.md", "lover/b.md")
    sha = _commit_versions(repo, "lover/b.md", ("2",))
    _git(repo, "config", setting, value)
    assert servable_pids_by_path(repo, sha, ["lover/a.md"]) == {"lover/a.md": frozenset({"1"})}
    assert servable_pids_by_path(repo, sha, ["lover/b.md"]) == {"lover/b.md": frozenset({"2"})}


def test_a_path_that_was_deleted_and_came_back_keeps_both_lives(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    path = "lover/a.md"
    _commit_versions(repo, path, ("1",))
    _git(repo, "rm", "-q", path)
    _git(repo, "commit", "-qm", "gone", day=2)
    sha = _commit_versions(repo, path, ("2",))
    assert once_publishable_pids(repo, sha, path) == frozenset({"1", "2"})


def test_a_version_git_lost_is_an_error(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    path = "lover/a.md"
    sha = _commit_versions(repo, path, ("1", "2"))
    oid = _git_text(repo, ["rev-parse", f"{sha}^:{path}"]).strip()
    (repo / ".git" / "objects" / oid[:2] / oid[2:]).unlink()
    with pytest.raises(StateIntegrityError, match="cannot read it"):
        once_publishable_pids(repo, sha, path)


def test_shared_history_walk_keeps_each_paths_servable_versions_separate(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    a, b = repo / "lover/a.md", repo / "lover/b.md"
    a.write_text(_doc("A", "lov/2020-01-01-1", ("1",)), encoding="utf-8")
    b.write_text(_doc("B", "lov/2020-01-01-2", ("2",)), encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "first", day=1)
    a.write_text(_doc("A", "lov/2020-01-01-1", ("3", "3")), encoding="utf-8")
    b.write_text(_doc("B", "lov/2020-01-01-2", ("4",)), encoding="utf-8")
    _git(repo, "commit", "-qam", "second", day=2)

    assert servable_pids_by_path(
        repo, _head(repo), ["lover/a.md", "lover/b.md", "lover/missing.md"]
    ) == {
        "lover/a.md": frozenset({"1"}),
        "lover/b.md": frozenset({"2", "4"}),
        "lover/missing.md": frozenset(),
    }
