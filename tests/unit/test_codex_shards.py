"""codex-tests reads the sharded suite only when it provably is the whole suite (D6).

These tests run the workflow's own "Run tests on Codex additions" block under bash,
in a real Git repository with the real suite_shards.py; only `uv` (to run that
script) and codex_suite.sh (the whole-suite fallback, which records that it ran)
are stand-ins.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
PIPELINE = ROOT / ".github" / "workflows" / "pr-pipeline.yml"
IDS = [f"tests/unit/test_{n}.py::t" for n in "abcd"]


def _step() -> str:
    steps = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))["jobs"]["codex-tests"]["steps"]
    return next(s["run"] for s in steps if s.get("name") == "Run tests on Codex additions")


def _git(cwd: Path, *argv: str, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
        cwd=cwd, env=env, capture_output=True, text=True, check=True,
    )  # fmt: skip
    return done.stdout.strip()


class Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.work = tmp_path / "work"
        self.temp = tmp_path / "runner-temp"
        self.bin = tmp_path / "bin"
        for path in (self.work / "scripts" / "ci", self.temp, self.bin):
            path.mkdir(parents=True)
        shutil.copy2(ROOT / "scripts" / "ci" / "suite_shards.py", self.work / "scripts" / "ci")
        self.fallback = tmp_path / "fallback-ran"
        suite = self.work / "scripts" / "ci" / "codex_suite.sh"
        suite.write_text(f'#!/bin/sh\necho "$@" > "{self.fallback}"\nexit 0\n', encoding="utf-8")
        suite.chmod(0o755)
        uv = self.bin / "uv"
        uv.write_text(f'#!/bin/sh\nshift; shift\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
        uv.chmod(0o755)
        _git(self.work, "init", "-q")
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-qm", "base")
        self.shards = self.temp / "codex-shards"

    def tree(self) -> str:
        env = {**os.environ, "GIT_INDEX_FILE": str(self.temp / "expected.index")}
        _git(self.work, "add", "-A", env=env)
        return _git(self.work, "write-tree", env=env)

    def scope(self, *paths: str) -> None:
        """A stand-in codex_targets.sh that names ``paths`` as the round's scope."""
        script = self.work / "scripts" / "ci" / "codex_targets.sh"
        lines = "".join(f"echo {path}\n" for path in paths)
        script.write_text(f'#!/bin/sh\n{{\n{lines}}} > "$2"\n', encoding="utf-8")
        script.chmod(0o755)

    def shard(
        self, index: int, status: int = 0, tree: str | None = None, targets: str = "tests/unit/"
    ) -> None:
        shard = self.shards / f"codex-shard-head-{index}"
        shard.mkdir(parents=True)
        (shard / "targets.txt").write_text(f"{targets}\n")
        (shard / "collected.txt").write_text("\n".join([*IDS, "4 tests collected"]) + "\n")
        name = IDS[index - 1].split("::")[0].removesuffix(".py").replace("/", ".")
        failure = '<failure message="x"/>' if status == 1 else ""
        (shard / "junit.xml").write_text(
            f'<?xml version="1.0"?><testsuites><testsuite name="pytest">'
            f'<testcase classname="{name}" name="t">{failure}</testcase></testsuite></testsuites>'
        )
        (shard / "sha.txt").write_text(f"{tree or self.tree()}\n")
        (shard / "status.txt").write_text(f"{status}\n")
        (shard / "pytest.log").write_text(f"shard {index}\n")
        if status in (0, 1):
            (shard / "passed").write_text("passed\n")

    def run(
        self, result: str = "success", patch: str = "true"
    ) -> tuple[subprocess.CompletedProcess[str], str]:
        output = self.temp / "github-output"
        env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "HOME": str(self.temp),
            "RUNNER_TEMP": str(self.temp),
            "GITHUB_OUTPUT": str(output),
            "SHARDS_RESULT": result,
            "CODEX_SHARDS": "4",
            "CODEX_SUITE_BUDGET_SECONDS": "60",
            "BASE_SHA": "0" * 40,
            "PATCH": patch,
        }
        done = subprocess.run(
            ["bash", "-c", _step()],
            cwd=self.work,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return done, output.read_text(encoding="utf-8") if output.exists() else ""


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


class TestCodexShards:
    def test_proven_shards_are_the_verdict_and_the_suite_does_not_run_again(self, rig: Rig) -> None:
        for index in range(1, 5):
            rig.shard(index)

        done, output = rig.run()

        assert output.strip() == "status=0", done.stdout + done.stderr
        assert not rig.fallback.exists()
        merged = (rig.temp / "codex-junit.xml").read_text(encoding="utf-8")
        assert merged.count("<testcase") == 4

    def test_a_failing_test_in_any_shard_makes_the_status_one(self, rig: Rig) -> None:
        for index in range(1, 5):
            rig.shard(index, status=1 if index == 3 else 0)

        _, output = rig.run()

        assert output.strip() == "status=1"
        assert not rig.fallback.exists()

    def test_evidence_from_another_tree_runs_the_whole_suite_here(self, rig: Rig) -> None:
        for index in range(1, 5):
            rig.shard(index, tree="0" * 40 if index == 2 else None)

        done, output = rig.run()

        assert rig.fallback.exists()
        assert output.strip() == "status=0"
        assert "running it here" in done.stdout

    @pytest.mark.parametrize("result", ["failure", "cancelled", "skipped", ""])
    def test_shard_jobs_that_did_not_succeed_run_the_whole_suite_here(
        self, rig: Rig, result: str
    ) -> None:
        for index in range(1, 5):
            rig.shard(index)

        rig.run(result)

        assert rig.fallback.exists()

    def test_a_missing_shard_runs_the_whole_suite_here(self, rig: Rig) -> None:
        for index in range(1, 4):
            rig.shard(index)

        rig.run()

        assert rig.fallback.exists()

    def test_a_shard_without_a_test_verdict_runs_the_whole_suite_here(self, rig: Rig) -> None:
        for index in range(1, 5):
            rig.shard(index, status=124 if index == 4 else 0)

        rig.run()

        assert rig.fallback.exists()


class TestScope:
    """E8: the shards count only for the scope this job computes on its own tree."""

    def test_without_the_scope_script_the_scope_is_the_whole_unit_suite(self, rig: Rig) -> None:
        for index in range(1, 4):
            rig.shard(index)

        rig.run()

        assert rig.fallback.read_text().split()[2] == "tests/unit/"

    def test_shards_that_ran_the_same_scope_are_the_verdict(self, rig: Rig) -> None:
        rig.scope("tests/unit/test_a.py")
        for index in range(1, 5):
            rig.shard(index, targets="tests/unit/test_a.py")

        done, output = rig.run()

        assert output.strip() == "status=0", done.stdout + done.stderr
        assert not rig.fallback.exists()

    def test_shards_that_ran_another_scope_are_no_evidence(self, rig: Rig) -> None:
        rig.scope("tests/unit/test_a.py")
        for index in range(1, 5):
            rig.shard(index, targets="tests/unit/" if index == 3 else "tests/unit/test_a.py")

        done, _ = rig.run()

        assert "another scope" in done.stdout
        assert rig.fallback.read_text().split()[2] == "tests/unit/test_a.py"

    def test_a_shard_with_no_scope_file_is_no_evidence(self, rig: Rig) -> None:
        for index in range(1, 5):
            rig.shard(index)
        (rig.shards / "codex-shard-head-2" / "targets.txt").unlink()

        rig.run()

        assert rig.fallback.exists()

    def test_the_fallback_runs_the_scope_this_job_computed(self, rig: Rig) -> None:
        rig.scope("tests/unit/test_a.py", "tests/unit/test_b.py")

        rig.run()

        assert rig.fallback.read_text().split()[2:4] == [
            "tests/unit/test_a.py",
            "tests/unit/test_b.py",
        ]

    @pytest.mark.parametrize("patch", ["false", ""])
    def test_a_round_with_no_applied_patch_keeps_the_whole_suite(
        self, rig: Rig, patch: str
    ) -> None:
        """#1189: with no agent change there is nothing to scope by."""
        rig.scope("tests/unit/test_a.py")

        rig.run(patch=patch)

        assert rig.fallback.read_text().split()[2] == "tests/unit/"

    def test_an_empty_scope_file_runs_the_whole_suite(self, rig: Rig) -> None:
        script = rig.work / "scripts" / "ci" / "codex_targets.sh"
        script.write_text('#!/bin/sh\n: > "$2"\n', encoding="utf-8")
        script.chmod(0o755)

        rig.run()

        assert rig.fallback.read_text().split()[2] == "tests/unit/"

    def test_a_shard_given_no_file_leaves_no_evidence_instead_of_running_bare_pytest(
        self,
    ) -> None:
        steps = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))["jobs"]["codex-tests-shard"]
        run = next(
            s["run"] for s in steps["steps"] if s.get("name") == "Run this shard of the unit suite"
        )

        guard = run.index('if [ "${#files[@]}" -eq 0 ]; then')
        suite = run.index('scripts/ci/codex_suite.sh "$CODEX_SHARD_BUDGET_SECONDS"')
        assert guard < suite
        assert "exit 0" in run[guard:suite]
        assert run.index("exit 0", guard) < run.index('echo passed > "$OUT/passed"')
