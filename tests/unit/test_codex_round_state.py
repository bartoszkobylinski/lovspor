"""codex-tests skips its whole-suite run only on a proven NO_CHANGE round (#1189).

The classifier is ``scripts/ci/codex_round_state.py``. The workflow tests run the
"Classify the author round" step's own block under bash in a real Git
repository, with the real script, and check that every step that would run the
suite or read its verdict is skipped on NO_CHANGE and only on it.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ci" / "codex_round_state.py"
PIPELINE = ROOT / ".github" / "workflows" / "pr-pipeline.yml"
SHA = "a" * 40

sys.path.insert(0, str(SCRIPT.parent))
import codex_round_state as crs  # noqa: E402


def _proven(**override: str) -> dict[str, str]:
    env = {
        "AUTHOR_RESULT": "success",
        "SKIP": "false",
        "PATCH": "false",
        "AUTHOR": "codex",
        "NOT_RUN": "",
        "BEFORE_SHA": SHA,
        "HEAD_SHA": SHA,
        "CHECKOUT_SHA": SHA,
        "DRAFT": "false",
        "CLEAN": "true",
    }
    return {**env, **override}


class TestClassify:
    def test_a_completed_empty_round_on_this_head_is_no_change(self) -> None:
        assert crs.classify(_proven()).name == "NO_CHANGE"

    def test_the_claude_fallback_author_counts_as_a_round(self) -> None:
        assert crs.classify(_proven(AUTHOR="claude")).name == "NO_CHANGE"

    @pytest.mark.parametrize(
        ("override", "state"),
        [
            ({"AUTHOR_RESULT": "failure"}, "FAILURE"),
            ({"AUTHOR_RESULT": "cancelled"}, "FAILURE"),
            ({"AUTHOR_RESULT": "skipped"}, "UNKNOWN"),
            ({"AUTHOR_RESULT": ""}, "UNKNOWN"),
            ({"SKIP": "true"}, "ANTILOOP"),
            ({"SKIP": ""}, "UNKNOWN"),
            ({"NOT_RUN": "the agent executed no command"}, "FAILURE"),
            ({"AUTHOR": ""}, "UNKNOWN"),
            ({"AUTHOR": "someone"}, "UNKNOWN"),
            ({"PATCH": "true"}, "CHANGED"),
            ({"PATCH": ""}, "UNKNOWN"),
            ({"PATCH": "False"}, "UNKNOWN"),
            ({"BEFORE_SHA": ""}, "UNKNOWN"),
            ({"BEFORE_SHA": "abc"}, "UNKNOWN"),
            ({"HEAD_SHA": "b" * 40}, "UNKNOWN"),
            ({"CHECKOUT_SHA": "c" * 40}, "UNKNOWN"),
            ({"BEFORE_SHA": "A" * 40, "HEAD_SHA": "A" * 40, "CHECKOUT_SHA": "A" * 40}, "UNKNOWN"),
            ({"DRAFT": "true"}, "UNKNOWN"),
            ({"DRAFT": ""}, "UNKNOWN"),
            ({"CLEAN": "false"}, "CHANGED"),
            ({"CLEAN": ""}, "CHANGED"),
        ],
    )
    def test_anything_not_proven_is_not_no_change(
        self, override: dict[str, str], state: str
    ) -> None:
        assert crs.classify(_proven(**override)).name == state

    def test_a_missing_field_is_never_no_change(self) -> None:
        # NOT_RUN is empty exactly when the round ran: GitHub leaves an output of a
        # step that passed unset, and the author job's success covers that step.
        for field in (f for f in crs.FIELDS if f != "NOT_RUN"):
            env = {k: v for k, v in _proven().items() if k != field}
            assert crs.classify(env).name != "NO_CHANGE", field

    def test_a_failed_lane_wins_over_an_empty_patch(self) -> None:
        assert crs.classify(_proven(AUTHOR_RESULT="failure", PATCH="false")).name == "FAILURE"


class TestCli:
    def _run(self, env: dict[str, str]) -> list[str]:
        done = subprocess.run(
            [sys.executable, str(SCRIPT)],
            env={"PATH": os.environ["PATH"], **env},
            capture_output=True, text=True, check=True,
        )  # fmt: skip
        return done.stdout.splitlines()

    def test_it_prints_state_and_reason_lines_for_github_output(self) -> None:
        lines = self._run(_proven())

        assert lines[0] == "state=NO_CHANGE"
        assert lines[1].startswith("reason=")
        assert len(lines) == 2

    def test_a_multiline_reason_stays_one_output_line(self) -> None:
        lines = self._run(_proven(NOT_RUN="no exec\nstate=NO_CHANGE"))

        assert lines[0] == "state=FAILURE"
        assert len(lines) == 2
        assert "state=NO_CHANGE" in lines[1]
        assert lines[1].startswith("reason=")


def _steps() -> list[dict[str, object]]:
    pipeline = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))
    return pipeline["jobs"]["codex-tests"]["steps"]  # type: ignore[no-any-return]


def _step(name: str) -> dict[str, object]:
    return next(s for s in _steps() if s.get("name") == name)


def _git(cwd: Path, *argv: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
        cwd=cwd, capture_output=True, text=True, check=True,
    )  # fmt: skip
    return done.stdout.strip()


class Rig:
    """The "Classify the author round" block, run under bash in a real repository."""

    def __init__(self, tmp_path: Path) -> None:
        self.work = tmp_path / "work"
        (self.work / "scripts" / "ci").mkdir(parents=True)
        shutil.copy2(SCRIPT, self.work / "scripts" / "ci")
        _git(self.work, "init", "-q")
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-qm", "base")
        self.head = _git(self.work, "rev-parse", "HEAD")
        self.output = tmp_path / "github-output"

    def run(self, **override: str) -> dict[str, str]:
        env = {
            "PATH": os.environ["PATH"],
            "GITHUB_OUTPUT": str(self.output),
            **{
                k: v
                for k, v in _proven(HEAD_SHA=self.head, BEFORE_SHA=self.head).items()
                if k not in ("CHECKOUT_SHA", "CLEAN")
            },
            **override,
        }
        block = str(_step("Classify the author round")["run"])
        subprocess.run(
            ["bash", "-e", "-c", block], cwd=self.work, env=env, check=True, capture_output=True
        )
        lines = self.output.read_text(encoding="utf-8").splitlines()
        return dict(line.split("=", 1) for line in lines)


class TestWorkflowStep:
    def test_a_clean_checkout_of_the_reviewed_head_is_no_change(self, tmp_path: Path) -> None:
        assert Rig(tmp_path).run()["state"] == "NO_CHANGE"

    def test_an_untracked_file_in_the_checkout_is_changed(self, tmp_path: Path) -> None:
        rig = Rig(tmp_path)
        (rig.work / "tests").mkdir()
        (rig.work / "tests" / "test_new.py").write_text("def test_x():\n    pass\n")

        assert rig.run()["state"] == "CHANGED"

    @pytest.mark.parametrize("staged", [False, True])
    def test_a_modified_tracked_file_is_changed(self, tmp_path: Path, staged: bool) -> None:
        rig = Rig(tmp_path)
        script = rig.work / "scripts" / "ci" / "codex_round_state.py"
        script.write_text(script.read_text(encoding="utf-8") + "\n# modified\n", encoding="utf-8")
        if staged:
            _git(rig.work, "add", str(script))

        assert rig.run()["state"] == "CHANGED"

    def test_a_checkout_on_another_commit_is_not_no_change(self, tmp_path: Path) -> None:
        rig = Rig(tmp_path)
        (rig.work / "later.txt").write_text("x")
        _git(rig.work, "add", "-A")
        _git(rig.work, "commit", "-qm", "moved on")

        assert rig.run()["state"] == "UNKNOWN"

    def test_a_head_without_the_script_is_unknown(self, tmp_path: Path) -> None:
        rig = Rig(tmp_path)
        (rig.work / "scripts" / "ci" / "codex_round_state.py").unlink()
        _git(rig.work, "commit", "-qam", "drop the script")
        rig.head = _git(rig.work, "rev-parse", "HEAD")

        assert rig.run()["state"] == "UNKNOWN"


class TestWiring:
    """Every step that would run the suite or read its verdict skips on NO_CHANGE only."""

    GUARDED = (
        "Download the shards' evidence",
        "Run tests on Codex additions",
        "Convergence verdict",
        "Report advisory proposals",
    )

    @pytest.mark.parametrize("name", GUARDED)
    def test_the_suite_and_its_verdict_skip_on_no_change(self, name: str) -> None:
        assert "steps.round.outputs.state != 'NO_CHANGE'" in str(_step(name)["if"])

    def test_the_round_is_classified_before_the_suite_would_run(self) -> None:
        names = [s.get("name") for s in _steps()]

        assert names.index("Normalize and lint Codex output") < names.index(
            "Classify the author round"
        )
        assert names.index("Classify the author round") < names.index(
            "Download the shards' evidence"
        )
        assert names.index("Classify the author round") < names.index(
            "Run tests on Codex additions"
        )

    def test_the_no_change_record_reads_the_reason_from_the_environment(self) -> None:
        step = _step("Record a round that changed nothing")

        assert step["if"] == "steps.round.outputs.state == 'NO_CHANGE'"
        assert "${{" not in str(step["run"])

    def test_the_classifier_reads_agent_outputs_from_the_environment_only(self) -> None:
        assert "${{" not in str(_step("Classify the author round")["run"])

    def test_classifier_receives_the_author_and_event_outputs(self) -> None:
        pipeline = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))
        job = pipeline["jobs"]["codex-tests"]
        env = {**job["env"], **_step("Classify the author round")["env"]}

        for field, expression in {
            "AUTHOR_RESULT": "needs.codex-author.result",
            "SKIP": "needs.codex-author.outputs.skip",
            "PATCH": "needs.codex-author.outputs.patch",
            "AUTHOR": "needs.codex-author.outputs.author",
            "NOT_RUN": "needs.codex-author.outputs.not_run",
            "BEFORE_SHA": "needs.codex-author.outputs.before_sha",
            "HEAD_SHA": "github.event.pull_request.head.sha",
            "DRAFT": "github.event.pull_request.draft",
        }.items():
            assert env[field] == "${{ " + expression + " }}"

    def test_the_shards_start_only_for_a_patch_that_is_not_explicitly_empty(self) -> None:
        pipeline = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))
        condition = pipeline["jobs"]["codex-tests-shard"]["if"]

        assert "needs.codex-author.outputs.patch != 'false'" in condition

    def test_the_push_and_escalation_steps_are_untouched(self) -> None:
        assert "NO_CHANGE" not in str(_step("Commit the test additions for the push job")["if"])
        assert "NO_CHANGE" not in str(
            _step("Escalate — Codex test exposed an implementation defect")["if"]
        )
