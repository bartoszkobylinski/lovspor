"""A pre-existing test the author's patch breaks is not the head's regression (#1273).

PR #1270: the author added ``test_forarbeider_authorship_boundaries.py``. Its name
matched an always-run family, so ``test_quality_always_run`` failed only with the
patch applied, and the verdict blamed the head with ``needs-implementation-fix``.
The verdict now re-runs every such failure on the author's tree and on the clean
head: only one that fails again with the patch and passes without it is the
author's, and the patch is discarded; every other failure blocks as before.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

from tests.unit.site_fixtures import git_env

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ci" / "codex_convergence.py"
WORKFLOW = ROOT / ".github" / "workflows" / "pr-pipeline.yml"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("codex_convergence_clean", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cc = _load()
GATE = cc.TestId("tests/test_gate.py", "test_no_stray_file")
OLD = cc.TestId("tests/test_old.py", "test_always_broken")

# A repository gate in miniature: it fails when a file it does not know appears.
GATE_SOURCE = (
    "from pathlib import Path\n\n\n"
    "def test_no_stray_file() -> None:\n"
    "    assert not (Path(__file__).parent / 'test_stray.py').exists()\n"
)
OLD_SOURCE = "def test_always_broken() -> None:\n    assert False\n"


def _git(repo: Path, *args: str) -> str:
    stamp = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t"}
    stamp |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    done = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True, env=git_env(**stamp)
    )
    return done.stdout.strip()


def _repo(tmp_path: Path) -> tuple[Path, str]:
    """A clean head with a gate and a broken test, then the author's stray file on top."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_gate.py").write_text(GATE_SOURCE, encoding="utf-8")
    (repo / "tests" / "test_old.py").write_text(OLD_SOURCE, encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "head")
    (repo / "tests" / "test_stray.py").write_text("def test_new() -> None: ...\n", encoding="utf-8")
    return repo, _git(repo, "rev-parse", "HEAD")


# --- the clean-head run -----------------------------------------------------------


def test_only_a_failure_the_patch_causes_is_induced(tmp_path: Path) -> None:
    repo, before = _repo(tmp_path)
    assert cc.induced_failures(repo, before, [GATE, OLD]) == {GATE}


def test_a_failure_that_passes_on_the_rerun_is_never_induced(tmp_path: Path) -> None:
    """A flaky test, or a race the PR introduced, stays the head's."""
    repo, before = _repo(tmp_path)
    (repo / "tests" / "test_stray.py").unlink()
    assert cc.induced_failures(repo, before, [GATE]) == set()


FLAKY_SOURCE = (
    "from pathlib import Path\n\n\n"
    "def test_no_stray_file() -> None:\n"
    "    count = Path(__file__).parent.parent / 'runs.txt'\n"
    "    runs = int(count.read_text()) + 1 if count.exists() else 1\n"
    "    count.write_text(str(runs))\n"
    "    assert runs % 2 == 0\n"
)


def test_a_flake_that_passes_one_author_tree_rerun_is_not_induced(tmp_path: Path) -> None:
    """Every author-tree rerun must fail; this flake passes every second run."""
    repo, before = _repo(tmp_path)
    (repo / "tests" / "test_gate.py").write_text(FLAKY_SOURCE, encoding="utf-8")
    assert cc.induced_failures(repo, before, [GATE]) == set()


def test_the_reruns_leave_the_author_tree_and_no_worktree_behind(tmp_path: Path) -> None:
    repo, before = _repo(tmp_path)
    cc.induced_failures(repo, before, [GATE])
    assert (repo / "tests" / "test_stray.py").is_file()
    assert len(_git(repo, "worktree", "list").splitlines()) == 1


def test_a_test_skipped_on_the_clean_head_is_never_induced(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    gate = repo / "tests" / "test_gate.py"
    gate.write_text("import pytest\n\n\n@pytest.mark.skip\n" + GATE_SOURCE.split("\n\n\n", 1)[1])
    _git(repo, "commit", "-qam", "skip the gate on the clean head")
    skipped_head = _git(repo, "rev-parse", "HEAD")
    gate.write_text(GATE_SOURCE, encoding="utf-8")
    assert cc.induced_failures(repo, skipped_head, [GATE]) == set()


def test_no_test_verdict_from_either_run_induces_nothing(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    assert cc.induced_failures(repo, "0" * 40, [GATE]) == set()
    missing = cc.TestId("tests/test_gone.py", "test_x")
    assert cc.induced_failures(repo, _git(repo, "rev-parse", "HEAD"), [missing]) == set()


# --- the verdict ------------------------------------------------------------------


def _classify(repo: Path, failures: list, induced: set | None, added: set | None = None):  # type: ignore[no-untyped-def,type-arg]
    verdict = cc.classify(round_number=1, cap=3, failures=failures, added=added or set(), repo=repo)
    return verdict if induced is None else cc.settle(verdict, induced)


def test_a_failure_the_patch_did_not_cause_still_blocks(tmp_path: Path) -> None:
    verdict = _classify(tmp_path, [OLD], set())
    assert (verdict.foreign, verdict.author_induced, verdict.blocks) == ([OLD], [], True)


def test_a_failure_the_patch_caused_is_the_authors(tmp_path: Path) -> None:
    verdict = _classify(tmp_path, [GATE], {GATE})
    assert (verdict.foreign, verdict.author_induced) == ([], [GATE])
    assert (verdict.blocks, verdict.discard) == (False, True)


def test_without_a_rerun_every_foreign_failure_blocks(tmp_path: Path) -> None:
    verdict = _classify(tmp_path, [GATE], None)
    assert (verdict.foreign, verdict.author_induced, verdict.blocks) == ([GATE], [], True)


def test_an_author_failure_still_blocks_beside_an_author_induced_one(tmp_path: Path) -> None:
    mine = cc.TestId("tests/test_stray.py", "test_new")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_stray.py").write_text("def test_new(): ...\n", encoding="utf-8")
    verdict = _classify(tmp_path, [GATE, mine], {GATE}, added={mine})
    assert (verdict.blocking, verdict.author_induced, verdict.blocks) == ([mine], [GATE], True)


def test_the_verdict_json_names_the_authors_failures(tmp_path: Path) -> None:
    data = _classify(tmp_path, [GATE], {GATE}).as_json()
    assert data["author_induced"] == [GATE.node]
    assert (data["blocks"], data["discard"]) == (False, True)


def test_a_discarded_round_is_never_counted_as_blocking(tmp_path: Path) -> None:
    comment = cc.render_comment(_classify(tmp_path, [GATE], {GATE}), "https://run")
    assert cc.count_blocking_rounds(comment) == 0
    assert "BLOCKED" not in comment
    assert GATE.node in comment and "discarded" in comment
    assert "Pre-existing tests broken by this head" not in comment


def test_a_blocked_round_names_the_authors_failures_apart(tmp_path: Path) -> None:
    verdict = _classify(tmp_path, [GATE, OLD], {GATE})
    comment = cc.render_comment(verdict, "https://run")
    head, _, rest = comment.partition("only with the author's patch")
    assert OLD.node in head and GATE.node not in head
    assert GATE.node in rest


# --- the command line -------------------------------------------------------------


def test_the_cli_rechecks_on_the_clean_head_and_keeps_the_patch_unmarked(tmp_path: Path) -> None:
    repo, before = _repo(tmp_path)
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<testsuites><testsuite><testcase classname="tests.test_gate" '
        'name="test_no_stray_file" file="tests/test_gate.py">'
        '<failure message="x">x</failure></testcase></testsuite></testsuites>',
        encoding="utf-8",
    )
    sticky = tmp_path / "sticky.md"
    sticky.write_text("", encoding="utf-8")
    code = cc.main(
        [
            *("--repo", str(repo), "--before-sha", before, "--junit", str(junit)),
            *("--sticky-body", str(sticky), "--pytest-status", "1"),
            *("--verdict", str(tmp_path / "v.json"), "--comment", str(tmp_path / "c.md")),
            "--apply",
        ]
    )
    verdict = json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))
    assert code == 0
    assert (verdict["foreign"], verdict["author_induced"]) == ([], [GATE.node])
    assert (verdict["blocks"], verdict["discard"]) == (False, True)
    assert "xfail" not in (repo / "tests" / "test_gate.py").read_text(encoding="utf-8")


# --- the workflow -----------------------------------------------------------------


def test_the_workflow_drops_a_discarded_patch_before_the_push() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    step = text[text.index("- name: Convergence verdict") :]
    step = step[: step.index("- name: Preserve Codex tests on failure")]
    assert 'echo "discard=$discard" >> "$GITHUB_OUTPUT"' in step
    assert 'git diff "$BEFORE_SHA" -- tests/ > "$RUNNER_TEMP/codex-tests.patch"' in step
    assert "advisory=0" in step
    report = text[text.index("- name: Report advisory proposals") :]
    assert "steps.verdict.outputs.discard == 'true'" in report[: report.index("run:")]
    # #1254: the commit handed to codex-push; a discarded patch is never committed.
    push = text[text.index("- name: Commit the test additions for the push job") :]
    assert "steps.verdict.outputs.discard != 'true'" in push[: push.index("run:")]
    upload = text[text.index("- name: Upload the discarded author patch") :]
    assert "codex-tests.patch" in upload[: upload.index("- name:", 10)]


# --- #1292: how to retest a flake ----------------------------------------------------


def test_a_blocked_foreign_failure_names_the_shard_rerun(tmp_path: Path) -> None:
    """Re-running only the verdict job re-reads the shards' junit (#1292)."""
    comment = cc.render_comment(_classify(tmp_path, [OLD], None), "https://run")
    assert "gh run rerun --job" in comment and "#1292" in comment
    assert cc.count_blocking_rounds(comment) == 0  # the hint adds no counted phrase


def test_a_round_without_foreign_failures_gives_no_rerun_hint(tmp_path: Path) -> None:
    mine = cc.TestId("tests/test_stray.py", "test_new")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_stray.py").write_text("def test_new(): ...\n", encoding="utf-8")
    comment = cc.render_comment(_classify(tmp_path, [mine], None, added={mine}), "https://run")
    assert "gh run rerun --job" not in comment


def test_mixed_blockers_explain_how_to_retest_a_foreign_failure(tmp_path: Path) -> None:
    mine = cc.TestId("tests/test_stray.py", "test_new")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_stray.py").write_text("def test_new(): ...\n", encoding="utf-8")
    verdict = _classify(tmp_path, [OLD, mine], None, added={mine})

    comment = cc.render_comment(verdict, "https://run")

    assert OLD.node in comment and mine.node in comment
    assert "gh run rerun --job <shard job id>" in comment
    assert "also re-runs this verdict" in comment
    assert "same shard junit again" in comment
    assert cc.count_blocking_rounds(comment) == 1
