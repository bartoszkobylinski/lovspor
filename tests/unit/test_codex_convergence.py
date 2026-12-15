"""Unit tests for the codex-tests convergence verdict (issue #248)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tests.unit.site_fixtures import git_env

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci" / "codex_convergence.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("codex_convergence", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolve string annotations through sys.modules[module]; an
    # unregistered module makes that lookup return None at class-creation time.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cc = _load()

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest">
<testcase classname="tests.unit.test_thing" name="test_passes" time="0.1"/>
<testcase classname="tests.unit.test_thing" name="test_new_contract" time="0.1">
  <failure message="assert 2 == 1">x</failure></testcase>
<testcase classname="tests.unit.test_thing" name="test_parametrised[a-b]" time="0.1">
  <failure message="boom">x</failure></testcase>
<testcase classname="tests.unit.test_old" name="test_regressed" time="0.1">
  <error message="TypeError">x</error></testcase>
</testsuite></testsuites>
"""

DIFF = """diff --git a/tests/unit/test_thing.py b/tests/unit/test_thing.py
--- a/tests/unit/test_thing.py
+++ b/tests/unit/test_thing.py
@@ -1,0 +1,8 @@
+def test_new_contract() -> None:
+    assert 2 == 1
+
+
+@pytest.mark.parametrize("x", ["a", "b"])
+def test_parametrised(x: str) -> None:
+    assert x == "a"
+async def test_async_added() -> None: ...
"""


# --- reading the inputs -----------------------------------------------------


def test_round_count_comes_from_the_sticky_comment() -> None:
    body = f"{cc.BLOCKED_PHRASE}.\n---\n{cc.BLOCKED_PHRASE}.\n---\nBLOCKED before the tests ran"
    assert cc.count_blocking_rounds(body) == 2
    assert cc.count_blocking_rounds("") == 0


def test_added_tests_are_the_exact_names_that_did_not_exist_before(tmp_path: Path) -> None:
    """Computed from the AST at both revisions, never from the diff: a diff line
    shows a bare `def test_x` and cannot say which class it lives in."""
    repo = tmp_path
    (repo / "tests" / "unit").mkdir(parents=True)
    path = repo / "tests" / "unit" / "test_thing.py"
    path.write_text(
        "class TestExisting:\n    def test_contract(self): ...\n\n\ndef test_old(): ...\n",
        encoding="utf-8",
    )
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    before = _git(repo, "rev-parse", "HEAD")
    path.write_text(
        "class TestExisting:\n    def test_contract(self): ...\n\n\n"
        "class TestAdded:\n    def test_contract(self): ...\n\n\n"
        "def test_old(): ...\n\n\n"
        "async def test_async_added(): ...\n\n\n"
        '@pytest.mark.parametrize("x", ["a"])\ndef test_parametrised(x): ...\n',
        encoding="utf-8",
    )
    (repo / "tests" / "unit" / "test_brand_new.py").write_text(
        "def test_in_new_file(): ...\n", encoding="utf-8"
    )
    subprocess.run(["git", "add", "-N", "tests/"], cwd=repo, check=True)

    assert cc.added_tests(repo, before) == {
        cc.TestId("tests/unit/test_thing.py", "TestAdded.test_contract"),
        cc.TestId("tests/unit/test_thing.py", "test_async_added"),
        cc.TestId("tests/unit/test_thing.py", "test_parametrised"),
        cc.TestId("tests/unit/test_brand_new.py", "test_in_new_file"),
    }


def test_failures_are_read_from_junit_with_params_stripped(tmp_path: Path) -> None:
    junit = tmp_path / "j.xml"
    junit.write_text(JUNIT, encoding="utf-8")

    assert cc.failed_tests(junit) == [
        cc.TestId("tests/unit/test_thing.py", "test_new_contract"),
        cc.TestId("tests/unit/test_thing.py", "test_parametrised"),
        cc.TestId("tests/unit/test_old.py", "test_regressed"),
    ]


def test_failing_cases_of_one_parametrized_test_are_one_failure(tmp_path: Path) -> None:
    """The marker lands on the function, so N failing cases are one test: N
    entries would stack N identical xfail markers on it (issue #549)."""
    junit = tmp_path / "j.xml"
    junit.write_text(
        "<testsuites><testsuite>"
        + "".join(
            f'<testcase classname="tests.unit.test_thing" name="test_cases[{case}]">'
            '<failure message="x">x</failure></testcase>'
            for case in ("a", "b", "c")
        )
        + '<testcase classname="tests.unit.test_thing" name="test_other">'
        '<failure message="x">x</failure></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    assert cc.failed_tests(junit) == [
        cc.TestId("tests/unit/test_thing.py", "test_cases"),
        cc.TestId("tests/unit/test_thing.py", "test_other"),
    ]


# --- the verdict ---------------------------------------------------------------


def test_deduplication_preserves_distinct_files_and_classes(tmp_path: Path) -> None:
    """One per function (docs/agentic-ci.md), not one per bare method name."""
    junit = tmp_path / "j.xml"
    cases = [
        ("tests.unit.test_thing.TestOne", "a", "failure"),
        ("tests.unit.test_thing.TestTwo", "a", "error"),
        ("tests.unit.test_other.TestOne", "a", "failure"),
        ("tests.unit.test_thing.TestOne", "b", "error"),
    ]
    junit.write_text(
        "<testsuites><testsuite>"
        + "".join(
            f'<testcase classname="{classname}" name="test_cases[{case}]">'
            f'<{outcome} message="x">x</{outcome}></testcase>'
            for classname, case, outcome in cases
        )
        + "</testsuite></testsuites>",
        encoding="utf-8",
    )

    assert cc.failed_tests(junit) == [
        cc.TestId("tests/unit/test_thing.py", "TestOne.test_cases"),
        cc.TestId("tests/unit/test_thing.py", "TestTwo.test_cases"),
        cc.TestId("tests/unit/test_other.py", "TestOne.test_cases"),
    ]


def _repo_with(tmp_path: Path, source: str) -> Path:
    (tmp_path / "tests" / "unit").mkdir(parents=True)
    (tmp_path / "tests" / "unit" / "test_thing.py").write_text(source, encoding="utf-8")
    return tmp_path


def test_a_broken_pre_existing_test_always_blocks_whatever_the_round(tmp_path: Path) -> None:
    """A regression is not a proposal, and no cap makes it advisory."""
    repo = _repo_with(tmp_path, "def test_new_contract(): ...\n")
    failures = [cc.TestId("tests/unit/test_old.py", "test_regressed")]

    verdict = cc.classify(round_number=99, cap=3, failures=failures, added=set(), repo=repo)

    assert verdict.blocks
    assert verdict.foreign == failures
    assert not verdict.advisory


def test_an_untagged_author_failure_blocks_within_the_cap(tmp_path: Path) -> None:
    repo = _repo_with(tmp_path, "def test_new_contract(): ...\n")
    test = cc.TestId("tests/unit/test_thing.py", "test_new_contract")

    verdict = cc.classify(round_number=3, cap=3, failures=[test], added={test}, repo=repo)

    assert verdict.blocking == [test]
    assert verdict.blocks


def test_beyond_the_cap_every_author_failure_is_advisory(tmp_path: Path) -> None:
    """The implementation side has converged; the test side gets its notion of
    diminishing returns from the cap."""
    repo = _repo_with(tmp_path, "def test_new_contract(): ...\n")
    test = cc.TestId("tests/unit/test_thing.py", "test_new_contract")

    verdict = cc.classify(round_number=4, cap=3, failures=[test], added={test}, repo=repo)

    assert verdict.advisory == [test]
    assert not verdict.blocks


def test_a_self_declared_proposal_is_advisory_from_round_one(tmp_path: Path) -> None:
    repo = _repo_with(
        tmp_path,
        "import pytest\n\n@pytest.mark.codex_proposal\ndef test_new_contract(): ...\n",
    )
    test = cc.TestId("tests/unit/test_thing.py", "test_new_contract")

    verdict = cc.classify(round_number=1, cap=3, failures=[test], added={test}, repo=repo)

    assert verdict.advisory == [test]
    assert not verdict.blocks


def test_a_proposal_marker_with_arguments_still_counts(tmp_path: Path) -> None:
    repo = _repo_with(
        tmp_path,
        'import pytest\n\n@pytest.mark.codex_proposal(reason="x")\ndef test_new_contract(): ...\n',
    )
    assert cc.is_proposal(repo, cc.TestId("tests/unit/test_thing.py", "test_new_contract"))


def test_a_proposal_marker_on_a_class_applies_to_its_test_methods(tmp_path: Path) -> None:
    """Pytest class markers are inherited by every test method in the class."""
    repo = _repo_with(
        tmp_path,
        "import pytest\n\n\n"
        "@pytest.mark.codex_proposal\n"
        "class TestProposedContract:\n"
        "    def test_new_contract(self): ...\n",
    )
    test = cc.TestId("tests/unit/test_thing.py", "TestProposedContract.test_new_contract")

    verdict = cc.classify(round_number=1, cap=3, failures=[test], added={test}, repo=repo)

    assert verdict.advisory == [test]
    assert not verdict.blocks


def test_only_the_documented_pytest_proposal_marker_is_advisory(tmp_path: Path) -> None:
    """A same-named attribute on another decorator is not the marker contract."""
    repo = _repo_with(
        tmp_path,
        "class custom:\n"
        "    @staticmethod\n"
        "    def codex_proposal(function):\n"
        "        return function\n\n\n"
        "@custom.codex_proposal\n"
        "def test_new_contract(): ...\n",
    )
    test = cc.TestId("tests/unit/test_thing.py", "test_new_contract")

    verdict = cc.classify(round_number=1, cap=3, failures=[test], added={test}, repo=repo)

    assert verdict.blocking == [test]
    assert not verdict.advisory


def test_class_proposals_follow_only_the_exact_enclosing_chain(tmp_path: Path) -> None:
    """An enclosing class declares a proposal; unrelated classes do not."""
    repo = _repo_with(
        tmp_path,
        "import pytest\n\n"
        "@pytest.mark.codex_proposal\n"
        "class TestOuter:\n"
        "    class TestInner:\n"
        "        async def test_contract(self): ...\n\n"
        "class TestOther:\n"
        "    class TestInner:\n"
        "        async def test_contract(self): ...\n",
    )
    proposed = cc.TestId("tests/unit/test_thing.py", "TestOuter.TestInner.test_contract")
    blocking = cc.TestId("tests/unit/test_thing.py", "TestOther.TestInner.test_contract")
    verdict = cc.classify(
        round_number=1, cap=3, failures=[proposed, blocking], added={proposed, blocking}, repo=repo
    )

    assert verdict.advisory == [proposed]
    assert verdict.blocking == [blocking]
    assert verdict.blocks
    assert not cc.is_proposal(
        repo, cc.TestId("tests/unit/test_thing.py", "TestOuter.TestInner.test_missing")
    )


@pytest.mark.parametrize("condition", ["False", "True", '"False"'])
def test_keyword_conditional_xfail_is_not_a_prior_proposal(tmp_path: Path, condition: str) -> None:
    """The documented prior marker is unconditional, including keyword syntax."""
    repo, before = _committed_repo(
        tmp_path,
        "import pytest\n\n"
        f"@pytest.mark.xfail(condition={condition}, strict=True, "
        'reason="codex proposal, round 4 — owner decision")\n'
        "def test_existing():\n    assert False\n",
    )
    test = cc.TestId("tests/unit/test_thing.py", "test_existing")
    verdict = cc.classify(
        round_number=1, cap=3, failures=[test], added=set(), repo=repo, before_sha=before
    )

    assert verdict.foreign == [test]
    assert verdict.advisory == []
    assert verdict.blocks


def test_only_pytest_mark_xfail_can_preserve_a_proposal(tmp_path: Path) -> None:
    """A same-named decorator from application code is not the strict pytest
    xfail written by the convergence job and must not make a failure advisory."""
    repo = _repo_with(
        tmp_path,
        "class custom:\n"
        "    @staticmethod\n"
        "    def xfail(*, reason):\n"
        "        return lambda function: function\n\n\n"
        '@custom.xfail(reason="codex proposal, unrelated decorator")\n'
        "def test_new_contract(): ...\n",
    )
    test = cc.TestId("tests/unit/test_thing.py", "test_new_contract")

    verdict = cc.classify(round_number=1, cap=3, failures=[test], added={test}, repo=repo)

    assert verdict.blocking == [test]
    assert not verdict.advisory


def test_a_similar_xfail_reason_is_not_the_convergence_proposal_marker(tmp_path: Path) -> None:
    """Only the generated ``codex proposal, …`` reason preserves proposal
    status; an unrelated reason sharing those first words remains blocking."""
    repo = _repo_with(
        tmp_path,
        "import pytest\n\n"
        '@pytest.mark.xfail(strict=True, reason="codex proposal rejected by owner")\n'
        "def test_new_contract(): ...\n",
    )
    test = cc.TestId("tests/unit/test_thing.py", "test_new_contract")

    verdict = cc.classify(round_number=1, cap=3, failures=[test], added={test}, repo=repo)

    assert verdict.blocking == [test]
    assert not verdict.advisory


def test_a_non_strict_xfail_at_the_baseline_is_not_an_inherited_proposal(
    tmp_path: Path,
) -> None:
    """Only the strict xfail written by the convergence job records a prior
    proposal; a hand-written non-strict xfail must not make a regression advisory."""
    repo, before = _committed_repo(
        tmp_path,
        "import pytest\n\n"
        '@pytest.mark.xfail(strict=False, reason="codex proposal, round 4 — owner decision")\n'
        "def test_existing():\n    assert False\n",
    )
    test = cc.TestId("tests/unit/test_thing.py", "test_existing")

    verdict = cc.classify(
        round_number=1,
        cap=3,
        failures=[test],
        added=set(),
        repo=repo,
        before_sha=before,
    )

    assert verdict.foreign == [test]
    assert not verdict.advisory
    assert verdict.blocks


def test_an_inactive_xfail_at_the_baseline_is_not_an_inherited_proposal(
    tmp_path: Path,
) -> None:
    """A conditional xfail that does not apply is not the unconditional marker
    written by the convergence job, even when its reason uses the same prefix."""
    repo, before = _committed_repo(
        tmp_path,
        "import pytest\n\n"
        "@pytest.mark.xfail("
        'False, strict=True, reason="codex proposal, round 4 — owner decision")\n'
        "def test_existing():\n    assert False\n",
    )
    test = cc.TestId("tests/unit/test_thing.py", "test_existing")

    verdict = cc.classify(
        round_number=1,
        cap=3,
        failures=[test],
        added=set(),
        repo=repo,
        before_sha=before,
    )

    assert verdict.foreign == [test]
    assert not verdict.advisory
    assert verdict.blocks


def test_an_unparseable_test_file_is_not_a_proposal(tmp_path: Path) -> None:
    repo = _repo_with(tmp_path, "def test_new_contract(: ...\n")
    assert not cc.is_proposal(repo, cc.TestId("tests/unit/test_thing.py", "test_new_contract"))


# --- marking proposals in place --------------------------------------------------


def test_xfail_is_inserted_above_the_functions_own_decorators(tmp_path: Path) -> None:
    repo = _repo_with(
        tmp_path,
        "import pytest\n\n\n"
        '@pytest.mark.parametrize("x", [1])\n'
        "def test_new_contract(x: int) -> None:\n"
        "    assert x == 2\n",
    )

    cc.mark_xfail(repo, cc.TestId("tests/unit/test_thing.py", "test_new_contract"), "why")

    text = (repo / "tests/unit/test_thing.py").read_text(encoding="utf-8")
    assert text == (
        "import pytest\n\n\n"
        '@pytest.mark.xfail(strict=True, reason="why")\n'
        '@pytest.mark.parametrize("x", [1])\n'
        "def test_new_contract(x: int) -> None:\n"
        "    assert x == 2\n"
    )


def test_xfail_marking_adds_the_pytest_import_when_missing(tmp_path: Path) -> None:
    repo = _repo_with(
        tmp_path,
        '"""Module docstring."""\n\nfrom __future__ import annotations\n\n\n'
        "def test_new_contract() -> None:\n    assert 1 == 2\n",
    )

    cc.mark_xfail(repo, cc.TestId("tests/unit/test_thing.py", "test_new_contract"), "why")

    text = (repo / "tests/unit/test_thing.py").read_text(encoding="utf-8")
    assert "\nimport pytest\n" in text
    assert text.index("from __future__") < text.index("import pytest")
    assert text.index("import pytest") < text.index("@pytest.mark.xfail")
    compile(text, "test_thing.py", "exec")  # still valid Python


def test_marked_proposal_is_reported_as_xfail_not_failure(tmp_path: Path) -> None:
    """The point of strict xfail: green today, and a hard failure the day the
    proposal is implemented, so the marker cannot silently outlive its reason."""
    repo = _repo_with(
        tmp_path,
        "def test_new_contract() -> None:\n    assert 1 == 2\n",
    )
    cc.mark_xfail(repo, cc.TestId("tests/unit/test_thing.py", "test_new_contract"), "why")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "tests/unit/test_thing.py",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 xfailed" in result.stdout


def test_marking_a_missing_function_is_an_error_not_a_silent_no_op(tmp_path: Path) -> None:
    repo = _repo_with(tmp_path, "def test_other(): ...\n")
    with pytest.raises(LookupError):
        cc.mark_xfail(repo, cc.TestId("tests/unit/test_thing.py", "test_gone"), "why")


# --- the comment -------------------------------------------------------------------


def test_blocking_comment_carries_the_phrase_the_round_counter_reads() -> None:
    """The counter and the comment are one contract: change the phrase in one
    place and every PR's round count silently resets to zero."""
    verdict = cc.Verdict(round=2, cap=3, blocking=[cc.TestId("tests/unit/t.py", "test_x")])
    text = cc.render_comment(verdict, "https://run")
    assert cc.BLOCKED_PHRASE in text
    assert "round 2 of 3" in text


def test_advisory_comment_never_carries_the_blocking_phrase() -> None:
    verdict = cc.Verdict(round=4, cap=3, advisory=[cc.TestId("tests/unit/t.py", "test_x")])
    text = cc.render_comment(verdict, "https://run")
    assert cc.BLOCKED_PHRASE not in text
    assert "ADVISORY" in text
    assert "xfail(strict=True)" in text


# --- end to end ----------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        env=git_env(
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@t",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@t",
        ),
    ).stdout.strip()


def test_cli_marks_advisory_proposals_and_writes_the_verdict(tmp_path: Path) -> None:
    repo = _repo_with(tmp_path, "def test_existing(): ...\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    before = _git(repo, "rev-parse", "HEAD")
    (repo / "tests/unit/test_thing.py").write_text(
        "def test_existing(): ...\n\n\ndef test_new_contract() -> None:\n    assert 1 == 2\n",
        encoding="utf-8",
    )
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<testsuites><testsuite><testcase classname="tests.unit.test_thing" '
        'name="test_new_contract"><failure message="x">x</failure></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    sticky = tmp_path / "sticky.md"
    sticky.write_text("\n".join([cc.BLOCKED_PHRASE] * 3), encoding="utf-8")  # cap reached

    code = cc.main(
        [
            "--repo",
            str(repo),
            "--before-sha",
            before,
            "--junit",
            str(junit),
            "--sticky-body",
            str(sticky),
            "--cap",
            "3",
            "--verdict",
            str(tmp_path / "v.json"),
            "--comment",
            str(tmp_path / "c.md"),
            "--apply",
        ]
    )

    assert code == 0
    verdict = json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))
    assert verdict == {
        "round": 4,
        "cap": 3,
        "blocks": False,
        "blocking": [],
        "foreign": [],
        "advisory": ["tests/unit/test_thing.py::test_new_contract"],
        "author_induced": [],
        "discard": False,
        "pipeline_error": None,
    }
    assert "@pytest.mark.xfail(strict=True" in (repo / "tests/unit/test_thing.py").read_text()
    assert "ADVISORY" in (tmp_path / "c.md").read_text(encoding="utf-8")


def test_cli_writes_one_marker_for_every_failing_case_of_one_test(tmp_path: Path) -> None:
    """Three failing parametrize cases of an advisory test get one strict xfail,
    not three stacked copies of it (issue #549)."""
    repo = _repo_with(tmp_path, "def test_existing(): ...\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    before = _git(repo, "rev-parse", "HEAD")
    (repo / "tests/unit/test_thing.py").write_text(
        "import pytest\n\n\ndef test_existing(): ...\n\n\n"
        '@pytest.mark.parametrize("x", ["a", "b", "c"])\n'
        'def test_cases(x: str) -> None:\n    assert x == "z"\n',
        encoding="utf-8",
    )
    junit = tmp_path / "junit.xml"
    junit.write_text(
        "<testsuites><testsuite>"
        + "".join(
            f'<testcase classname="tests.unit.test_thing" name="test_cases[{case}]">'
            '<failure message="x">x</failure></testcase>'
            for case in ("a", "b", "c")
        )
        + "</testsuite></testsuites>",
        encoding="utf-8",
    )
    sticky = tmp_path / "sticky.md"
    sticky.write_text("\n".join([cc.BLOCKED_PHRASE] * 3), encoding="utf-8")  # cap reached

    cc.main(
        [
            *("--repo", str(repo), "--before-sha", before, "--junit", str(junit)),
            *("--sticky-body", str(sticky), "--cap", "3"),
            *("--verdict", str(tmp_path / "v.json"), "--comment", str(tmp_path / "c.md")),
            "--apply",
        ]
    )

    verdict = json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))
    assert verdict["advisory"] == ["tests/unit/test_thing.py::test_cases"]
    text = (repo / "tests/unit/test_thing.py").read_text(encoding="utf-8")
    assert text.count("@pytest.mark.xfail(strict=True") == 1


def test_cli_sees_tests_in_a_brand_new_untracked_file(tmp_path: Path) -> None:
    """The author's new files are untracked; a plain `git diff` would miss every
    test in them and misclassify each failure as a pre-existing regression —
    blocking, forever, with no author test to mark."""
    repo = _repo_with(tmp_path, "def test_existing(): ...\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    before = _git(repo, "rev-parse", "HEAD")
    (repo / "tests/unit/test_brand_new.py").write_text(
        "def test_new_contract() -> None:\n    assert 1 == 2\n", encoding="utf-8"
    )
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<testsuites><testsuite><testcase classname="tests.unit.test_brand_new" '
        'name="test_new_contract"><failure message="x">x</failure></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    sticky = tmp_path / "sticky.md"
    sticky.write_text("", encoding="utf-8")

    cc.main(
        [
            "--repo",
            str(repo),
            "--before-sha",
            before,
            "--junit",
            str(junit),
            "--sticky-body",
            str(sticky),
            "--verdict",
            str(tmp_path / "v.json"),
            "--comment",
            str(tmp_path / "c.md"),
        ]
    )

    verdict = json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))
    assert verdict["foreign"] == []
    assert verdict["blocking"] == ["tests/unit/test_brand_new.py::test_new_contract"]


def test_cli_classifies_a_changed_pre_existing_test_as_authored(tmp_path: Path) -> None:
    """The documented added-or-changed rule must reach the CLI verdict, not
    merely the helper that compares function ASTs."""
    repo = _repo_with(tmp_path, "def test_existing():\n    assert 1 == 1\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    before = _git(repo, "rev-parse", "HEAD")
    (repo / "tests/unit/test_thing.py").write_text(
        "def test_existing():\n    assert 1 == 2\n", encoding="utf-8"
    )
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<testsuites><testsuite><testcase classname="tests.unit.test_thing" '
        'name="test_existing"><failure message="x">x</failure></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    sticky = tmp_path / "sticky.md"
    sticky.write_text("", encoding="utf-8")

    cc.main(
        [
            "--repo",
            str(repo),
            "--before-sha",
            before,
            "--junit",
            str(junit),
            "--sticky-body",
            str(sticky),
            "--verdict",
            str(tmp_path / "v.json"),
            "--comment",
            str(tmp_path / "c.md"),
        ]
    )

    verdict = json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))
    assert verdict["foreign"] == []
    assert verdict["blocking"] == ["tests/unit/test_thing.py::test_existing"]


# Authored by the CI test author on PR #261 — the first live round of this
# mechanism, judging itself — and adopted verbatim.


def test_xfail_marks_the_failing_method_when_class_names_disambiguate_it(tmp_path: Path) -> None:
    """Every advisory failure must mark that test, even when two test classes
    use the same method name."""
    repo = _repo_with(
        tmp_path,
        "import pytest\n\n\n"
        "class TestPassingContract:\n"
        "    def test_contract(self) -> None:\n"
        "        assert True\n\n\n"
        "class TestProposedContract:\n"
        "    def test_contract(self) -> None:\n"
        "        assert False\n",
    )
    junit = tmp_path / "j.xml"
    junit.write_text(
        '<testsuites><testsuite><testcase file="tests/unit/test_thing.py" '
        'classname="tests.unit.test_thing.TestProposedContract" name="test_contract">'
        '<failure message="x">x</failure></testcase></testsuite></testsuites>',
        encoding="utf-8",
    )
    failures = cc.failed_tests(junit)

    assert failures == [cc.TestId("tests/unit/test_thing.py", "TestProposedContract.test_contract")]
    cc.mark_xfail(repo, failures[0], "why")

    text = (repo / "tests/unit/test_thing.py").read_text(encoding="utf-8")
    assert text.index("@pytest.mark.xfail") > text.index("class TestProposedContract:")
    assert text.index("@pytest.mark.xfail") < text.index(
        "        assert False", text.index("class TestProposedContract:")
    )
    assert text.count("@pytest.mark.xfail") == 1


def test_a_method_is_matched_by_its_exact_dotted_name(tmp_path: Path) -> None:
    repo = _repo_with(tmp_path, "class TestFoo:\n    def test_x(self): ...\n")
    method = cc.TestId("tests/unit/test_thing.py", "TestFoo.test_x")

    verdict = cc.classify(round_number=1, cap=3, failures=[method], added={method}, repo=repo)

    assert verdict.blocking == [method]
    assert not verdict.foreign


# Authored by the CI test author on PR #261, round 2, and adopted verbatim.


def test_a_new_method_does_not_claim_an_existing_method_with_the_same_name(
    tmp_path: Path,
) -> None:
    """The contract says a pre-existing failure always blocks. A new method
    with the same leaf name in the same file must not make the old one look
    author-added after the blocking cap."""
    repo = _repo_with(
        tmp_path,
        "class TestExisting:\n"
        "    def test_contract(self): ...\n\n\n"
        "class TestAdded:\n"
        "    def test_contract(self): ...\n",
    )
    existing = cc.TestId("tests/unit/test_thing.py", "TestExisting.test_contract")
    added = cc.TestId("tests/unit/test_thing.py", "TestAdded.test_contract")

    verdict = cc.classify(round_number=4, cap=3, failures=[existing], added={added}, repo=repo)

    assert verdict.foreign == [existing]
    assert not verdict.advisory
    assert verdict.blocks


def test_a_crashed_pytest_run_blocks_even_when_junit_contains_a_failure(tmp_path: Path) -> None:
    """A partial JUnit report must not hide an interrupted pytest run. Exit 2
    means pytest was interrupted, not that its parsed testcase list is a
    complete test verdict."""
    repo = _repo_with(tmp_path, "def test_new_contract(): ...\n")
    test = cc.TestId("tests/unit/test_thing.py", "test_new_contract")

    verdict = cc.classify(
        round_number=4,
        cap=3,
        failures=[test],
        added={test},
        repo=repo,
        pytest_status=2,
    )

    assert verdict.blocks
    assert verdict.pipeline_error is not None
    assert "exited 2" in verdict.pipeline_error


def test_exit_one_with_parsed_failures_is_an_ordinary_test_verdict(tmp_path: Path) -> None:
    """1 is "tests failed" — the one non-zero status that IS a verdict."""
    repo = _repo_with(tmp_path, "def test_new_contract(): ...\n")
    test = cc.TestId("tests/unit/test_thing.py", "test_new_contract")

    verdict = cc.classify(
        round_number=4, cap=3, failures=[test], added={test}, repo=repo, pytest_status=1
    )

    assert verdict.pipeline_error is None
    assert verdict.advisory == [test]


def test_a_class_path_that_does_not_exist_is_a_lookup_error(tmp_path: Path) -> None:
    repo = _repo_with(tmp_path, "class TestFoo:\n    def test_x(self): ...\n")
    with pytest.raises(LookupError):
        cc.mark_xfail(repo, cc.TestId("tests/unit/test_thing.py", "TestBar.test_x"), "why")


def test_a_broken_pytest_run_blocks_even_with_no_parsed_failures(tmp_path: Path) -> None:
    """A collection error exits non-zero and reports no failing testcase. That is
    not "everything passed" — it is "nothing ran"."""
    repo = _repo_with(tmp_path, "def test_x(): ...\n")

    verdict = cc.classify(
        round_number=1, cap=3, failures=[], added=set(), repo=repo, pytest_status=2
    )

    assert verdict.blocks
    assert verdict.pipeline_error is not None
    assert "exited 2" in verdict.pipeline_error
    assert "exited 2" in cc.render_comment(verdict, "https://run")


def test_a_clean_pytest_run_with_no_failures_is_green(tmp_path: Path) -> None:
    repo = _repo_with(tmp_path, "def test_x(): ...\n")
    verdict = cc.classify(
        round_number=1, cap=3, failures=[], added=set(), repo=repo, pytest_status=0
    )
    assert not verdict.blocks


# --- the author's tests are the ones it added OR changed (issues #354, #264) ---


def _committed_repo(tmp_path: Path, source: str) -> tuple[Path, str]:
    repo = tmp_path
    (repo / "tests" / "unit").mkdir(parents=True)
    (repo / "tests" / "unit" / "test_thing.py").write_text(source, encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def test_a_rewritten_pre_existing_test_is_the_authors_not_a_regression(tmp_path: Path) -> None:
    """Issue #354: the author rewrote a test that was already in the tree. The
    head did not touch it; the author did, so it is the author's test."""
    repo, before = _committed_repo(tmp_path, "def test_old():\n    assert 1 == 1\n")
    (repo / "tests" / "unit" / "test_thing.py").write_text(
        "def test_old():\n    assert 1 == 2\n", encoding="utf-8"
    )
    test = cc.TestId("tests/unit/test_thing.py", "test_old")

    assert cc.authored_tests(repo, before) == {test}
    verdict = cc.classify(round_number=1, cap=3, failures=[test], added={test}, repo=repo)
    assert verdict.blocking == [test]
    assert not verdict.foreign


def test_a_new_parametrize_case_in_an_existing_test_is_the_authors(tmp_path: Path) -> None:
    """Issue #264: only the decorator changed, the body did not."""
    repo, before = _committed_repo(
        tmp_path,
        'import pytest\n\n@pytest.mark.parametrize("x", ["a"])\ndef test_cases(x): ...\n',
    )
    (repo / "tests" / "unit" / "test_thing.py").write_text(
        'import pytest\n\n@pytest.mark.parametrize("x", ["a", "b"])\ndef test_cases(x): ...\n',
        encoding="utf-8",
    )

    assert cc.authored_tests(repo, before) == {cc.TestId("tests/unit/test_thing.py", "test_cases")}


def test_an_untouched_pre_existing_test_is_still_foreign(tmp_path: Path) -> None:
    repo, before = _committed_repo(
        tmp_path, "def test_old():\n    assert 1 == 1\n\n\ndef test_other(): ...\n"
    )
    (repo / "tests" / "unit" / "test_thing.py").write_text(
        "def test_old():\n    assert 1 == 1\n\n\ndef test_other(): ...\n\n\ndef test_new(): ...\n",
        encoding="utf-8",
    )

    assert cc.authored_tests(repo, before) == {cc.TestId("tests/unit/test_thing.py", "test_new")}


def test_comments_and_reindentation_do_not_make_a_test_authored(tmp_path: Path) -> None:
    """The authored-test contract compares syntax, not formatting noise."""
    repo, before = _committed_repo(
        tmp_path,
        "def test_old():\n    if True:\n        assert 1 == 1\n",
    )
    (repo / "tests" / "unit" / "test_thing.py").write_text(
        "# explanatory comment\n\n\ndef test_old():\n    if True:\n"
        "            assert 1 == 1  # same assertion\n",
        encoding="utf-8",
    )

    assert cc.authored_tests(repo, before) == set()


def test_reordering_tests_within_a_file_does_not_make_them_authored(tmp_path: Path) -> None:
    """Moved *within* the file. A file moved to another path is a different
    matter — its tests read as new, and the scope guard refuses the round before
    this function is asked (docs/agentic-ci.md); the contract is by path."""
    repo, before = _committed_repo(
        tmp_path, "def test_one():\n    assert 1 == 1\n\n\ndef test_two():\n    assert 2 == 2\n"
    )
    (repo / "tests" / "unit" / "test_thing.py").write_text(
        "def test_two():\n    assert 2 == 2\n\n\ndef test_one():\n    assert 1 == 1\n",
        encoding="utf-8",
    )

    assert cc.authored_tests(repo, before) == set()


def test_a_test_that_was_a_proposal_before_the_round_stays_advisory(tmp_path: Path) -> None:
    """Issue #354, the PR #367 shape: round 4 left the proposal in the tree as a
    strict xfail; round 6 re-authored it without the marker. The marker at
    before-sha says what it is, whatever the author did to it since."""
    repo, before = _committed_repo(
        tmp_path,
        "import pytest\n\n"
        '@pytest.mark.xfail(strict=True, reason="codex proposal, round 4 — owner decision")\n'
        "def test_idea():\n    assert 1 == 2\n",
    )
    (repo / "tests" / "unit" / "test_thing.py").write_text(
        "def test_idea():\n    assert 1 == 2\n", encoding="utf-8"
    )
    test = cc.TestId("tests/unit/test_thing.py", "test_idea")

    verdict = cc.classify(
        round_number=1, cap=3, failures=[test], added={test}, repo=repo, before_sha=before
    )

    assert verdict.advisory == [test]
    assert not verdict.blocks


def test_an_untouched_proposal_at_the_baseline_stays_advisory(tmp_path: Path) -> None:
    """A recorded proposal remains one even when this round authored other tests."""
    proposal = (
        "import pytest\n\n"
        '@pytest.mark.xfail(strict=True, reason="codex proposal, round 2 — owner decision")\n'
        "def test_idea():\n    assert 1 == 2\n\n\n"
    )
    repo, before = _committed_repo(tmp_path, proposal + "def test_existing(): ...\n")
    (repo / "tests" / "unit" / "test_thing.py").write_text(
        proposal + "def test_existing(): ...\n\n\ndef test_new(): ...\n",
        encoding="utf-8",
    )
    test = cc.TestId("tests/unit/test_thing.py", "test_idea")

    authored = cc.authored_tests(repo, before)
    verdict = cc.classify(
        round_number=1,
        cap=3,
        failures=[test],
        added=authored,
        repo=repo,
        before_sha=before,
    )

    assert test not in authored
    assert verdict.advisory == [test]
    assert not verdict.foreign
    assert not verdict.blocks
