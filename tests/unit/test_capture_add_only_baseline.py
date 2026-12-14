"""The PR's read-only baseline capture must reproduce a pinned snapshot."""

import hashlib
import importlib.util
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from lovspor.publish.redirects import RedirectMap, caddy_snippet, redirect_map_json
from tests.unit.test_publish_redirects import _doc, _git, _head, _record, _repo, _write_manifest


def _git_output(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout


def _corpus_state(repo: Path) -> tuple[dict[Path, bytes], str, str, str]:
    """Working tree bytes, HEAD, refs and status; git's own files under .git are not compared.

    Detached auto-maintenance creates and removes .git/objects/maintenance.lock at any
    time (#1053), so a byte snapshot of .git races it. What the capture must not move
    is the corpus: its files, its HEAD and refs, and its index and dirty worktree.
    """
    files = {
        path.relative_to(repo): path.read_bytes()
        for path in repo.rglob("*")
        if path.relative_to(repo).parts[0] != ".git" and path.is_file()
    }
    refs = _git_output(repo, "for-each-ref", "--format=%(refname) %(objectname)")
    status = _git_output(repo, "status", "--porcelain=v1", "--untracked-files=all")
    return files, _head(repo), refs, status


@pytest.fixture
def script() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "scripts/quality/capture_add_only_baseline.py"
    spec = importlib.util.spec_from_file_location("capture_add_only_baseline", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def corpus(tmp_path: Path) -> tuple[Path, str]:
    repo = _repo(tmp_path)
    (repo / "lover/prøveloven.md").write_text(
        _doc("Prøveloven", "lov/2020-01-01-1", ("1",)), encoding="utf-8"
    )
    _write_manifest(
        repo,
        {
            "live": _record("lov", "lover/prøveloven.md", "prøveloven"),
            "retired": _record("forskrift", "forskrifter/utgått.md", "utgått", "removed"),
        },
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "pinned")
    sha = _head(repo)
    # A later commit and dirty worktree must not leak into the pinned capture.
    _write_manifest(repo, {})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "later", day=2)
    (repo / "manifest.json").write_text("dirty worktree", encoding="utf-8")
    return repo, sha


def test_capture_uses_pinned_commit_and_leaves_corpus_untouched(
    script: ModuleType, corpus: tuple[Path, str]
) -> None:
    repo, sha = corpus
    before = _corpus_state(repo)
    first = script.capture(repo, sha)
    second = script.capture(repo, sha)
    assert first == second
    assert first["lovverk_commit"] == sha
    assert first["current"] == {
        "live": {"doc_type": "lov", "slug": "prøveloven", "url": "/lov/prøveloven/"}
    }
    assert first["removed"] == {"retired": {"doc_type": "forskrift", "slug": "utgått"}}
    expected = RedirectMap(redirects=(), gone=("/forskrift/utgått/",))
    assert first["redirects"] == {
        "count_301": 0,
        "count_410": 1,
        "redirect_map_json_sha256": hashlib.sha256(redirect_map_json(expected)).hexdigest(),
        "caddy_snippet_sha256": hashlib.sha256(caddy_snippet(expected)).hexdigest(),
    }
    assert _corpus_state(repo) == before


def test_render_is_sorted_utf8_json_with_one_final_newline(script: ModuleType) -> None:
    assert script.render({"z": "æøå", "a": {"b": 1}}) == (
        '{\n "a": {\n  "b": 1\n },\n "z": "æøå"\n}\n'
    )


@pytest.mark.parametrize("mode", ["stdout", "match", "different"])
def test_main_emits_or_checks_exact_baseline_without_overwriting(
    script: ModuleType,
    corpus: tuple[Path, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mode: str,
) -> None:
    repo, sha = corpus
    expected = script.render(script.capture(repo, sha))
    args = ["capture", "--corpus", str(repo), "--sha", sha]
    baseline = tmp_path / "baseline.json"
    # Semantically identical JSON still differs byte for byte.
    original = expected if mode == "match" else json.dumps(json.loads(expected))
    if mode != "stdout":
        baseline.write_text(original, encoding="utf-8")
        args += ["--check", str(baseline)]
    monkeypatch.setattr(sys, "argv", args)
    assert script.main() == (1 if mode == "different" else 0)
    output = capsys.readouterr()
    assert output.err == ""
    assert (
        output.out
        == {
            "stdout": expected,
            "match": "baseline reproduced\n",
            "different": "baseline DIFFERS from the engine's output\n",
        }[mode]
    )
    if mode != "stdout":
        assert baseline.read_text(encoding="utf-8") == original


def test_capture_counts_and_hashes_rename_redirects(script: ModuleType, tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "lover/old.md").write_text(_doc("Test", "lov/2020-01-01-1", ("1",)), encoding="utf-8")
    _write_manifest(repo, {"live": _record("lov", "lover/old.md", "old")})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "old")
    _git(repo, "mv", "lover/old.md", "lover/new.md")
    _write_manifest(repo, {"live": _record("lov", "lover/new.md", "new")})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "rename", day=2)
    expected = RedirectMap(
        redirects=(
            ("/lov/old/", "/lov/new/"),
            ("/lov/old/index.json", "/lov/new/index.json"),
            ("/lov/old/paragraf/1/", "/lov/new/paragraf/1/"),
            ("/lov/old/paragraf/1/index.json", "/lov/new/paragraf/1/index.json"),
        ),
        gone=("/lov/old/",),
    )
    captured = script.capture(repo, _head(repo))
    assert captured["redirects"] == {
        "count_301": 4,
        "count_410": 1,
        "redirect_map_json_sha256": hashlib.sha256(redirect_map_json(expected)).hexdigest(),
        "caddy_snippet_sha256": hashlib.sha256(caddy_snippet(expected)).hexdigest(),
    }


# --- #1053: the corpus state, not git's administrative files --------------------------


def test_a_git_maintenance_lock_does_not_change_the_corpus_state(
    corpus: tuple[Path, str],
) -> None:
    """Detached auto-maintenance creates and removes this lock at any time."""
    repo, _ = corpus
    before = _corpus_state(repo)
    lock = repo / ".git/objects/maintenance.lock"
    lock.write_bytes(b"")
    assert _corpus_state(repo) == before
    lock.unlink()
    assert _corpus_state(repo) == before


def _change_a_file(repo: Path) -> None:
    (repo / "lover/prøveloven.md").write_text("changed", encoding="utf-8")


def _add_a_file(repo: Path) -> None:
    (repo / "lover/ny.md").write_text("new", encoding="utf-8")


def _remove_a_file(repo: Path) -> None:
    (repo / "lover/prøveloven.md").unlink()


def _change_the_dirty_worktree(repo: Path) -> None:
    (repo / "manifest.json").write_text("dirtier worktree", encoding="utf-8")


def _move_head(repo: Path) -> None:
    _git(repo, "commit", "-q", "--allow-empty", "-m", "moved", day=3)


def _stage_a_change(repo: Path) -> None:
    _git(repo, "add", "manifest.json")


@pytest.mark.parametrize(
    "change",
    [
        _change_a_file,
        _add_a_file,
        _remove_a_file,
        _change_the_dirty_worktree,
        _move_head,
        _stage_a_change,
    ],
)
def test_the_corpus_state_sees_every_real_change(
    corpus: tuple[Path, str], change: Callable[[Path], None]
) -> None:
    repo, _ = corpus
    before = _corpus_state(repo)
    (repo / ".git/objects/maintenance.lock").write_bytes(b"")
    change(repo)
    assert _corpus_state(repo) != before
