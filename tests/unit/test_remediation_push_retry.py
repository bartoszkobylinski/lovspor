"""The mutation-remediation push retries a GitHub server error (#805).

`git push` ran once in the remediation push step: a superseded head
was benign, and anything else, a transient 5xx included, failed the job and lost
a green remediation round, the #782 class that `push_with_retry.sh` fixed for
codex-tests. The push block of the step runs here as written, against a `git`
stub that plays back one scripted answer per call. Since #1254 the step is
`Push the verified commit` in `remediate-push`: it pushes the verified commit
id from the job's own clone in `subject/`, with the helpers beside it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]

_ROOT = Path(__file__).parents[2]
_HEAD = "a" * 40
_OTHER = "b" * 40
_COMMIT = "c" * 40
_REFSPEC = f"{_COMMIT}:refs/heads/feat/x"
_GIT_STUB = """#!/usr/bin/env python3
import json, os, pathlib, sys
state = pathlib.Path(os.environ["GIT_STUB_STATE"])
answers = json.loads((state / "answers.json").read_text())
calls = state / "calls.jsonl"
done = sum(1 for _ in calls.open()) if calls.exists() else 0
with calls.open("a") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\\n")
code, out, err = answers[min(done, len(answers) - 1)]
sys.stdout.write(out)
sys.stderr.write(err)
sys.exit(code)
"""
_OK = (0, "", "To https://github.com/o/r\n")
_SERVER_502 = (1, "", "error: RPC failed; HTTP 502 curl 22 The requested URL returned error: 502\n")
_REJECTED = (1, "", " ! [rejected]        HEAD -> feat/x (fetch first)\n")


def _push_block() -> str:
    workflow = yaml.safe_load(
        (_ROOT / ".github" / "workflows" / "mutation-remediation.yml").read_text()
    )
    step = next(
        step
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if step.get("name") == "Push the verified commit"
    )
    run = step["run"]
    return run[run.index("# Issue #67") : run.index("# Progress, not an escalation")]


def _workdir(tmp_path: Path, *, real_script: bool = True) -> Path:
    """The push job's workspace: the helpers, and the clone in `subject/`."""
    work = tmp_path / "work"
    (work / "subject").mkdir(parents=True)
    if real_script:
        ci = work / "scripts" / "ci"
        ci.mkdir(parents=True)
        shutil.copy2(_ROOT / "scripts" / "ci" / "push_with_retry.sh", ci / "push_with_retry.sh")
    return work


def _run(
    tmp_path: Path, answers: list[tuple[int, str, str]], *, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    cwd = cwd if cwd is not None else _workdir(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    git = bin_dir / "git"
    git.write_text(_GIT_STUB)
    git.chmod(0o755)
    (tmp_path / "answers.json").write_text(json.dumps(answers))
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "GIT_STUB_STATE": str(tmp_path),
        "HEAD_BRANCH": "feat/x",
        "HEAD_SHA": _HEAD,
        "COMMIT_SHA": _COMMIT,
        "PUSH_RETRY_DELAY_SECONDS": "0",
    }
    return subprocess.run(
        ["bash", "-e", "-c", _push_block()],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _pushes(tmp_path: Path) -> list[list[str]]:
    calls = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()]
    return [call for call in calls if call[0] == "push"]


def test_a_server_error_on_the_remediation_push_is_retried(tmp_path: Path) -> None:
    result = _run(tmp_path, [_SERVER_502, _OK])

    assert result.returncode == 0, result.stderr
    assert _pushes(tmp_path) == [["push", "origin", _REFSPEC]] * 2


def test_a_superseded_head_is_still_abandoned_quietly(tmp_path: Path) -> None:
    result = _run(tmp_path, [_REJECTED, (0, "", ""), (0, f"{_OTHER}\n", "")])

    assert result.returncode == 0, result.stderr
    assert "abandoning superseded result" in result.stdout
    assert len(_pushes(tmp_path)) == 1


def test_a_rejection_on_the_same_head_still_fails_the_job(tmp_path: Path) -> None:
    result = _run(tmp_path, [_REJECTED, (0, "", ""), (0, f"{_HEAD}\n", "")])

    assert result.returncode == 1
    assert len(_pushes(tmp_path)) == 1


def test_server_errors_on_every_attempt_fail_the_job(tmp_path: Path) -> None:
    result = _run(
        tmp_path, [_SERVER_502, _SERVER_502, _SERVER_502, (0, "", ""), (0, f"{_HEAD}\n", "")]
    )

    assert result.returncode == 1
    assert len(_pushes(tmp_path)) == 3


@pytest.mark.parametrize("script_present", [False, True], ids=["missing", "not-executable"])
@pytest.mark.parametrize("outcome", ["success", "same-head", "superseded"])
def test_without_an_executable_retry_script_pushes_once(
    tmp_path: Path, script_present: bool, outcome: str
) -> None:
    """The workflow promises a one-push fallback for older heads (#381)."""
    work = _workdir(tmp_path, real_script=False)
    if script_present:
        script = work / "scripts" / "ci" / "push_with_retry.sh"
        script.parent.mkdir(parents=True)
        script.write_text("#!/bin/sh\nexit 99\n")
        script.chmod(0o644)
    answers = [_OK]
    if outcome != "success":
        remote_head = _OTHER if outcome == "superseded" else _HEAD
        answers = [_SERVER_502, (0, "", ""), (0, f"{remote_head}\n", "")]

    result = _run(tmp_path, answers, cwd=work)

    assert result.returncode == (1 if outcome == "same-head" else 0), result.stderr
    calls = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()]
    expected = [["push", "origin", _REFSPEC]]
    if outcome != "success":
        expected += [["fetch", "-q", "origin", "feat/x"], ["rev-parse", "FETCH_HEAD"]]
    assert calls == expected
    assert ("abandoning superseded result" in result.stdout) == (outcome == "superseded")
