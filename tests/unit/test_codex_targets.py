"""scripts/ci/codex_targets.sh: the Codex lane's unit scope (E8).

Run under bash in a real Git repository. Only `uv` (which runs the selector) and
unit_targets.py (the selector, tested on its own in test_unit_targets.py) are
stand-ins: the stand-in selector reports the refs it was given, so these tests
check what the script hands it and what it makes of the answer.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ci" / "codex_targets.sh"
FULL = ["tests/unit/"]


def _git(cwd: Path, *argv: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
        cwd=cwd, capture_output=True, text=True, check=True,
    )  # fmt: skip
    return done.stdout.strip()


class Repo:
    def __init__(self, tmp_path: Path) -> None:
        self.work = tmp_path / "work"
        self.bin = tmp_path / "bin"
        self.out = tmp_path / "targets.txt"
        self.seen = tmp_path / "seen.txt"
        (self.work / "scripts" / "ci").mkdir(parents=True)
        self.bin.mkdir()
        shutil.copy2(SCRIPT, self.work / "scripts" / "ci")
        uv = self.bin / "uv"
        uv.write_text(f'#!/bin/sh\nshift; shift\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
        uv.chmod(0o755)
        self.answer("tests/unit/test_a.py")
        (self.work / "src.py").write_text("x = 1\n")
        _git(self.work, "init", "-q")
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-qm", "base")
        self.base = _git(self.work, "rev-parse", "HEAD")

    def answer(self, *lines: str, status: int = 0) -> None:
        """The stand-in selector: records its refs and the diff, prints ``lines``."""
        body = "\n".join(lines)
        selector = self.work / "scripts" / "ci" / "unit_targets.py"
        selector.write_text(
            "import os, subprocess, sys\n"
            "f, t = os.environ['PRE_COMMIT_FROM_REF'], os.environ['PRE_COMMIT_TO_REF']\n"
            "names = subprocess.run(['git', 'diff', '--name-only', f, t],"
            " capture_output=True, text=True, check=True).stdout.split()\n"
            f"open({str(self.seen)!r}, 'w').write(f + ' ' + t + ' ' + ','.join(names))\n"
            f"print({body!r})\n"
            f"sys.exit({status})\n",
            encoding="utf-8",
        )

    def run(self, base: str | None = None) -> subprocess.CompletedProcess[str]:
        env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.work.parent)}
        return subprocess.run(
            ["bash", str(self.work / "scripts" / "ci" / "codex_targets.sh"),
             self.base if base is None else base, str(self.out)],
            cwd=self.work, env=env, capture_output=True, text=True, check=False,
        )  # fmt: skip

    def targets(self) -> list[str]:
        return self.out.read_text(encoding="utf-8").split()


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


class TestScope:
    def test_the_selectors_answer_is_the_scope(self, repo: Repo) -> None:
        repo.answer("tests/unit/test_a.py", "tests/unit/test_b.py")

        done = repo.run()

        assert done.returncode == 0, done.stderr
        assert repo.targets() == ["tests/unit/test_a.py", "tests/unit/test_b.py"]

    def test_the_diff_holds_the_agents_staged_and_untracked_tests(self, repo: Repo) -> None:
        (repo.work / "staged.py").write_text("y = 2\n")
        _git(repo.work, "add", "staged.py")
        (repo.work / "untracked.py").write_text("z = 3\n")

        repo.run()

        base, _, names = repo.seen.read_text(encoding="utf-8").split(" ")
        assert base == repo.base
        assert set(names.split(",")) >= {"staged.py", "untracked.py"}

    def test_scope_uses_unstaged_content_without_changing_the_staged_version(
        self, repo: Repo
    ) -> None:
        source = repo.work / "src.py"
        source.write_text("x = 2\n", encoding="utf-8")
        _git(repo.work, "add", "src.py")
        source.write_text("x = 3\n", encoding="utf-8")

        done = repo.run()

        assert done.returncode == 0, done.stderr
        _, selected_tree, _ = repo.seen.read_text(encoding="utf-8").split(" ")
        assert _git(repo.work, "show", f"{selected_tree}:src.py") == "x = 3"
        assert _git(repo.work, "show", ":src.py") == "x = 2"
        assert source.read_text(encoding="utf-8") == "x = 3\n"

    def test_no_ref_or_index_of_the_checkout_changes(self, repo: Repo) -> None:
        (repo.work / "staged.py").write_text("y = 2\n")
        _git(repo.work, "add", "staged.py")

        def state() -> tuple[str, str, str]:
            return (
                _git(repo.work, "rev-parse", "HEAD"),
                _git(repo.work, "status", "--porcelain"),
                _git(repo.work, "for-each-ref"),
            )

        before = state()
        repo.run()

        assert state() == before


class TestWholeSuite:
    """Any doubt is the whole unit suite, never a narrower scope and never a failure."""

    def test_the_selector_saying_whole_suite_is_kept(self, repo: Repo) -> None:
        repo.answer("tests/unit/")
        repo.run()
        assert repo.targets() == FULL

    def test_a_selector_that_selects_nothing_is_the_whole_suite(self, repo: Repo) -> None:
        repo.answer("")
        done = repo.run()
        assert repo.targets() == FULL
        assert "no unit test reaches" in done.stderr

    def test_a_selector_that_fails_is_the_whole_suite(self, repo: Repo) -> None:
        repo.answer("tests/unit/test_a.py", status=1)
        done = repo.run()
        assert (done.returncode, repo.targets()) == (0, FULL)
        assert "unit_targets.py failed" in done.stderr

    @pytest.mark.parametrize("base", ["", "f" * 40])
    def test_no_usable_base_is_the_whole_suite(self, repo: Repo, base: str) -> None:
        done = repo.run(base)
        assert (done.returncode, repo.targets()) == (0, FULL)
        assert not repo.seen.exists()

    def test_wrong_usage_is_an_error(self, repo: Repo) -> None:
        done = subprocess.run(
            ["bash", str(SCRIPT), repo.base], capture_output=True, text=True, check=False
        )
        assert done.returncode == 2


class TestWiring:
    """Both the shards and codex-tests compute the scope, and fall back to the suite."""

    def test_the_script_is_executable(self) -> None:
        assert os.access(SCRIPT, os.X_OK)

    def test_both_jobs_read_the_prs_base(self) -> None:
        jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "pr-pipeline.yml").read_text())[
            "jobs"
        ]
        for job in ("codex-tests-shard", "codex-tests"):
            assert jobs[job]["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
        shard = next(
            s["run"]
            for s in jobs["codex-tests-shard"]["steps"]
            if s.get("name") == "Run this shard of the unit suite"
        )
        assert 'scripts/ci/codex_targets.sh "$BASE_SHA" "$OUT/targets.txt"' in shard
        assert 'echo "tests/unit/" > "$OUT/targets.txt"' in shard
        assert 'uv run pytest "${targets[@]}" --collect-only' in shard
