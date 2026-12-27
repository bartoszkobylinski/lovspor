"""Security invariants of the nightly sync workflow.

`.github/workflows/sync.yml` is the only place in this project where a secret
meets the network: it holds `LOVVERK_DEPLOY_KEY` (write access to the corpus
repo) and `OPENAI_API_KEY`, and pushes to github.com over SSH. How that job
decides to trust github.com, and what it installs alongside those secrets, are
security properties of the pipeline rather than formatting details — so they are
pinned here, where a regression shows up as a failing test instead of a silently
weaker nightly run.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]

_WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "sync.yml"

# GitHub's published ed25519 host key, fingerprint
# SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU. Authoritative sources:
# https://api.github.com/meta (`.ssh_keys`, `.ssh_key_fingerprints`) and
# https://docs.github.com/en/authentication/keeping-your-account-secure/githubs-ssh-key-fingerprints
GITHUB_ED25519_HOST_KEY = (
    "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
)


def _sync_steps() -> list[dict[str, Any]]:
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = workflow["jobs"]["sync"]["steps"]
    return steps


def _shell_lines() -> str:
    """Every line the sync job actually executes.

    Parsing as YAML drops the workflow's comments, and shell comments are dropped
    too. That matters: the SSH step's comment names `ssh-keyscan` to explain why
    it is *not* used, and a host key that appeared only inside a comment would
    satisfy a naive substring check over the raw file while trusting nothing.
    """
    lines = [
        line
        for step in _sync_steps()
        for line in str(step.get("run", "")).splitlines()
        if not line.lstrip().startswith("#")
    ]
    return "\n".join(lines)


def test_sync_workflow_does_not_trust_github_on_first_use() -> None:
    """No `ssh-keyscan` runs: whatever answers at scan time gets trusted blindly.

    A host key harvested at run time is not a check — it is whatever the network
    handed back. In a job holding a write-capable deploy key, an impostor
    github.com could serve a tampered `lovverk` clone (whose diff a later honest
    run would push to the real repo) or blackhole the push entirely.
    """
    assert "ssh-keyscan" not in _shell_lines()


def test_sync_workflow_pins_githubs_published_host_key() -> None:
    """The key is written to known_hosts, so a mismatch fails closed.

    If GitHub ever rotates the ed25519 key, the clone breaks loudly rather than
    silently trusting the replacement — which is the whole point of pinning.
    Re-pin from https://api.github.com/meta when that happens.
    """
    assert GITHUB_ED25519_HOST_KEY in _shell_lines()


def test_sync_workflow_never_auto_accepts_an_unknown_host_key() -> None:
    """Belt to the pin's braces.

    `StrictHostKeyChecking yes` means that if the pinned entry is ever lost, ssh
    aborts instead of falling back to accepting an unknown key.
    """
    assert "StrictHostKeyChecking yes" in _shell_lines()


def test_sync_job_installs_runtime_dependencies_only() -> None:
    """`--no-dev` has to be on *every* uv command, not just `uv sync`.

    `uv run` re-syncs the environment before executing and re-installs the dev
    group by default — so `uv sync --frozen --no-dev` followed by a bare
    `uv run lovspor sync` puts mutmut, ruff, pytest and pre-commit right back
    (verified: 44 packages, then 76 again). This job holds two live secrets; the
    dev toolchain has no business being installed next to them, and the no-op
    version of this fix is easy to reintroduce without noticing.
    """
    uv_commands = [
        line.strip()
        for line in _shell_lines().splitlines()
        if line.strip().startswith(("uv sync", "uv run"))
    ]

    assert uv_commands, "expected the sync job to invoke uv"
    assert all("--no-dev" in cmd for cmd in uv_commands), uv_commands


def test_host_key_freshness_check_can_never_block_the_sync() -> None:
    """The rotation warning is diagnostics, not a gate.

    The pin itself is what enforces trust. If api.github.com were unreachable and
    this check were allowed to fail the job, a transient network blip at the
    wrong moment would take the nightly corpus sync offline for a reason that has
    nothing to do with the corpus.
    """
    check = next(s for s in _sync_steps() if str(s.get("name", "")).startswith("Warn if GitHub"))

    assert check["continue-on-error"] is True, check


# ------------------------------------------------------------------ freshness check
#
# The tests below execute the freshness check's real shell — the script lifted
# straight out of sync.yml — against a fake $HOME and a stubbed `curl`. Asserting
# that the step merely *exists*, or that it sets continue-on-error, says nothing
# about whether it can actually tell a rotated key from a current one.

_RSA_KEY = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQCj7ndNxQowgcQnjshcLrqPEiiphnt+VTTvDP6"
_STALE_ED25519 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMrqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"


def _freshness_script() -> str:
    step = next(s for s in _sync_steps() if str(s.get("name", "")).startswith("Warn if GitHub"))
    return str(step["run"])


def _run_freshness_check(
    tmp_path: Path,
    known_hosts: str,
    published: list[str] | None,
) -> subprocess.CompletedProcess[str]:
    """Run the step's own script. `published=None` simulates an unreachable endpoint."""
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "known_hosts").write_text(known_hosts, encoding="utf-8")

    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    curl = stub_bin / "curl"
    if published is None:
        curl.write_text("#!/bin/sh\nexit 6\n", encoding="utf-8")  # could not resolve host
    else:
        body = json.dumps({"ssh_keys": published})
        curl.write_text(f"#!/bin/sh\ncat <<'JSON'\n{body}\nJSON\n", encoding="utf-8")
    curl.chmod(0o755)

    env = {**os.environ, "HOME": str(home), "PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(
        ["bash", "-c", _freshness_script()],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


pytestmark = pytest.mark.skipif(
    shutil.which("jq") is None or shutil.which("bash") is None,
    reason="the freshness check is shell; it needs bash and jq to execute",
)


def test_freshness_check_is_quiet_while_the_pin_is_still_published(tmp_path: Path) -> None:
    result = _run_freshness_check(
        tmp_path,
        known_hosts=f"{GITHUB_ED25519_HOST_KEY}\n",
        published=[GITHUB_ED25519_HOST_KEY.split(" ", 1)[1]],
    )

    assert "still in GitHub's published list" in result.stdout
    assert "::error::" not in result.stdout
    assert result.returncode == 0


def test_freshness_check_reports_a_rotation_when_the_pin_is_no_longer_published(
    tmp_path: Path,
) -> None:
    result = _run_freshness_check(
        tmp_path,
        known_hosts=f"{GITHUB_ED25519_HOST_KEY}\n",
        published=[_RSA_KEY],  # our ed25519 key is gone from the published list
    )

    assert "::error::" in result.stdout
    assert "rotated" in result.stdout
    assert result.returncode == 0


def test_freshness_check_still_sees_a_rotation_when_other_published_keys_are_present(
    tmp_path: Path,
) -> None:
    """The regression this check nearly shipped with.

    `grep -F` treats a multi-line pattern as alternatives. Comparing the whole of
    known_hosts against the published list therefore matched whenever *any* entry
    was published — so a stale ed25519 pin sitting next to GitHub's still-current
    RSA key reported "still published", going silent on precisely the rotation it
    exists to catch. The pinned key must be extracted on its own.
    """
    result = _run_freshness_check(
        tmp_path,
        known_hosts=f"github.com {_STALE_ED25519}\ngithub.com {_RSA_KEY}\n",
        published=[_RSA_KEY],  # RSA still published; our pinned ed25519 is not
    )

    assert "::error::" in result.stdout, result.stdout
    assert "still in GitHub's published list" not in result.stdout
    assert result.returncode == 0


def test_freshness_check_ignores_unrelated_hosts_in_known_hosts(tmp_path: Path) -> None:
    result = _run_freshness_check(
        tmp_path,
        known_hosts=f"gitlab.com {_STALE_ED25519}\n{GITHUB_ED25519_HOST_KEY}\n",
        published=[GITHUB_ED25519_HOST_KEY.split(" ", 1)[1]],
    )

    assert "still in GitHub's published list" in result.stdout, result.stdout
    assert result.returncode == 0


def test_freshness_check_warns_and_continues_when_the_endpoint_is_unreachable(
    tmp_path: Path,
) -> None:
    """A network blip is not a drift signal, and must never stop the corpus sync."""
    result = _run_freshness_check(
        tmp_path,
        known_hosts=f"{GITHUB_ED25519_HOST_KEY}\n",
        published=None,
    )

    assert "::warning::" in result.stdout
    assert "::error::" not in result.stdout
    assert result.returncode == 0


# ------------------------------------------------------------------ repair step
#
# `repair-embeddings` rewrites the corpus manifest and makes the sync spend
# OpenAI budget on documents the change detector considers current. That is
# correct on demand and wrong on a timer, so the guard rails are pinned here
# alongside the other properties of the job that holds the secrets.


def _repair_step() -> dict[str, Any]:
    return next(s for s in _sync_steps() if "repair-embeddings" in str(s.get("run", "")))


def _unwrapped_condition() -> str:
    """The repair step's ``if:`` with GitHub's optional ``${{ }}`` removed.

    ``if:`` evaluates its value as an expression with or without the braces, so
    ``inputs.repair_embeddings`` and ``${{ inputs.repair_embeddings }}`` are the
    same condition. Normalizing here keeps the assertion about what the
    expression MEANS instead of how it is spelled.

    Deliberately stops there. Other spellings are equally valid and equally
    safe — ``${{ (inputs.repair_embeddings) }}``,
    ``inputs['repair_embeddings']`` — and recognizing them all ends in an
    expression evaluator living inside a test. The line is drawn at the two
    forms anyone actually writes; widening this function is the right response
    to a workflow that fails the assertion while being safe, and is preferable
    to relaxing the assertion itself.
    """
    condition = str(_repair_step()["if"]).strip()
    if condition.startswith("${{") and condition.endswith("}}"):
        condition = condition[3:-2].strip()
    return condition


def test_the_repair_step_is_opt_in_and_never_fires_on_the_schedule() -> None:
    """Without the condition, every nightly run would re-flag and re-embed.

    Pinned as the whole expression rather than as a substring, because the
    ``inputs`` context is EMPTY on a scheduled event: a missing property reads
    as the empty string, so a bare dereference is falsy there, while a
    condition that merely mentions the input need not be.
    ``inputs.repair_embeddings != 'false'`` contains the same text and fires on
    every schedule, because '' != 'false'. A substring check calls that safe.

    Both spellings of the bare dereference are accepted — see
    ``_unwrapped_condition``. Being stricter than GitHub is its own defect: a
    test that rejects a correct workflow sends the next maintainer to "fix" a
    file that was never broken.
    """
    condition = _unwrapped_condition()

    assert condition == "inputs.repair_embeddings", (
        "the condition must dereference the input and nothing more (with or "
        "without ${{ }}); anything compound has to be re-checked against an "
        "EMPTY inputs context, which is what a scheduled run supplies. If your "
        "condition IS a plain dereference in a spelling _unwrapped_condition "
        f"does not know, widen that helper rather than this assertion "
        f"(got: {condition!r})"
    )


def test_the_repair_input_defaults_to_off() -> None:
    """A manual re-run after a transient upstream failure — the documented
    reason `workflow_dispatch` exists here — must not silently re-embed."""
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    # PyYAML resolves the bare `on:` key to the boolean True.
    triggers = workflow.get("on", workflow.get(True))
    repair = triggers["workflow_dispatch"]["inputs"]["repair_embeddings"]

    assert repair["default"] is False
    assert repair["type"] == "boolean"


def test_the_repair_step_is_not_handed_the_openai_key() -> None:
    """It reads Markdown and writes the manifest; it never calls OpenAI. The
    re-embed happens in the sync step, which already holds the key."""
    assert "OPENAI_API_KEY" not in str(_repair_step().get("env", {}))


def test_the_repair_step_runs_before_the_sync_that_rebuilds_the_vectors() -> None:
    """Flagging after the sync would defer every rebuild to the next run."""
    names = [str(s.get("name", "")) for s in _sync_steps()]
    runs = [str(s.get("run", "")) for s in _sync_steps()]
    repair_at = next(i for i, r in enumerate(runs) if "repair-embeddings" in r)
    sync_at = next(i for i, n in enumerate(names) if n == "Run lovspor sync")
    author_at = next(i for i, n in enumerate(names) if n.startswith("Configure git author"))

    # The repair commits to the corpus clone, so the author must be set first.
    assert author_at < repair_at < sync_at, names


# ------------------------------------------------------------------ corpus audit gate
#
# The audit is the only check comparing the manifest against disk — every
# sync-time mechanism compares upstream against the manifest, so drift like a
# tombstoned-but-present file (2026-07-24) is invisible to the sync itself. The
# audit existed eleven days before that damage and caught nothing, because no
# workflow ran it. These tests pin the wiring: the gate must exist, must sit
# between building the corpus and pushing it, and must be able to fail the job.


def _audit_gate_step() -> dict[str, Any]:
    return next(s for s in _sync_steps() if "lovspor audit" in str(s.get("run", "")))


def test_the_corpus_audit_gate_exists_and_audits_the_corpus_clone() -> None:
    """No gate step, no gate: `lovspor audit` was manual-CLI-only when the
    2026-07-24 sync left a tombstoned-but-present file, and nothing ran it."""
    run = str(_audit_gate_step()["run"])

    assert "--corpus-path" in run
    assert "$LOVVERK_PATH" in run


def test_the_audit_gate_runs_after_the_corpus_is_built_and_before_the_push() -> None:
    """Order is the invariant. Before the sync it audits yesterday's corpus;
    after the push it is a report on corruption already published."""
    names = [str(s.get("name", "")) for s in _sync_steps()]
    runs = [str(s.get("run", "")) for s in _sync_steps()]
    audit_at = next(i for i, r in enumerate(runs) if "lovspor audit" in r)
    sync_at = next(i for i, n in enumerate(names) if n == "Run lovspor sync")
    push_at = next(i for i, n in enumerate(names) if n.startswith("Push corpus"))

    assert sync_at < audit_at < push_at, names


def test_the_audit_gate_fails_on_integrity_findings_only() -> None:
    """The 18 pre-existing unparsed_section_heading findings are registered
    follow-up work; `--fail-on all` would turn the gate permanently red, and a
    gate that is always red is one nobody reads. Integrity-only is the default,
    so the step may either omit the flag or spell the default out — anything
    else is a different gate."""
    run = str(_audit_gate_step()["run"])

    assert "--fail-on" not in run or "--fail-on integrity" in run, run


def test_the_audit_gate_is_allowed_to_fail_the_job() -> None:
    """`continue-on-error` here would demote the gate to a report nobody reads
    — the exact failure mode the gate exists to end."""
    assert not _audit_gate_step().get("continue-on-error", False)


# --- The temporal gate epoch (ADR-0012 Amendment 1, #432) ---
#
# The epoch must reach origin before the reconciliation gate can fail: the
# 2026-09-03 run failed its first gate and left nothing behind, so the state it
# built later read as a pre-gate 'unattested'. The final push step cannot carry
# the epoch — a failed gate never reaches it.


def _epoch_step() -> dict[str, Any]:
    return next(s for s in _sync_steps() if "temporal-epoch" in str(s.get("run", "")))


def _notes_fetch_step() -> dict[str, Any]:
    return next(s for s in _sync_steps() if str(s.get("name", "")).startswith("Fetch attestation"))


def test_the_epoch_step_records_the_sync_run_on_the_corpus_clone() -> None:
    run = " ".join(str(_epoch_step()["run"]).split())

    assert 'lovspor temporal-epoch --corpus-path "$LOVVERK_PATH"' in run
    assert 'record-sync-run --sync-run "$GITHUB_RUN_ID"' in run


def test_the_epoch_is_recorded_after_its_inputs_and_before_any_corpus_work() -> None:
    """After the notes fetch (it must see an existing record) and the git
    identity (a notes write is a commit), before every step that changes
    the corpus: the opt-in repair, the sync with its gate, the push."""
    names = [str(s.get("name", "")) for s in _sync_steps()]
    at = names.index(str(_epoch_step()["name"]))
    fetch_at = names.index(str(_notes_fetch_step()["name"]))
    author_at = names.index("Configure git author for sync commits")
    repair_at = names.index(str(_repair_step()["name"]))
    sync_at = names.index("Run lovspor sync")

    assert fetch_at < at and author_at < at, names
    assert at < repair_at < sync_at, names


def test_the_epoch_step_never_blocks_the_sync_and_holds_no_openai_key() -> None:
    step = _epoch_step()

    assert step.get("continue-on-error") is True
    assert "OPENAI_API_KEY" not in str(step.get("env", {}))


def _notes_origin(tmp_path: Path, *, with_epoch: bool) -> Path:
    work = tmp_path / "work"
    work.mkdir()
    for args in (
        ["init", "-b", "main"],
        ["-c", "user.name=T", "-c", "user.email=t@e", "commit", "--allow-empty", "-m", "c"],
        [
            "-c",
            "user.name=T",
            "-c",
            "user.email=t@e",
            "notes",
            "--ref=refs/notes/temporal-attestations",
            "add",
            "-m",
            "[]",
        ],
    ):
        subprocess.run(["git", *args], cwd=work, check=True, capture_output=True)
    if with_epoch:
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=T",
                "-c",
                "user.email=t@e",
                "notes",
                "--ref=refs/notes/temporal-attestations-epoch",
                "add",
                "-m",
                "[]",
            ],
            cwd=work,
            check=True,
            capture_output=True,
        )
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", str(work), str(clone)], check=True, capture_output=True)
    return clone


def _run_notes_fetch(clone: Path) -> subprocess.CompletedProcess[str]:
    script = str(_notes_fetch_step()["run"])
    return subprocess.run(
        ["bash", "-c", script], cwd=clone, capture_output=True, text=True, check=False
    )


def _has_ref(clone: Path, ref: str) -> bool:
    probe = ["git", "rev-parse", "--quiet", "--verify", ref]
    return subprocess.run(probe, cwd=clone, capture_output=True, check=False).returncode == 0


def test_the_notes_fetch_step_carries_the_epoch_ref(tmp_path: Path) -> None:
    """Executed for real against a local origin: the step's own script."""
    clone = _notes_origin(tmp_path, with_epoch=True)

    result = _run_notes_fetch(clone)

    assert result.returncode == 0, result.stderr
    assert _has_ref(clone, "refs/notes/temporal-attestations")
    assert _has_ref(clone, "refs/notes/temporal-attestations-epoch")


def test_the_notes_fetch_step_tolerates_an_origin_without_an_epoch_yet(tmp_path: Path) -> None:
    clone = _notes_origin(tmp_path, with_epoch=False)

    result = _run_notes_fetch(clone)

    assert result.returncode == 0, result.stderr
    assert _has_ref(clone, "refs/notes/temporal-attestations")
    assert not _has_ref(clone, "refs/notes/temporal-attestations-epoch")


def test_the_notes_fetch_step_fails_on_an_unreachable_origin(tmp_path: Path) -> None:
    clone = _notes_origin(tmp_path, with_epoch=True)
    subprocess.run(
        ["git", "remote", "set-url", "origin", str(tmp_path / "gone")],
        cwd=clone,
        check=True,
        capture_output=True,
    )

    assert _run_notes_fetch(clone).returncode != 0


# --- The publication seal (docs/publication-seal.md) ---
#
# The seal key lets whoever holds it publish a corpus head consumers accept.
# It lives only in the `seal` job, on a fresh runner that never runs engine
# code, in the one step that signs. The sync job holds no new secret, checks
# the head it starts from, composes the unsigned tag and pushes exactly as
# before.

_SEAL_SECRET = "secrets.LOVVERK_SEAL_SIGNING_KEY"
_SIGNERS = "--allowed-signers ops/publication-signers"
_PUSH_LINES = [
    "if git rev-parse --verify refs/notes/temporal-attestations >/dev/null 2>&1; then",
    "  git push origin refs/notes/temporal-attestations",
    "fi",
    "if git log origin/main..HEAD --oneline | grep -q .; then",
    '  echo "Commits ahead of origin — pushing..."',
    "  git push origin main",
    "else",
    '  echo "No new commits — nothing to push."',
    "fi",
]
"""The push step's executable lines as they stand on main before the seal."""


def _workflow() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    return loaded


def _seal_job() -> dict[str, Any]:
    job: dict[str, Any] = _workflow()["jobs"]["seal"]
    return job


def _step_named(prefix: str, steps: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    pool = _sync_steps() if steps is None else steps
    return next(s for s in pool if str(s.get("name", "")).startswith(prefix))


def test_the_seal_secret_is_referenced_only_in_the_seal_jobs_signing_step() -> None:
    workflow = _workflow()
    holders = [
        (job_name, str(step.get("name")))
        for job_name, job in workflow["jobs"].items()
        for step in job["steps"]
        if _SEAL_SECRET in json.dumps(step)
    ]
    sign = _step_named("Sign and push publication seal", _seal_job()["steps"])

    assert holders == [("seal", "Sign and push publication seal")], holders
    assert sign["env"]["SEAL_SIGNING_KEY"] == "${{ secrets.LOVVERK_SEAL_SIGNING_KEY }}"
    assert _WORKFLOW.read_text(encoding="utf-8").count(_SEAL_SECRET) == 1


def test_the_sync_job_holds_no_secret_beyond_its_existing_ones() -> None:
    sync = json.dumps(_workflow()["jobs"]["sync"])
    secrets = sorted(set(re.findall(r"secrets\.[A-Z_]+", sync)))

    assert secrets == ["secrets.LOVVERK_DEPLOY_KEY", "secrets.OPENAI_API_KEY"], secrets


def test_every_job_holding_the_lovverk_write_key_runs_in_an_environment() -> None:
    # Environment secrets restricted to main are unreachable from runs on any
    # other branch; a repository secret is not.
    holders = {
        name: job.get("environment")
        for name, job in _workflow()["jobs"].items()
        if "secrets.LOVVERK_DEPLOY_KEY" in json.dumps(job)
    }

    assert holders == {"sync": "lovverk-sync", "seal": "lovverk-seal"}, holders


def test_a_dispatch_waits_for_owner_approval_and_the_schedule_does_not() -> None:
    # The key environments carry no required reviewer so the nightly schedule
    # runs unattended; every other event passes a secretless approval gate first.
    jobs = _workflow()["jobs"]
    gate = jobs["dispatch_approval"]

    assert gate["if"] == "github.event_name != 'schedule'"
    assert gate["environment"] == "lovverk-dispatch-approval"
    assert gate["permissions"] == {}
    assert "secrets." not in json.dumps(gate)
    assert all("uses" not in step for step in gate["steps"])
    # select_engine chooses the engine commit (P0, E2); both it and the sync
    # job that holds the key stay behind the same gate.
    assert jobs["select_engine"]["needs"] == "dispatch_approval"
    assert jobs["select_engine"]["if"] == (
        "${{ !cancelled() && (github.event_name == 'schedule' "
        "|| needs.dispatch_approval.result == 'success') }}"
    )
    assert jobs["sync"]["needs"] == ["dispatch_approval", "select_engine"]
    assert jobs["sync"]["if"] == (
        "${{ !cancelled() && needs.select_engine.result == 'success' && "
        "needs.select_engine.outputs.sha != '' && (github.event_name == 'schedule' "
        "|| needs.dispatch_approval.result == 'success') }}"
    )
    # The seal job runs only after the sync job, so it inherits the gate.
    assert jobs["seal"]["needs"] == "sync"
    assert set(_workflow()[True]) == {"schedule", "workflow_dispatch"}


def test_the_seal_job_runs_no_engine_code_in_a_protected_environment() -> None:
    job = _seal_job()
    lines = "\n".join(str(step.get("run", "")) for step in job["steps"])
    script = "\n".join(
        ln
        for ln in _SEAL_SCRIPT.read_text(encoding="utf-8").splitlines()
        if not ln.lstrip().startswith("#")
    )

    assert job["needs"] == "sync"
    # Runs when the push completed even if a later notification step failed.
    assert job["if"] == (
        "${{ !cancelled() && needs.sync.outputs.seal_state == 'composed' "
        "&& needs.sync.outputs.published == 'true' }}"
    )
    assert job["environment"] == "lovverk-seal"
    # issues: write only for the failure report; no other write scope.
    assert job["permissions"] == {"contents": "read", "issues": "write"}
    for word in ("uv ", "python", "lovspor "):
        assert word not in lines, word
        assert word not in script, word
    assert "scripts/seal/sign-and-tag.sh" in lines


def test_the_seal_job_trusts_github_exactly_as_the_sync_job_does() -> None:
    ours = _step_named("Configure SSH for lovverk push", _seal_job()["steps"])
    sync = _step_named("Configure SSH for lovverk push")

    assert ours == sync


def test_the_sync_jobs_push_step_is_unchanged() -> None:
    push = _step_named("Push corpus changes if any")
    lines = [ln for ln in str(push["run"]).splitlines() if not ln.lstrip().startswith("#")]

    assert lines == _PUSH_LINES
    assert set(push) == {"name", "working-directory", "run"}
    assert "refs/tags" not in json.dumps(_workflow()["jobs"]["sync"]["steps"][-3:])


def test_the_seal_steps_sit_in_order_in_the_sync_job() -> None:
    names = [str(s.get("name", "")) for s in _sync_steps()]
    order = [
        names.index(str(_notes_fetch_step()["name"])),
        names.index("Fetch publication seal tags"),
        names.index("Verify starting head seal"),
        names.index(str(_epoch_step()["name"])),
        names.index("Run lovspor sync"),
        names.index(str(_audit_gate_step()["name"])),
        names.index("Compose publication seal"),
        names.index("Upload publication seal payload"),
        names.index("Push corpus changes if any"),
    ]

    assert order == sorted(order), names
    assert not any(n.startswith(("Sign", "Verify publication")) for n in names), names


def test_the_seal_steps_are_strict_shell() -> None:
    for name in ("Fetch publication seal tags", "Verify starting head seal", "Compose publication"):
        step = _step_named(name)
        assert str(step["run"]).startswith("set -euo pipefail\n"), name
        assert not step.get("continue-on-error", False), name
    assert "\nset -euo pipefail\n" in _SEAL_SCRIPT.read_text(encoding="utf-8")


def test_compose_trusts_the_pinned_signers_and_feeds_the_seal_job() -> None:
    compose = str(_step_named("Compose publication seal")["run"])
    outputs = _workflow()["jobs"]["sync"]["outputs"]

    assert _SIGNERS in compose
    assert outputs["seal_state"] == "${{ steps.seal_compose.outputs.state }}"
    assert outputs["head"] == "${{ steps.seal_compose.outputs.head }}"
    assert outputs["seal_tag"] == "${{ steps.seal_compose.outputs.tag }}"


_SEAL_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seal" / "sign-and-tag.sh"


# The starting-head check, executed: `uv` is a shim that runs the CLI of this
# checkout in-process, so the step's own shell decides.


def _start_check(tmp_path: Path, corpus: Path, signers: str, required: str) -> Any:
    (tmp_path / "ops").mkdir(exist_ok=True)
    (tmp_path / "ops" / "publication-signers").write_text(signers, encoding="utf-8")
    shim = tmp_path / "bin" / "uv"
    shim.parent.mkdir(exist_ok=True)
    shim.write_text(
        f'#!/bin/sh\nshift 3\nexec "{sys.executable}" -c '
        "'from lovspor.cli import app; app()' \"$@\"\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}",
        "LOVVERK_PATH": str(corpus),
        "SEAL_REQUIRED": required,
    }
    script = str(_step_named("Verify starting head seal")["run"])
    return subprocess.run(
        ["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )


def _unsealed_corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "c"]):
        subprocess.run(
            ["git", "-c", "user.name=T", "-c", "user.email=t@e", *args],
            cwd=corpus,
            check=True,
            capture_output=True,
        )
    return corpus


_A_KEY = f'p namespaces="git" {GITHUB_ED25519_HOST_KEY.split(" ", 1)[1]}\n'
"""Any well-formed key line: these runs never reach a signature check."""


def test_a_required_seal_on_an_unsealed_starting_head_stops_the_run(tmp_path: Path) -> None:
    result = _start_check(tmp_path, _unsealed_corpus(tmp_path), _A_KEY, "true")

    assert result.returncode == 1
    assert "no refs/tags/sync/" in result.stderr


def test_a_required_seal_with_no_key_pinned_stops_the_run(tmp_path: Path) -> None:
    result = _start_check(tmp_path, _unsealed_corpus(tmp_path), "# none\n", "true")

    assert result.returncode == 1
    assert "holds no key" in result.stderr


def test_an_unsealed_starting_head_only_warns_when_not_required(tmp_path: Path) -> None:
    result = _start_check(tmp_path, _unsealed_corpus(tmp_path), _A_KEY, "")

    assert result.returncode == 0, result.stderr
    assert "::warning::" in result.stdout


def test_no_pinned_key_skips_the_starting_check_when_not_required(tmp_path: Path) -> None:
    result = _start_check(tmp_path, _unsealed_corpus(tmp_path), "# none\n\n", "false")

    assert result.returncode == 0, result.stderr
    assert "holds no key" in result.stdout
    assert "::warning::" not in result.stdout


def test_the_push_completed_marker_directly_follows_the_push() -> None:
    """The seal job keys on this marker, so a notification step failing after
    the push cannot leave a pushed head unsealed, and a failed push never
    reaches the seal job."""
    steps = _sync_steps()
    names = [str(step.get("name")) for step in steps]
    push = names.index("Push corpus changes if any")
    marker = steps[push + 1]
    assert marker.get("name") == "Record that the corpus push completed"
    assert marker.get("id") == "published"
    assert "if" not in marker
    assert marker["run"].strip() == 'echo "published=true" >> "$GITHUB_OUTPUT"'
    outputs = _workflow()["jobs"]["sync"]["outputs"]
    assert outputs["published"] == "${{ steps.published.outputs.published }}"


def test_a_failed_seal_job_files_an_issue_without_the_key() -> None:
    """main is already pushed when the seal job runs: a seal that did not land
    must be reported, and the report step never sees the seal key."""
    steps = _workflow()["jobs"]["seal"]["steps"]
    report = steps[-1]
    assert report["name"] == "Report a seal that did not complete"
    assert report["if"] == "failure() || cancelled()"
    assert "LOVVERK_SEAL_SIGNING_KEY" not in str(report)
    assert "Publication seal did not complete" in report["run"]
    assert "gh issue create" in report["run"]


def test_a_failed_sync_after_its_push_names_the_unsealed_head() -> None:
    """Cancelled after the push, the seal job is skipped and its own report
    never runs; the sync job's alert must say the head is published unsealed."""
    report = next(
        step for step in _sync_steps() if step.get("name") == "Report a sync that did not complete"
    )
    assert report["env"]["PUBLISHED"] == "${{ steps.published.outputs.published }}"
    assert report["env"]["SEAL_HEAD"] == "${{ steps.seal_compose.outputs.head }}"
    assert report["env"]["SEAL_STATE"] == "${{ steps.seal_compose.outputs.state }}"
    # Only when a seal was due: an already-sealed head is never called unsealed.
    assert 'if [ "${PUBLISHED:-}" = "true" ] && [ "${SEAL_STATE:-}" = "composed" ]' in report["run"]
    assert "re-bootstrap" in report["run"]
