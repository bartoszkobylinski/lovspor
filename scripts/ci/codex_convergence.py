#!/usr/bin/env python3
"""Convergence verdict for the codex-tests job (issue #248).

The independent test author treats "I can write a failing test" as "the
implementation is wrong". On a fresh PR those are the same thing. On a mature
one they diverge: an author with unlimited rounds can always invent a tighter
contract than any spec or corpus fact requires, every proposal is individually
defensible, and nothing in the loop ever concludes "the contract is satisfied".
Seven rounds on PR #257 and fourteen on #244 are the record.

This script is the fixed point. After the author's tests have run it decides,
from the junit result and the PR's own history, which failures BLOCK and which
are ADVISORY:

* A failing test the author did not add — a pre-existing test broken by the
  PR — always blocks. That is a regression, not a proposal. Each one is first
  run again, serially, on the author's tree and on the clean head without the
  patch (#1273): a test that fails again with the patch and passes without it
  was broken by the patch itself, not by the PR, so it is the author's defect.
  The round's patch is then discarded, never pushed, and the head is not
  blamed. A test that passes on the rerun, fails on the clean head too, or gets
  no test verdict from either run keeps blocking.
* A failing author test carrying ``@pytest.mark.codex_proposal`` is advisory:
  the author itself said "this is a stricter contract I propose", not "this
  violates the PR's stated contract or corpus reality".
* Once the PR has already been blocked ``--cap`` times by this job, EVERY new
  author failure is advisory. The implementation side has converged by then;
  the test side has no notion of diminishing returns, so the cap supplies one.

Advisory failures are not thrown away. With ``--apply`` each one is marked
``xfail(strict=True)`` in place and committed with the rest of the round: the
proposal stays in the tree, visible, and the day the contract IS implemented
the strict xfail turns into a hard failure that says "remove this marker". The
owner decides which proposals to implement; the pipeline no longer decides for
them by staying red.

Round counting reads the pipeline's sticky comment: a blocking round leaves no
commit (the tests were not pushed), so the comment is the only durable record.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

BLOCKED_PHRASE = "Codex-authored tests fail against this head"
PROPOSAL_MARKER = "codex_proposal"
#: Exactly what :func:`mark_xfail` is given below — a hand-written reason that
#: merely starts with the words ("codex proposal rejected by owner") is not the
#: pipeline's marker and must not make a failure advisory.
XFAIL_PROPOSAL_PREFIX = "codex proposal, round "


@dataclass(frozen=True)
class TestId:
    """A test by file and name. ``name`` is dotted for a method —
    ``TestFoo.test_bar`` — because two classes may share a method name and an
    xfail marker on the wrong one silences a passing test while the failing one
    keeps failing."""

    file: str
    name: str

    @property
    def node(self) -> str:
        return f"{self.file}::{self.name.replace('.', '::')}"

    @property
    def leaf(self) -> str:
        """The bare function name — what a diff line shows."""
        return self.name.rsplit(".", 1)[-1]


@dataclass
class Verdict:
    round: int
    cap: int
    blocking: list[TestId] = field(default_factory=list)
    foreign: list[TestId] = field(default_factory=list)
    advisory: list[TestId] = field(default_factory=list)
    # Pre-existing tests that fail only with the author's patch: they pass on the
    # clean head (#1273). The patch broke them, so it is discarded, not pushed.
    author_induced: list[TestId] = field(default_factory=list)
    # pytest itself failed in a way the junit does not account for — a
    # collection error, a crash, an absent report. Not a test verdict at all,
    # and never something to wave through as "no failures parsed".
    pipeline_error: str | None = None

    @property
    def blocks(self) -> bool:
        return bool(self.blocking or self.foreign or self.pipeline_error)

    @property
    def discard(self) -> bool:
        """The author's patch broke a pre-existing test: it must never be pushed."""
        return bool(self.author_induced)

    def as_json(self) -> dict[str, object]:
        return {
            "round": self.round,
            "cap": self.cap,
            "blocks": self.blocks,
            "blocking": [t.node for t in self.blocking],
            "foreign": [t.node for t in self.foreign],
            "advisory": [t.node for t in self.advisory],
            "author_induced": [t.node for t in self.author_induced],
            "discard": self.discard,
            "pipeline_error": self.pipeline_error,
        }


def count_blocking_rounds(sticky_body: str) -> int:
    """How many times this job has already blocked the PR."""
    return sticky_body.count(BLOCKED_PHRASE)


def added_tests(repo: Path, before_sha: str) -> set[TestId]:
    """Test functions that exist now and did not exist at ``before_sha``.

    Computed from the AST of each changed test file at both revisions — not
    from the diff. A diff line shows a bare ``def test_x`` and cannot say which
    class it lives in, so a new ``TestB.test_x`` would let a pre-existing
    ``TestA.test_x`` pass as the author's; the contract says a pre-existing
    failure always blocks, so the names must be exact.
    """
    changed = subprocess.run(  # noqa: S603
        ["git", "diff", "--name-only", before_sha, "--", "tests/"],  # noqa: S607
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    found: set[TestId] = set()
    for file in changed:
        if not file.endswith(".py"):
            continue
        now = repo / file
        after = _test_names(now.read_text(encoding="utf-8")) if now.is_file() else set()
        shown = subprocess.run(  # noqa: S603
            ["git", "show", f"{before_sha}:{file}"],  # noqa: S607
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        before = _test_names(shown.stdout) if shown.returncode == 0 else set()
        found.update(TestId(file, name) for name in after - before)
    return found


def authored_tests(repo: Path, before_sha: str) -> set[TestId]:
    """Test functions the author added **or changed** since ``before_sha``.

    A pre-existing test the author rewrote — or gave a new parametrize case —
    is the author's work, not a regression the head introduced: the head did
    not touch it (issues #354, #264). Changed means the function's AST differs,
    decorators included; a test re-ordered or re-indented within its file is
    not changed. Files are compared by path: a renamed test file reads as new
    tests, and that is not a case to handle, because the scope guard fails a
    round that renames a test file away (docs/agentic-ci.md, "What the scope
    guard does and does not decide").
    """
    found: set[TestId] = set()
    for file, before, after in _test_files_at(repo, before_sha):
        found.update(TestId(file, name) for name, node in after.items() if before.get(name) != node)
    return found


def _test_files_at(repo: Path, before_sha: str) -> list[tuple[str, dict[str, str], dict[str, str]]]:
    """Each changed test file with its test nodes at ``before_sha`` and now."""
    changed = subprocess.run(  # noqa: S603
        ["git", "diff", "--name-only", before_sha, "--", "tests/"],  # noqa: S607
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    files = []
    for file in changed:
        if not file.endswith(".py"):
            continue
        now = repo / file
        after = _test_nodes(now.read_text(encoding="utf-8")) if now.is_file() else {}
        shown = _show(repo, before_sha, file)
        files.append((file, _test_nodes(shown) if shown is not None else {}, after))
    return files


def _show(repo: Path, sha: str, file: str) -> str | None:
    """The file's text at ``sha``, or None when it did not exist there."""
    shown = subprocess.run(  # noqa: S603
        ["git", "show", f"{sha}:{file}"],  # noqa: S607
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return shown.stdout if shown.returncode == 0 else None


def _test_names(source: str) -> set[str]:
    """Dotted names of every test function in ``source``; empty if unparseable."""
    return set(_test_nodes(source))


def _test_nodes(source: str) -> dict[str, str]:
    """Dotted name -> AST dump of every test function in ``source``; empty if unparseable."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    nodes: dict[str, str] = {}

    def walk(scope: ast.Module | ast.ClassDef, prefix: str) -> None:
        for node in scope.body:
            if isinstance(node, ast.ClassDef):
                walk(node, f"{prefix}{node.name}.")
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith(
                "test"
            ):
                nodes[f"{prefix}{node.name}"] = ast.dump(node)

    walk(tree, "")
    return nodes


def failed_tests(junit_path: Path) -> list[TestId]:
    """Failing and erroring tests from a pytest junit report, one per function.

    The parametrize id is dropped and the result deduplicated: the verdict and
    the xfail marker are per function, so N failing cases are one test, not N
    copies of the same marker stacked on it (issue #549). The marker therefore
    covers every case: were one case to pass, its strict xfail would XPASS and
    fail loudly, never mask anything.
    """
    root = ET.parse(junit_path).getroot()  # noqa: S314 - pytest-written file on the runner
    failures: list[TestId] = []
    for case in root.iter("testcase"):
        if case.find("failure") is None and case.find("error") is None:
            continue
        failures.append(_case_id(case))
    return list(dict.fromkeys(failures))


def _case_id(case: ET.Element) -> TestId:
    """The test function of one junit testcase, its parametrize id dropped."""
    classname = case.get("classname", "")
    name = re.sub(r"\[.*\]$", "", case.get("name", ""))
    file = case.get("file")
    if file:
        # module path = the file's dotted form; whatever follows is classes
        module = file.removesuffix(".py").replace("/", ".")
        classes = classname.removeprefix(module).strip(".")
    else:
        # No file attribute: assume the last capitalised segments are classes
        parts = classname.split(".")
        split = len(parts)
        while split > 1 and parts[split - 1][:1].isupper():
            split -= 1
        file = "/".join(parts[:split]) + ".py"
        classes = ".".join(parts[split:])
    return TestId(file, f"{classes}.{name}" if classes else name)


def is_proposal(repo: Path, test: TestId, before_sha: str | None = None) -> bool:
    """Whether the test is a proposal: ``@pytest.mark.codex_proposal``, or the
    strict xfail a previous round wrote (``reason="codex proposal, …"``).

    Checked in the working tree and, when ``before_sha`` is given, at that
    revision too: a round that re-authors last round's proposal without its
    marker has not turned it into a regression (issue #354).
    """
    path = repo / test.file
    sources = [path.read_text(encoding="utf-8")] if path.is_file() else []
    if before_sha is not None and (earlier := _show(repo, before_sha, test.file)) is not None:
        sources.append(earlier)
    return any(_declares_proposal(source, test.name) for source in sources)


def _declares_proposal(source: str, name: str) -> bool:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    chain = _find_chain(tree, name)
    # pytest hands a class's marks to every method in it, so a marker on any
    # enclosing class declares the method a proposal just as its own would.
    return chain is not None and any(
        _is_proposal_decorator(d) for node in chain for d in node.decorator_list
    )


Definition = ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef


def _find_function(tree: ast.Module, dotted: str) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """Resolve ``Class.Inner.test_x`` or ``test_x`` to its definition node."""
    chain = _find_chain(tree, dotted)
    leaf = chain[-1] if chain else None
    return leaf if isinstance(leaf, ast.FunctionDef | ast.AsyncFunctionDef) else None


def _find_chain(tree: ast.Module, dotted: str) -> list[Definition] | None:
    """The enclosing classes of ``Class.Inner.test_x``, outermost first, then the function."""
    *classes, leaf = dotted.split(".")
    scope: ast.Module | ast.ClassDef = tree
    chain: list[Definition] = []
    for name in classes:
        found = next(
            (n for n in scope.body if isinstance(n, ast.ClassDef) and n.name == name), None
        )
        if found is None:
            return None
        chain.append(found)
        scope = found
    for node in scope.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == leaf:
            return [*chain, node]
    return None


def _is_proposal_decorator(node: ast.expr) -> bool:
    """Match ``pytest.mark.codex_proposal`` / ``mark.codex_proposal``, bare or called,
    or the ``pytest.mark.xfail(reason="codex proposal, …")`` that :func:`mark_xfail`
    writes for an advisory finding.

    Only the pytest marker is the contract: a same-named attribute on any other
    object (``@custom.codex_proposal``, ``@custom.xfail(reason="codex proposal")``)
    is not a proposal — otherwise application code could make a failure advisory.
    """
    target = node.func if isinstance(node, ast.Call) else node
    if not isinstance(target, ast.Attribute) or not _is_pytest_mark(target.value):
        return False
    if target.attr == "xfail":
        return isinstance(node, ast.Call) and _is_proposal_xfail(node)
    return target.attr == PROPOSAL_MARKER


def _is_proposal_xfail(call: ast.Call) -> bool:
    """The xfail :func:`mark_xfail` writes: unconditional, strict, with the round's reason.

    ``strict`` is half the contract. A non-strict xfail swallows the failure
    whatever the reason says, so reading one as a prior round's proposal would
    let a hand-written marker turn a regression advisory.

    Unconditional is the other half. ``xfail(False, …)`` is inactive: the test
    runs and fails as a plain failure, and reading it as a proposal would let
    ``--apply`` write an active strict xfail over that regression.
    """
    unconditional = not call.args and all(k.arg != "condition" for k in call.keywords)
    return unconditional and _is_strict(call) and _reason_is_codex_proposal(call)


def _is_strict(call: ast.Call) -> bool:
    return any(
        keyword.arg == "strict" and keyword.value.value is True
        for keyword in call.keywords
        if isinstance(keyword.value, ast.Constant)
    )


def _is_pytest_mark(mark: ast.expr) -> bool:
    """``pytest.mark`` or a bare ``mark`` — the two spellings the contract accepts."""
    if isinstance(mark, ast.Name):
        return mark.id == "mark"
    return (
        isinstance(mark, ast.Attribute)
        and mark.attr == "mark"
        and isinstance(mark.value, ast.Name)
        and mark.value.id == "pytest"
    )


def _reason_is_codex_proposal(call: ast.Call) -> bool:
    for keyword in call.keywords:
        if keyword.arg == "reason" and isinstance(keyword.value, ast.Constant):
            return str(keyword.value.value).startswith(XFAIL_PROPOSAL_PREFIX)
    return False


def classify(
    *,
    round_number: int,
    cap: int,
    failures: list[TestId],
    added: set[TestId],
    repo: Path,
    pytest_status: int = 0,
    before_sha: str | None = None,
    junit_read: bool = True,
    junit_problem: str | None = None,
) -> Verdict:
    verdict = Verdict(round=round_number, cap=cap)
    for test in failures:
        if test not in added and not is_proposal(repo, test, before_sha):
            verdict.foreign.append(test)
        elif round_number > cap or is_proposal(repo, test, before_sha):
            verdict.advisory.append(test)
        else:
            verdict.blocking.append(test)
    verdict.pipeline_error = pipeline_error(pytest_status, bool(failures), junit_read)
    if verdict.pipeline_error is None:
        verdict.pipeline_error = junit_problem
    return verdict


#: timeout(1) stopped the suite at its budget (#854): 124 after TERM, 137 after KILL.
BUDGET_STATUSES = (124, 137)

#: Under pytest-xdist a collection error and a dead worker exit 1, not 2, and land
#: in the junit as an <error> testcase (pytest 9.0.3, xdist 3.8.0). Neither is a
#: test verdict: serially the first exits 2 and the second writes no report.
_XDIST_COLLECTION = "collection failure"
_XDIST_CRASH = re.compile(r"worker '[^']+' crashed")


#: Wall-clock budget for each rerun of the foreign failures (#1273).
#: Reruns per side. A test is induced only when every author-tree run fails it
#: and every clean run passes it. A flake with per-run failure rate p is induced
#: with probability p**5 * (1 - p)**3, at most 0.6 % (p = 5/8), never zero.
AUTHOR_RERUNS = 5
CLEAN_RERUNS = 3
#: Per run; 8 runs at most, and never beside the advisory recheck (a discard
#: leaves no advisory test to recheck).
CLEAN_BUDGET_SECONDS = 240


def induced_failures(repo: Path, before_sha: str, tests: list[TestId]) -> set[TestId]:
    """Those of ``tests`` the author's patch itself breaks (#1273).

    Each side is rerun serially, selecting only ``tests``, so the runs are like
    for like. A test counts only when it fails every one of :data:`AUTHOR_RERUNS`
    runs on the author's tree AND runs and passes every one of
    :data:`CLEAN_RERUNS` runs on ``before_sha`` without the patch. Any other
    test stays the head's: one that passes any author-tree run (order- or
    xdist-dependent, most flakes), one skipped or failing on the clean head, and
    one with no test verdict from any run. Sampling reduces the chance that a
    flaky head failure is induced; it cannot rule it out.
    """
    patched = _reruns(repo, tests, AUTHOR_RERUNS)
    if patched is None or not patched[0]:
        return set()
    clean = _rerun_on(repo, before_sha, sorted(patched[0], key=lambda t: t.node))
    return set() if clean is None else patched[0] & clean[1]


def _reruns(tree: Path, tests: list[TestId], times: int) -> tuple[set[TestId], set[TestId]] | None:
    """(failed every time, passed every time) over ``times`` serial runs in ``tree``."""
    failed: set[TestId] = set(tests)
    passed: set[TestId] = set(tests)
    for _ in range(times):
        run = _rerun(tree, tests)
        if run is None:
            return None
        failed, passed = failed & run[0], passed & run[1]
    return failed, passed


def settle(verdict: Verdict, induced: set[TestId]) -> Verdict:
    """Move the foreign failures the author's patch caused off the head (#1273)."""
    verdict.author_induced = [t for t in verdict.foreign if t in induced]
    verdict.foreign = [t for t in verdict.foreign if t not in induced]
    return verdict


def _rerun_on(repo: Path, sha: str, tests: list[TestId]) -> tuple[set[TestId], set[TestId]] | None:
    """:func:`_rerun` on ``sha``, checked out in a temporary worktree."""
    with tempfile.TemporaryDirectory() as scratch:
        tree = Path(scratch) / "clean"
        if _git_quiet(repo, "worktree", "add", "--detach", "--quiet", str(tree), sha):
            return None
        try:
            return _reruns(tree, tests, CLEAN_RERUNS)
        finally:
            _git_quiet(repo, "worktree", "remove", "--force", str(tree))


def _rerun(tree: Path, tests: list[TestId]) -> tuple[set[TestId], set[TestId]] | None:
    """(failed, passed) among ``tests`` run serially in ``tree``; None with no test verdict."""
    with tempfile.TemporaryDirectory() as scratch:
        junit = Path(scratch) / "rerun.xml"
        status = _pytest_clean(tree, junit, [t.node for t in tests])
        try:
            if status not in (0, 1) or not junit.is_file() or junit_problem(junit):
                return None
            failed = set(failed_tests(junit)) & set(tests)
            passed = _passed_tests(junit) & set(tests)
        except ET.ParseError:
            return None
    return None if status == 1 and not failed else (failed, passed)


def _passed_tests(junit_path: Path) -> set[TestId]:
    """Tests every case of which ran and passed: a skip or a failure is no pass."""
    root = ET.parse(junit_path).getroot()  # noqa: S314 - pytest-written file on the runner
    seen: set[TestId] = set()
    for case in root.iter("testcase"):
        if case.find("skipped") is None:
            seen.add(_case_id(case))
    not_passed = set(failed_tests(junit_path)) | {
        _case_id(case) for case in root.iter("testcase") if case.find("skipped") is not None
    }
    return seen - not_passed


def _git_quiet(repo: Path, *args: str) -> int:
    # A hook exports GIT_DIR; inherited, it would aim these at the caller's repository.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # Fixed git subcommands; the only variable parts are a temp path and a sha.
    done = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=repo,
        env=env,
        capture_output=True,
        check=False,
    )
    return done.returncode


def _pytest_clean(tree: Path, junit: Path, nodes: list[str]) -> int:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tree / "src"), str(tree)])}
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    try:
        # No shell; the node ids come from pytest's own junit on this runner.
        done = subprocess.run(  # noqa: S603
            [*command, f"--junitxml={junit}", *nodes],
            cwd=tree,
            env=env,
            capture_output=True,
            check=False,
            timeout=CLEAN_BUDGET_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return -1
    return done.returncode


def junit_problem(junit_path: Path) -> str | None:
    """Why this junit report is no test verdict despite a pytest exit of 1."""
    root = ET.parse(junit_path).getroot()  # noqa: S314 - pytest-written file on the runner
    for case in root.iter("testcase"):
        error = case.find("error")
        if error is None:
            continue
        message = error.get("message", "")
        if message == _XDIST_COLLECTION or not case.get("classname"):
            return f"a collection error in {case.get('name', '?')} — the suite did not run"
        if _XDIST_CRASH.search(message) or _XDIST_CRASH.search(error.text or ""):
            return f"an xdist worker crashed in {case.get('name', '?')} — not a test verdict"
    return None


def pipeline_error(pytest_status: int, failed: bool, junit_read: bool) -> str | None:
    """Why this run is no test verdict at all, or None when it is one.

    pytest: 0 all passed, 1 tests failed, anything else is not a test verdict —
    2 interrupted, 3 internal error, 4 usage error, 5 nothing collected. A
    partial junit from an interrupted run is exactly what must not be read as
    "here are all the failures", and no report at all is not "nothing failed".
    """
    if pytest_status in BUDGET_STATUSES:
        return (
            f"the unit suite was stopped (status {pytest_status}: 124 is its wall-clock budget, "
            "#854; 137 a kill, after the budget or out of memory) — a partial junit is not "
            "a test verdict"
        )
    if pytest_status not in (0, 1):
        return (
            f"pytest exited {pytest_status}: interrupted, internal error, usage error or "
            "nothing collected — a partial junit is not a test verdict"
        )
    if not junit_read:
        return f"pytest exited {pytest_status} but wrote no junit report — not a test verdict"
    if pytest_status == 1 and not failed:
        return (
            "pytest exited 1 with no parsable failures — an absent or incomplete junit "
            "report; not a test verdict"
        )
    return None


def mark_xfail(repo: Path, test: TestId, reason: str) -> None:
    """Insert a strict xfail above the function, before its own decorators.

    Text insertion at a known line rather than an AST rewrite: the file must
    stay byte-for-byte the author's except for one added line, so review sees
    exactly what the pipeline did.
    """
    path = repo / test.file
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    node = _find_function(tree, test.name)
    if node is None:
        raise LookupError(f"{test.node} not found for xfail marking")
    first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
    indent = re.match(r"\s*", lines[first - 1]).group(0)  # type: ignore[union-attr]
    lines.insert(first - 1, f'{indent}@pytest.mark.xfail(strict=True, reason="{reason}")\n')
    text = "".join(lines)
    if not re.search(r"^import pytest$", text, re.M):
        text = _add_pytest_import(text)
    path.write_text(text, encoding="utf-8")


def _add_pytest_import(text: str) -> str:
    """Place ``import pytest`` after ``from __future__`` and the docstring."""
    lines = text.splitlines(keepends=True)
    insert_at = 0
    tree = ast.parse(text)
    if (
        tree.body
        and isinstance(tree.body[0], ast.Expr)
        and isinstance(getattr(tree.body[0], "value", None), ast.Constant)
    ):
        insert_at = tree.body[0].end_lineno or 0
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            insert_at = max(insert_at, node.end_lineno or 0)
    lines.insert(insert_at, "\nimport pytest\n" if insert_at else "import pytest\n")
    return "".join(lines)


def render_comment(verdict: Verdict, run_url: str) -> str:
    if verdict.pipeline_error:
        return _render_pipeline_error(verdict, run_url)
    lines: list[str] = []
    if verdict.blocks:
        lines.append(
            f"codex-tests BLOCKED (round {verdict.round} of {verdict.cap} blocking rounds)."
        )
        if verdict.foreign:
            lines.append("")
            lines.append("Pre-existing tests broken by this head — a regression, never advisory:")
            lines.extend(f"- `{t.node}`" for t in verdict.foreign)
            lines.extend(_flake_hint())
        if verdict.blocking:
            lines.append("")
            lines.append(f"{BLOCKED_PHRASE}:")
            lines.extend(f"- `{t.node}`" for t in verdict.blocking)
        lines.extend(_induced_lines(verdict))
    elif verdict.discard:
        lines.extend(_discarded_lines(verdict))
    else:
        lines.append(
            f"codex-tests ADVISORY (round {verdict.round}; blocking cap {verdict.cap} "
            f"{'reached' if verdict.round > verdict.cap else 'not reached'})."
        )
        lines.append("")
        lines.append(
            "The author's failing tests are stricter-contract proposals, not violations "
            "of the PR's stated contract. Each is committed as `xfail(strict=True)`: "
            "implement it and the marker turns into a failure that says to remove it, "
            "or delete it. Owner's call (#248)."
        )
        lines.extend(f"- `{t.node}`" for t in verdict.advisory)
    if verdict.advisory and verdict.blocks:
        lines.append("")
        lines.append(
            "Also advisory this round (committed as strict xfail once the blockers clear):"
        )
        lines.extend(f"- `{t.node}`" for t in verdict.advisory)
    lines.append("")
    lines.append(f"Run: {run_url}")
    return "\n".join(lines) + "\n"


def _flake_hint() -> list[str]:
    """How to retest a suspected flake: the verdict job alone re-reads the shards' junit."""
    return [
        "",
        "Suspect a known flake? Re-run the shard job that ran the test "
        "(`gh run rerun --job <shard job id>`, which also re-runs this verdict). "
        "Re-running only this job reads the same shard junit again and tests nothing (#1292).",
    ]


def _induced_lines(verdict: Verdict) -> list[str]:
    if not verdict.author_induced:
        return []
    return [
        "",
        "Pre-existing tests that pass on the clean head and fail only with the author's patch "
        "— the author's, not this head's (#1273); the patch is not pushed:",
        *(f"- `{t.node}`" for t in verdict.author_induced),
    ]


def _discarded_lines(verdict: Verdict) -> list[str]:
    """No phrase the round counter reads: the head is not blamed for the author's patch."""
    return [
        f"codex-tests: the author's patch was discarded (round {verdict.round}; "
        "not a blocking round).",
        *_induced_lines(verdict),
        "",
        "Nothing was pushed and the head is unchanged. The author's own tests found no "
        "defect in the implementation; the whole suite on this head is the required "
        "matrix's. Author file names that make a test repository-wide are listed in "
        "`.github/codex/pr-tests.md`.",
        *(
            ["", "Advisory proposals in the discarded patch (not committed):"]
            if verdict.advisory
            else []
        ),
        *(f"- `{t.node}`" for t in verdict.advisory),
    ]


def _render_pipeline_error(verdict: Verdict, run_url: str) -> str:
    """No test verdict: say so, and never write the phrase the round counter reads."""
    lines = [
        f"codex-tests PIPELINE ERROR — no test verdict (round {verdict.round}; "
        "not counted as a blocking round).",
        "",
        f"{verdict.pipeline_error}.",
    ]
    seen = verdict.foreign + verdict.blocking + verdict.advisory
    if seen:
        lines += ["", "Failures reported before the run ended (not a verdict):"]
        lines += [f"- `{t.node}`" for t in seen]
    lines += ["", f"Run: {run_url}"]
    return "\n".join(lines) + "\n"


def _verdict(args: argparse.Namespace) -> Verdict:
    """The verdict, with every foreign failure re-run with and without the patch (#1273)."""
    sticky = args.sticky_body.read_text(encoding="utf-8") if args.sticky_body.is_file() else ""
    read = args.junit.is_file()
    verdict = classify(
        round_number=count_blocking_rounds(sticky) + 1,
        cap=args.cap,
        failures=failed_tests(args.junit) if read else [],
        added=authored_tests(args.repo, args.before_sha),
        repo=args.repo,
        pytest_status=args.pytest_status,
        before_sha=args.before_sha,
        junit_read=read,
        junit_problem=junit_problem(args.junit) if read else None,
    )
    if not verdict.foreign or verdict.pipeline_error:
        return verdict
    return settle(verdict, induced_failures(args.repo, args.before_sha, verdict.foreign))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--before-sha", required=True, help="head before the author ran")
    parser.add_argument("--junit", type=Path, required=True)
    parser.add_argument("--sticky-body", type=Path, required=True, help="pipeline sticky comment")
    parser.add_argument("--cap", type=int, default=3, help="blocking rounds before advisory")
    parser.add_argument(
        "--pytest-status", type=int, default=0, help="exit status of the pytest run"
    )
    parser.add_argument("--run-url", default="")
    parser.add_argument("--verdict", type=Path, required=True, help="write verdict JSON here")
    parser.add_argument("--comment", type=Path, required=True, help="write comment markdown here")
    parser.add_argument("--apply", action="store_true", help="mark advisory tests xfail in place")
    args = parser.parse_args(argv)

    # The author's NEW files are untracked and `git diff --name-only` would miss
    # them — intent-to-add makes them visible without staging content (the same
    # trick the workflow's preserve steps use; the push step's `git add -A`
    # supersedes it).
    subprocess.run(["git", "add", "-N", "tests/"], cwd=args.repo, check=True)  # noqa: S607
    verdict = _verdict(args)
    if args.apply and not verdict.blocks and not verdict.discard:
        for test in verdict.advisory:
            mark_xfail(
                args.repo,
                test,
                f"codex proposal, round {verdict.round} — owner decision, see #248",
            )
    args.verdict.write_text(json.dumps(verdict.as_json(), indent=2) + "\n", encoding="utf-8")
    args.comment.write_text(render_comment(verdict, args.run_url), encoding="utf-8")
    print(json.dumps(verdict.as_json()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
