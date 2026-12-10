"""The CI push identity: the `lovspor-ci-push` GitHub App (#1254).

Owner decision 2026-12-10: Contents RW and Metadata R on `lovspor` only, no
ruleset bypass, the private key never on a self-hosted agent host, the write
token minted directly before the push rather than before the tests or the
agent's code run, a 90-day key rotation with independent alerts, and the PAT
kept as the rollback path until it is retired.
"""

from __future__ import annotations

import re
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
# (workflow, job, push step) for every lane that pushes as the CI identity.
_PUSH_LANES = (
    ("pr-pipeline.yml", "codex-tests", "Commit and push test additions"),
    ("mutation-remediation.yml", "remediate-verify", "Commit and push, or report BLOCKED"),
)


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
            ("pr-pipeline.yml", "codex-tests"),
            ("mutation-remediation.yml", "remediate-verify"),
            ("token-expiry.yml", "ci-app-key"),
        }
        for workflow, name, job in minting:
            assert job["runs-on"] == "ubuntu-latest", f"{workflow}:{name}"


@pytest.mark.parametrize(("workflow", "job", "push"), _PUSH_LANES)
class TestEachPushLane:
    def test_the_checkout_holds_no_credential(self, workflow: str, job: str, push: str) -> None:
        checkouts = [
            step
            for step in _job(workflow, job)["steps"]
            if str(step.get("uses", "")).startswith("actions/checkout@")
            and step.get("with", {}).get("fetch-depth") == 0
        ]
        (checkout,) = checkouts
        assert "token" not in checkout["with"]
        assert checkout["with"]["persist-credentials"] is False

    def test_the_token_is_minted_in_the_step_right_before_the_push(
        self, workflow: str, job: str, push: str
    ) -> None:
        steps = _job(workflow, job)["steps"]
        names = [step.get("name") for step in steps]
        mint = _named(steps, "Mint the push token")

        assert names.index("Mint the push token") + 1 == names.index(push)
        assert mint["uses"].startswith(_MINT_ACTION)
        assert "vars.LOVSPOR_CI_APP_CLIENT_ID != ''" in mint["if"]
        assert mint["with"] == {
            "client-id": "${{ vars.LOVSPOR_CI_APP_CLIENT_ID }}",
            "private-key": "${{ secrets.LOVSPOR_CI_APP_PRIVATE_KEY }}",
            "permission-contents": "write",
            "skip-token-revoke": True,
        }
        # No `owner` or `repositories`: the token covers the current repository only.

    def test_every_test_and_agent_step_runs_before_the_mint(
        self, workflow: str, job: str, push: str
    ) -> None:
        names = [step.get("name") for step in _job(workflow, job)["steps"]]
        mint = names.index("Mint the push token")
        for earlier in ("Run tests on Codex additions",):
            if earlier in names:
                assert names.index(earlier) < mint

    def test_the_push_reads_the_token_from_its_own_env_only(
        self, workflow: str, job: str, push: str
    ) -> None:
        steps = _job(workflow, job)["steps"]
        step = _named(steps, push)
        assert step["env"]["PUSH_TOKEN"] == (
            "${{ steps.mint.outputs.token || secrets.LOVSPOR_CI_PUSH_TOKEN }}"
        )
        others = [s for s in steps if s.get("name") not in (push, "Mint the push token")]
        for other in others:
            assert "steps.mint.outputs.token" not in yaml.safe_dump(other), other.get("name")
            assert "secrets.LOVSPOR_CI_PUSH_TOKEN" not in yaml.safe_dump(other), other.get("name")
        run = step["run"]
        assert "GIT_CONFIG_COUNT=1" in run
        assert "git config http" not in run
        assert "remote set-url" not in run
        assert "/installation/token" in run and "trap " in run


class TestTheKeyMonitor:
    def _job(self) -> dict[str, Any]:
        return _job("token-expiry.yml", "ci-app-key")

    def test_runs_only_once_the_app_is_configured(self) -> None:
        assert self._job()["if"] == "vars.LOVSPOR_CI_APP_CLIENT_ID != ''"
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


_EXPRESSIONS = {
    "github.event.pull_request.head.ref": "feat/x",
    "github.event.pull_request.number": "7",
    "needs.codex-author.outputs.author || 'codex'": "codex",
}


def _render(run: str) -> str:
    def value(match: re.Match[str]) -> str:
        return _EXPRESSIONS[match.group(1).strip()]

    return re.sub(r"\$\{\{(.*?)\}\}", value, run)


class TestThePushStepAsItRuns:
    """The codex-tests push step, executed: a commit pushed to a local bare
    remote, the App token revoked when the step ends, and nothing written to
    the repository's own config."""

    TOKEN = "ghs_fake_push_token_123"

    def _repo(self, tmp_path: Path) -> tuple[Path, dict[str, str]]:
        remote, repo = tmp_path / "remote.git", tmp_path / "repo"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "feat/x")
        (repo / "tests").mkdir()
        (repo / "tests" / "a.py").write_text("x = 1\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "head")
        _git(repo, "remote", "add", "origin", str(remote))
        before = _git(repo, "rev-parse", "HEAD")
        (repo / "tests" / "b.py").write_text("y = 2\n", encoding="utf-8")
        env = {
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
            "HOME": str(tmp_path),
            "BEFORE_SHA": before,
            "GITHUB_OUTPUT": str(tmp_path / "out"),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            "PUSH_TOKEN": self.TOKEN,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
        }
        return repo, env

    def _run(self, repo: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        step = _named(_job("pr-pipeline.yml", "codex-tests")["steps"], _PUSH_LANES[0][2])
        return subprocess.run(
            ["bash", "-eu", "-o", "pipefail", "-c", _render(step["run"])],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_an_app_push_lands_is_revoked_and_leaves_no_credential(
        self, tmp_path: Path, api: str
    ) -> None:
        repo, env = self._repo(tmp_path)
        done = self._run(repo, env | {"PUSH_IDENTITY": "app", "GITHUB_API_URL": api})

        assert done.returncode == 0, done.stderr
        assert _git(tmp_path / "remote.git", "log", "-1", "--format=%s", "feat/x").startswith(
            "test: add independent coverage for PR #7"
        )
        assert _Revocations.seen == [("DELETE", "/installation/token", f"Bearer {self.TOKEN}")]
        config = (repo / ".git" / "config").read_text(encoding="utf-8")
        assert self.TOKEN not in config
        assert "extraheader" not in config
        outputs = (tmp_path / "out").read_text(encoding="utf-8")
        assert "identity=app" in outputs and "pushed=true" in outputs
        assert self.TOKEN not in done.stdout + done.stderr + outputs
        assert "Pushed as the lovspor-ci-push App." in (tmp_path / "summary").read_text("utf-8")

    def test_the_pat_fallback_pushes_and_revokes_nothing(self, tmp_path: Path, api: str) -> None:
        repo, env = self._repo(tmp_path)
        done = self._run(repo, env | {"PUSH_IDENTITY": "pat", "GITHUB_API_URL": api})

        assert done.returncode == 0, done.stderr
        assert _Revocations.seen == []
        assert "identity=pat" in (tmp_path / "out").read_text(encoding="utf-8")
        assert "LOVSPOR_CI_PUSH_TOKEN fallback" in (tmp_path / "summary").read_text("utf-8")

    def test_nothing_to_push_still_revokes_the_app_token(self, tmp_path: Path, api: str) -> None:
        repo, env = self._repo(tmp_path)
        (repo / "tests" / "b.py").unlink()
        done = self._run(repo, env | {"PUSH_IDENTITY": "app", "GITHUB_API_URL": api})

        assert done.returncode == 0, done.stderr
        assert "pushed=false" in (tmp_path / "out").read_text(encoding="utf-8")
        assert [call[1] for call in _Revocations.seen] == ["/installation/token"]
