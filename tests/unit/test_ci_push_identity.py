"""The CI push identity: the `lovspor-ci-push` GitHub App (#1254).

Owner decision 2026-12-10: Contents RW and Metadata R on `lovspor` only, no
ruleset bypass, the private key never on a self-hosted agent host, the write
token minted directly before the push rather than before the tests or the
agent's code run, a 90-day key rotation with independent alerts, and the PAT
kept as the rollback path until it is retired.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
import yaml  # type: ignore[import-untyped]

_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOWS = _ROOT / ".github" / "workflows"
_MINT_ACTION = "actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc"
_APP_SECRETS = (
    "LOVSPOR_CI_APP_PRIVATE_KEY",
    "LOVSPOR_CI_APP_CLIENT_ID",
    "LOVSPOR_CI_PUSH_TOKEN",
    "create-github-app-token",
    "steps.mint",
)
# (workflow, push job, the job that ran the agent's tests, helper ref) for
# every lane that pushes as the CI identity.
_PUSH_LANES = (
    ("pr-pipeline.yml", "codex-push", "codex-tests", None),
    (
        "mutation-remediation.yml",
        "remediate-push",
        "remediate-verify",
        "${{ github.event.repository.default_branch }}",
    ),
)
_PUSH_STEP = "Push the verified commit"
_VERIFY_STEP = "Verify the commit before any credential exists"
_MINT_STEP = "Mint the push token"
_WRITE_CREDENTIALS = ("LOVSPOR_CI_APP_PRIVATE_KEY", "LOVSPOR_CI_PUSH_TOKEN")


def _workflow(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load((_WORKFLOWS / name).read_text(encoding="utf-8"))
    return loaded


def _job(workflow: str, job: str) -> dict[str, Any]:
    found: dict[str, Any] = _workflow(workflow)["jobs"][job]
    return found


def _named(steps: list[dict[str, Any]], name: str) -> dict[str, Any]:
    return next(step for step in steps if step.get("name") == name)


def _all_jobs() -> Iterator[tuple[str, str, dict[str, Any]]]:
    for path in sorted(_WORKFLOWS.glob("*.yml")):
        for name, job in (_workflow(path.name).get("jobs") or {}).items():
            yield path.name, name, job


class TestNoAgentHostHoldsThePushIdentity:
    def test_no_self_hosted_job_references_the_key_a_token_or_the_pat(self) -> None:
        self_hosted = [
            (workflow, name, job)
            for workflow, name, job in _all_jobs()
            if "self-hosted" in str(job.get("runs-on", ""))
        ]
        assert self_hosted, "the agent lanes run self-hosted; the scan must see them"
        for workflow, name, job in self_hosted:
            text = yaml.safe_dump(job)
            for needle in _APP_SECRETS:
                assert needle not in text, f"{workflow}:{name} references {needle}"

    def test_every_job_that_mints_runs_on_a_hosted_runner(self) -> None:
        minting = [
            (workflow, name, job)
            for workflow, name, job in _all_jobs()
            if "create-github-app-token" in yaml.safe_dump(job)
        ]
        assert {(w, n) for w, n, _ in minting} == {
            ("pr-pipeline.yml", "codex-push"),
            ("mutation-remediation.yml", "remediate-push"),
            ("token-expiry.yml", "ci-app-key"),
        }
        for workflow, name, job in minting:
            assert job["runs-on"] == "ubuntu-latest", f"{workflow}:{name}"

    def test_only_the_push_jobs_hold_a_write_credential(self) -> None:
        """The App key and the PAT fallback alike: no job that runs the
        agent's tests, the code under test or the agent itself can read
        either (#1254). The two token-expiry jobs hold one each to check it,
        and run no repository code but their own checker."""
        holders = {
            (workflow, name)
            for workflow, name, job in _all_jobs()
            for secret in _WRITE_CREDENTIALS
            if f"secrets.{secret}" in yaml.safe_dump(job)
        }
        assert holders == {
            ("pr-pipeline.yml", "codex-push"),
            ("mutation-remediation.yml", "remediate-push"),
            ("token-expiry.yml", "ci-app-key"),
            ("token-expiry.yml", "push-token"),
        }
        key_check = yaml.safe_dump(_job("token-expiry.yml", "ci-app-key"))
        assert "secrets.LOVSPOR_CI_PUSH_TOKEN" not in key_check


@pytest.mark.parametrize(("workflow", "job", "tested_in", "helper_ref"), _PUSH_LANES)
class TestEachPushLane:
    def test_it_runs_only_after_a_green_round_handed_it_a_commit(
        self, workflow: str, job: str, tested_in: str, helper_ref: str | None
    ) -> None:
        push_job = _job(workflow, job)
        assert tested_in in push_job["needs"]
        assert push_job["if"] == (
            f"needs.{tested_in}.result == 'success' && needs.{tested_in}.outputs.commit == 'true'"
        )
        assert push_job["runs-on"] == "ubuntu-latest"
        assert (
            _job(workflow, tested_in)["outputs"]["commit_sha"] == "${{ steps.commit.outputs.sha }}"
        )

    def test_the_helpers_come_from_the_workflows_own_tree(
        self, workflow: str, job: str, tested_in: str, helper_ref: str | None
    ) -> None:
        helpers = _named(_job(workflow, job)["steps"], "Check out the push helpers")
        expected = {"sparse-checkout": "scripts/ci", "persist-credentials": False}
        if helper_ref is not None:
            expected["ref"] = helper_ref
        assert helpers["with"] == expected

    def test_the_base_is_checked_out_without_a_credential(
        self, workflow: str, job: str, tested_in: str, helper_ref: str | None
    ) -> None:
        base = _named(_job(workflow, job)["steps"], "Check out the round's base")
        assert base["with"]["path"] == "subject"
        assert base["with"]["ref"].endswith(".outputs.before_sha }}")
        assert base["with"]["persist-credentials"] is False
        assert "token" not in base["with"]

    def test_no_repository_code_runs_in_the_push_job(
        self, workflow: str, job: str, tested_in: str, helper_ref: str | None
    ) -> None:
        text = yaml.safe_dump(_job(workflow, job))
        for runner in ("setup-uv", "uv run", "uv sync", "pytest", "python"):
            assert runner not in text, runner

    def test_the_bundle_it_verifies_is_the_one_the_round_uploaded(
        self, workflow: str, job: str, tested_in: str, helper_ref: str | None
    ) -> None:
        upload = _named(_job(workflow, tested_in)["steps"], "Hand the commit to the push job")
        download = _named(_job(workflow, job)["steps"], "Download the commit")
        assert upload["with"]["name"] == download["with"]["name"]
        assert upload["with"]["path"] == "${{ runner.temp }}/agent-commit.bundle"
        assert upload["with"]["retention-days"] == 1
        verify = _named(_job(workflow, job)["steps"], _VERIFY_STEP)["run"]
        assert (
            '"$RUNNER_TEMP/agent-commit/agent-commit.bundle" "$BEFORE_SHA" "$COMMIT_SHA"' in verify
        )
        assert "if [ -x scripts/ci/verify_agent_commit.sh ]; then" in verify

    def test_verify_then_mint_then_push(
        self, workflow: str, job: str, tested_in: str, helper_ref: str | None
    ) -> None:
        steps = _job(workflow, job)["steps"]
        names = [step.get("name") for step in steps]
        assert names.index(_VERIFY_STEP) + 1 == names.index(_MINT_STEP)
        assert names.index(_MINT_STEP) + 1 == names.index(_PUSH_STEP)
        mint = _named(steps, _MINT_STEP)
        assert mint["uses"].startswith(_MINT_ACTION)
        assert mint["if"] == "vars.LOVSPOR_CI_APP_CLIENT_ID != ''"
        # No `skip-token-revoke`: the action's post step revokes again at the
        # job's end, cancelled jobs included. No `owner` or `repositories`:
        # the token covers the current repository only.
        assert mint["with"] == {
            "client-id": "${{ vars.LOVSPOR_CI_APP_CLIENT_ID }}",
            "private-key": "${{ secrets.LOVSPOR_CI_APP_PRIVATE_KEY }}",
            "permission-contents": "write",
        }

    def test_the_push_reads_the_token_from_its_own_env_only(
        self, workflow: str, job: str, tested_in: str, helper_ref: str | None
    ) -> None:
        steps = _job(workflow, job)["steps"]
        step = _named(steps, _PUSH_STEP)
        assert step["env"]["PUSH_TOKEN"] == (
            "${{ steps.mint.outputs.token || secrets.LOVSPOR_CI_PUSH_TOKEN }}"
        )
        for other in (s for s in steps if s.get("name") not in (_PUSH_STEP, _MINT_STEP)):
            assert "steps.mint.outputs.token" not in yaml.safe_dump(other), other.get("name")
            assert "secrets.LOVSPOR_CI_PUSH_TOKEN" not in yaml.safe_dump(other), other.get("name")
        run = step["run"]
        assert "GIT_CONFIG_COUNT=1" in run
        assert "git config http" not in run
        assert "remote set-url" not in run
        assert "/installation/token" in run and "trap " in run
        assert ":refs/heads/" in run and '"$COMMIT_SHA:' in run, "the verified id is pushed"

    def test_the_push_job_reports_its_own_failure(
        self, workflow: str, job: str, tested_in: str, helper_ref: str | None
    ) -> None:
        last = _job(workflow, job)["steps"][-1]
        assert last["name"].startswith("Escalate")
        assert last["if"] == "failure() || cancelled()"
        assert last["env"]["VERIFY_OUTCOME"] == "${{ steps.verify.outcome }}"
        assert last["env"]["MINT_OUTCOME"] == "${{ steps.mint.outcome }}"


def test_the_follow_up_waits_on_the_push_job() -> None:
    follow_up = _job("pr-pipeline.yml", "follow-up")
    assert follow_up["needs"] == "codex-push"
    assert follow_up["if"] == "needs.codex-push.outputs.pushed == 'true'"
    assert "needs.codex-push.outputs.pushed_sha" in yaml.safe_dump(follow_up)


class TestTheKeyMonitor:
    def _job(self) -> dict[str, Any]:
        return _job("token-expiry.yml", "ci-app-key")

    def test_runs_once_the_app_is_configured_or_named_for_validation(self) -> None:
        """The owner validates the key before CLIENT_ID switches the push
        lanes over: a manual run names the Client ID as an input."""
        assert self._job()["if"] == (
            "vars.LOVSPOR_CI_APP_CLIENT_ID != '' || inputs.app_client_id != ''"
        )
        mint = _named(self._job()["steps"], "Mint a read-only installation token")
        assert mint["with"]["client-id"] == (
            "${{ inputs.app_client_id || vars.LOVSPOR_CI_APP_CLIENT_ID }}"
        )
        dispatch = _workflow("token-expiry.yml")[True]["workflow_dispatch"]
        assert dispatch["inputs"]["app_client_id"]["required"] is False

    def test_the_push_lanes_switch_on_the_variable_alone(self) -> None:
        for workflow, job, _, _ in _PUSH_LANES:
            mint = _named(_job(workflow, job)["steps"], _MINT_STEP)
            assert mint["if"] == "vars.LOVSPOR_CI_APP_CLIENT_ID != ''"
            assert "inputs." not in yaml.safe_dump(_job(workflow, job))
        assert self._job()["permissions"] == {"contents": "read", "issues": "write"}

    def test_mints_read_only_across_the_whole_installation(self) -> None:
        mint = _named(self._job()["steps"], "Mint a read-only installation token")
        assert mint["uses"].startswith(_MINT_ACTION)
        assert mint["continue-on-error"] is True
        assert mint["with"]["owner"] == "${{ github.repository_owner }}"
        assert mint["with"]["permission-metadata"] == "read"
        assert "repositories" not in mint["with"]
        assert "permission-contents" not in mint["with"]

    def test_checks_a_ninety_day_policy_from_the_recorded_rotation(self) -> None:
        check = _named(self._job()["steps"], "Check the key, its scope and its rotation date")
        assert check["env"] == {
            "APP_TOKEN": "${{ steps.mint.outputs.token }}",
            "KEY_ROTATED_AT": "${{ vars.LOVSPOR_CI_APP_KEY_ROTATED_AT }}",
        }
        assert "--policy-days 90" in check["run"]
        assert "if [ -x scripts/ci/app_key_check.py ]; then" in check["run"]

    def test_alerts_independently_of_the_key(self) -> None:
        alert = _named(self._job()["steps"], "File, escalate or close the key issue")
        assert alert["if"] == "always()"
        assert alert["env"] == {"GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
        assert "--credential app-key" in alert["run"]
        assert "--secret LOVSPOR_CI_APP_PRIVATE_KEY" in alert["run"]
        last = self._job()["steps"][-1]
        assert last["if"] == "steps.check.outcome == 'failure'"


class _Revocations(BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple[str, str, str]]] = []

    def do_DELETE(self) -> None:
        type(self).seen.append(("DELETE", self.path, self.headers.get("Authorization", "")))
        self.send_response(204)
        self.end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        return


@pytest.fixture
def api() -> Iterator[str]:
    _Revocations.seen = []
    server = HTTPServer(("127.0.0.1", 0), _Revocations)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _git(repo: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    done = subprocess.run(
        ["git", *identity, *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


_SCRIPTS = _ROOT / "scripts" / "ci"
_IDENTITY = "codex-ci"
_MESSAGE = "test: add independent coverage for PR #7 [agent:codex-tests]"


class TestTheHandOffAsItRuns:
    """codex-push's verify and push steps, executed as written: the round's
    commit arrives as a bundle, is verified in a clean clone of the base with
    the helpers beside it, and is pushed to a local bare remote; the App token
    is revoked when the push step ends, and nothing is written to the clone's
    own config."""

    TOKEN = "ghs_fake_push_token_123"

    def _lane(self, tmp_path: Path, identity: str = _IDENTITY) -> dict[str, str]:
        remote, src, work = tmp_path / "remote.git", tmp_path / "src", tmp_path / "work"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        src.mkdir()
        _git(src, "init", "-q", "-b", "feat/x")
        (src / "tests").mkdir()
        (src / "tests" / "a.py").write_text("x = 1\n", encoding="utf-8")
        _git(src, "add", "-A")
        _git(src, "commit", "-q", "-m", "head")
        _git(src, "push", "-q", str(remote), "feat/x")
        before = _git(src, "rev-parse", "HEAD")
        (src / "tests" / "b.py").write_text("y = 2\n", encoding="utf-8")
        _git(src, "add", "-A")
        who = [
            "-c",
            f"user.name={identity}",
            "-c",
            f"user.email={identity}@users.noreply.github.com",
        ]
        _git(src, *who, "commit", "-q", "-m", _MESSAGE)
        _git(src, "branch", "-f", "agent-commit", "HEAD")
        runner = tmp_path / "runner"
        (runner / "agent-commit").mkdir(parents=True)
        bundle = runner / "agent-commit" / "agent-commit.bundle"
        _git(src, "bundle", "create", "-q", str(bundle), f"{before}..agent-commit")
        (work / "scripts" / "ci").mkdir(parents=True)
        for name in ("verify_agent_commit.sh", "assert_codex_scope.sh", "push_with_retry.sh"):
            shutil.copy2(_SCRIPTS / name, work / "scripts" / "ci" / name)
        subprocess.run(["git", "clone", "-q", str(remote), str(work / "subject")], check=True)
        _git(work / "subject", "checkout", "-q", "--detach", before)
        return {
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
            "HOME": str(tmp_path),
            "RUNNER_TEMP": str(runner),
            "BEFORE_SHA": before,
            "COMMIT_SHA": _git(src, "rev-parse", "HEAD"),
            "GITHUB_OUTPUT": str(tmp_path / "out"),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            "PUSH_RETRY_DELAY_SECONDS": "0",
        }

    def _step(self, name: str, env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
        step = _named(_job("pr-pipeline.yml", "codex-push")["steps"], name)
        assert "${{" not in step["run"], "the step body is run as written"
        return subprocess.run(
            ["bash", "-e", "-c", step["run"]],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def _verify(self, tmp_path: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        extra = {"IDENTITY": _IDENTITY, "MESSAGE": _MESSAGE}
        return self._step(_VERIFY_STEP, env | extra, tmp_path / "work")

    def _push(self, tmp_path: Path, env: dict[str, str], identity: str, api: str) -> Any:
        extra = {
            "PUSH_TOKEN": self.TOKEN,
            "PUSH_IDENTITY": identity,
            "BRANCH": "feat/x",
            "GITHUB_API_URL": api,
        }
        return self._step(_PUSH_STEP, env | extra, tmp_path / "work")

    def _remote_head(self, tmp_path: Path) -> str:
        return _git(tmp_path / "remote.git", "rev-parse", "feat/x")

    def test_an_app_push_lands_is_revoked_and_leaves_no_credential(
        self, tmp_path: Path, api: str
    ) -> None:
        env = self._lane(tmp_path)
        verified = self._verify(tmp_path, env)
        assert verified.returncode == 0, verified.stderr
        done = self._push(tmp_path, env, "app", api)

        assert done.returncode == 0, done.stderr
        assert self._remote_head(tmp_path) == env["COMMIT_SHA"]
        assert _Revocations.seen == [("DELETE", "/installation/token", f"Bearer {self.TOKEN}")]
        config = (tmp_path / "work" / "subject" / ".git" / "config").read_text(encoding="utf-8")
        assert self.TOKEN not in config
        assert "extraheader" not in config
        outputs = (tmp_path / "out").read_text(encoding="utf-8")
        assert "identity=app" in outputs and "pushed=true" in outputs
        assert f"sha={env['COMMIT_SHA']}" in outputs
        assert self.TOKEN not in done.stdout + done.stderr + outputs
        assert "Pushed as the lovspor-ci-push App." in (tmp_path / "summary").read_text("utf-8")

    def test_the_pat_fallback_pushes_from_the_same_job_and_revokes_nothing(
        self, tmp_path: Path, api: str
    ) -> None:
        env = self._lane(tmp_path)
        assert self._verify(tmp_path, env).returncode == 0
        done = self._push(tmp_path, env, "pat", api)

        assert done.returncode == 0, done.stderr
        assert self._remote_head(tmp_path) == env["COMMIT_SHA"]
        assert _Revocations.seen == []
        assert "identity=pat" in (tmp_path / "out").read_text(encoding="utf-8")
        assert "LOVSPOR_CI_PUSH_TOKEN fallback" in (tmp_path / "summary").read_text("utf-8")

    def test_a_commit_under_another_identity_is_refused_before_any_token(
        self, tmp_path: Path
    ) -> None:
        env = self._lane(tmp_path, identity="mallory-ci")
        done = self._verify(tmp_path, env)

        assert done.returncode == 1
        assert "AGENT COMMIT REFUSED" in done.stderr
        assert self._remote_head(tmp_path) == env["BEFORE_SHA"]

    def test_a_branch_that_moved_refuses_the_verified_commit(
        self, tmp_path: Path, api: str
    ) -> None:
        env = self._lane(tmp_path)
        assert self._verify(tmp_path, env).returncode == 0
        other = tmp_path / "other"
        subprocess.run(
            ["git", "clone", "-q", "-b", "feat/x", str(tmp_path / "remote.git"), str(other)],
            check=True,
        )
        (other / "tests" / "c.py").write_text("z = 3\n", encoding="utf-8")
        _git(other, "add", "-A")
        _git(other, "commit", "-q", "-m", "owner")
        _git(other, "push", "-q", "origin", "HEAD:feat/x")
        moved = self._remote_head(tmp_path)

        done = self._push(tmp_path, env, "app", api)

        assert done.returncode != 0
        assert self._remote_head(tmp_path) == moved
        assert [call[1] for call in _Revocations.seen] == ["/installation/token"]
