"""What the operator learns when the law went out without its vectors.

A purchase that is refused no longer turns the night red, so two things must
hold instead: the workflow files an issue, and the issue carries nothing the
paid service said in its own words.
"""

import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

import lovspor.sync.orchestrator as orchestrator_module
from lovspor.cli import app
from lovspor.sync.orchestrator import SyncReport, run_sync
from lovspor.sync.vector_supply import WaitingVectors
from tests.unit.test_cli import _drift_env
from tests.unit.test_sync_change_guard_before_backfill import _live_migrations
from tests.unit.test_sync_failure_alert import _GH_STUB, _job, _step
from tests.unit.test_sync_text_without_vectors import _docs, _FailingEmbedder, _published

runner = CliRunner()

_NOTICE = "File an issue on documents waiting for vectors"


def _report(waiting: WaitingVectors) -> SyncReport:
    return SyncReport(
        new_count=0, changed_count=1, removed_count=0, unchanged_count=1, waiting_vectors=waiting
    )


# --- the command ------------------------------------------------------------


def test_the_command_succeeds_and_hands_the_workflow_what_waits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gh_output, gh_summary = _drift_env(monkeypatch, tmp_path)
    canned = _report(WaitingVectors(documents=57, reason="MassReembedError: 57 changed"))
    monkeypatch.setattr("lovspor.cli.run_sync", lambda *_a, **_k: canned)

    result = runner.invoke(app, ["sync"])

    assert result.exit_code == 0
    assert gh_output.read_text(encoding="utf-8") == (
        "waiting_vectors<<__EOF__\n57\n__EOF__\n"
        "waiting_vectors_reason<<__EOF__\nMassReembedError: 57 changed\n__EOF__\n"
    )
    assert "57 current document(s) have no vectors" in result.output
    assert "waiting for vectors" in gh_summary.read_text(encoding="utf-8")


def test_a_run_that_lacks_nothing_says_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gh_output, _summary = _drift_env(monkeypatch, tmp_path)
    monkeypatch.setattr("lovspor.cli.run_sync", lambda *_a, **_k: _report(WaitingVectors()))

    result = runner.invoke(app, ["sync"])

    assert result.exit_code == 0
    assert "vectors" not in result.output
    assert not gh_output.exists()


def test_the_services_own_words_stay_out_of_the_public_issue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OpenAI quotes the key it refuses, partly masked, in the body of a 401."""
    refused = httpx.HTTPStatusError(
        "Client error\nAPI said: Incorrect API key provided: sk-abcd****wxyz",
        request=httpx.Request("POST", "https://api.example/v1/embeddings"),
        response=httpx.Response(401),
    )
    settings = _published(tmp_path)
    _live_migrations(monkeypatch, _docs({0}), _FailingEmbedder(answers=0, failure=refused))

    report = run_sync(settings)

    assert report.waiting_vectors == WaitingVectors(
        documents=1, reason="HTTPStatusError: the embedding service answered 401."
    )


def test_a_lost_key_is_reported_and_a_corpus_without_vectors_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#344: production ran keyless for weeks and nothing said so."""
    settings = _published(tmp_path)
    monkeypatch.setattr(orchestrator_module, "_load_embedder", lambda _settings: None)
    docs = {doc.doc_id: doc for doc in _docs({0})}
    monkeypatch.setattr(orchestrator_module, "_collect_upstream", lambda *_args: (docs, ()))

    lost = run_sync(settings).waiting_vectors

    assert lost == WaitingVectors(documents=1, reason="no embedding provider is configured")
    never = settings.model_copy(update={"lovverk_repo_path": tmp_path / "keyless"})
    subprocess.run(["git", "init", "-q", str(never.lovverk_repo_path)], check=True)
    for name in ("user.name", "user.email"):
        subprocess.run(
            ["git", "config", name, "t@example.com"], cwd=never.lovverk_repo_path, check=True
        )
    assert run_sync(never).waiting_vectors == WaitingVectors()


# --- the workflow -----------------------------------------------------------


def _run_step(
    tmp_path: Path, name: str, env: dict[str, str], uv: str = _GH_STUB
) -> list[list[str]]:
    """The step's own shell, against stubs that record how `gh` and `uv` were called."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # `timeout` is on the runner and not on every Mac; here it lets its command run.
    timeout = '#!/bin/sh\nshift\nexec "$@"\n'
    for tool, script in {"gh": _GH_STUB, "uv": uv, "timeout": timeout}.items():
        stub = bin_dir / tool
        stub.write_text(script)
        stub.chmod(0o755)
    result = subprocess.run(
        ["bash", "-e", "-c", _step(name)["run"]],
        cwd=tmp_path,
        env={
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "GH_STUB_STATE": str(tmp_path),
            "GITHUB_REPOSITORY": "o/r",
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()]


@pytest.mark.parametrize(("existing", "verb"), [("", "create"), ("88\n", "comment")])
def test_the_workflow_files_one_issue_and_adds_to_it(
    tmp_path: Path, existing: str, verb: str
) -> None:
    (tmp_path / "existing").write_text(existing)

    calls = _run_step(
        tmp_path,
        _NOTICE,
        {
            "WAITING": "80",
            "REASON": "MassReembedError: $(touch pwned) `x`",
            "RUN_URL": "https://r/7",
        },
    )

    assert calls[-1][:2] == ["issue", verb]
    body = (tmp_path / "waiting-vectors.md").read_text(encoding="utf-8")
    assert "Current documents without vectors of their current text: 80" in body
    assert "> MassReembedError: $(touch pwned) `x`" in body
    assert not (tmp_path / "pwned").exists()


def test_the_issue_is_filed_after_the_push_and_only_when_something_waits() -> None:
    names = [step.get("name") for step in _job()["steps"]]

    assert names.index("Push corpus changes if any") < names.index(_NOTICE)
    step = _step(_NOTICE)
    assert step["if"] == "steps.sync.outputs.waiting_vectors_reason != ''"
    assert step["env"]["REASON"] == "${{ steps.sync.outputs.waiting_vectors_reason }}"
