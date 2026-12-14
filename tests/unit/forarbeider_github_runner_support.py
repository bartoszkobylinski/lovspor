"""AR7c-4A test support: the runner's own GitHub reads, signed, and the owner's approval (#1071).

:class:`RunnerGitHub` is a **recorded-shape fixture, not GitHub**. It answers
the runner App's reads with GitHub-shaped bodies and applies the token rules
of GitHub's REST documentation (fetched 2026-11-30):

- ``GET /app``, ``GET /app/installations/{id}`` and
  ``GET /repos/{owner}/{repo}/installation`` accept only a JWT. Each answers
  for the App whose JWT it is: the runner's JWT shows the runner's
  installation, and the observer's JWT shows the observer's own;
- ``GET /installation/repositories`` accepts only an installation token;
- ``GET /user/...`` accepts only a GitHub App user access token, so an App's
  JWT or installation token is refused.

The status codes and messages for refused token types are the fixture's.
They are not recordings of live GitHub, which no test here reaches.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Any

from lovspor.forarbeider.github_runner_identity import (
    ReportTarget,
    RunnerRead,
    SignedRunnerReport,
    capture_report,
    report_bytes,
)
from lovspor.forarbeider.github_runner_identity_models import (
    REPORT_SCOPE,
    RunnerIdentityReport,
    RunnerInstallationApproval,
    TokenType,
    app_installation_path,
    app_path,
    installation_repositories_path,
    repository_installation_path,
)
from lovspor.forarbeider.policy_trust import RUNNER_IDENTITY_NAMESPACE
from lovspor.forarbeider.publication_execution_models import AppIdentity
from tests.unit.forarbeider_authorization_support import Key
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_github_protection_support import (
    OBSERVED,
    REPO,
    REPO_ID,
    Clock,
    expectation,
)

RUNNER: AppIdentity = expectation().runner  # type: ignore[assignment]
RUNNER_PERMISSIONS = {"contents": "write", "metadata": "read"}
APPROVED = OBSERVED - timedelta(days=1)


def approval(**changes: Any) -> RunnerInstallationApproval:
    """The owner's record of the runner installation, as it would ship with the engine."""
    fields: dict[str, Any] = {
        "repository": REPO,
        "repository_id": REPO_ID,
        "runner": RUNNER,
        "account_type": "User",
        "permissions": dict(RUNNER_PERMISSIONS),
        "repository_selection": "selected",
        "repository_ids": (REPO_ID,),
        "approved_at": APPROVED,
        "valid_until": APPROVED + timedelta(days=30),
    }
    return RunnerInstallationApproval(**(fields | changes))


@dataclass
class RunnerGitHub:
    """What the fixture GitHub holds about the runner App; tests change it to misbehave."""

    #: The App whose JWT the caller signs: the runner's by default.
    caller: AppIdentity = RUNNER
    app_permissions: dict[str, str] = field(default_factory=lambda: dict(RUNNER_PERMISSIONS))
    installation: dict[str, Any] = field(
        default_factory=lambda: {
            "id": RUNNER.installation_id,
            "app_id": RUNNER.app_id,
            "app_slug": RUNNER.slug,
            "account": {"login": "bartoszkobylinski", "type": "User"},
            "target_type": "User",
            "permissions": dict(RUNNER_PERMISSIONS),
            "repository_selection": "selected",
            "suspended_at": None,
            "suspended_by": None,
            "events": [],
        }
    )
    repositories: list[dict[str, Any]] = field(
        default_factory=lambda: [{"id": REPO_ID, "full_name": REPO}]
    )
    grant: dict[str, Any] = field(
        default_factory=lambda: {
            "token": "ghs_not-a-real-token",
            "expires_at": "2026-11-29T13:00:00Z",
            "permissions": dict(REPORT_SCOPE),
            "repository_selection": "selected",
        }
    )
    overrides: dict[str, tuple[int, Any]] = field(default_factory=dict)

    def bodies(self) -> dict[str, tuple[str, Any]]:
        """Each path, the only token type it accepts, and what it answers the caller."""
        caller = self.caller
        own = caller == RUNNER
        installation = (
            self.installation if own else {"id": caller.installation_id, "app_id": caller.app_id}
        )
        return {
            app_path(): (
                "jwt",
                {"id": caller.app_id, "slug": caller.slug, "permissions": self.app_permissions},
            ),
            app_installation_path(RUNNER.installation_id): (
                "jwt",
                self.installation if own else None,
            ),
            repository_installation_path(REPO): (
                "jwt",
                {"id": installation["id"], "app_id": installation["app_id"]},
            ),
            installation_repositories_path(): (
                "installation",
                {
                    "total_count": len(self.repositories),
                    "repository_selection": self.installation["repository_selection"],
                    "repositories": self.repositories,
                },
            ),
        }

    def read(self, path: str, token: TokenType | str) -> tuple[int, Any]:
        if path in self.overrides:
            return self.overrides[path]
        if path.startswith("/user/"):
            return 403, {"message": "Resource not accessible by integration"}
        accepts, body = self.bodies().get(path, (None, None))
        if accepts is None or body is None:
            return 404, {"message": "Not Found"}
        if token != accepts:
            return 401, {"message": f"{accepts} required"}
        return 200, body


def report_of(
    github: RunnerGitHub | None = None,
    end: datetime = OBSERVED + timedelta(seconds=10),
    runner: AppIdentity = RUNNER,
    nonce: str | None = None,
) -> RunnerIdentityReport:
    """The runner's report of itself, read from ``github`` with the right token types.

    ``nonce`` is the engine's challenge for one attempt (AR7c-5); by default an
    arbitrary one that answers no attempt.
    """
    github = github or RunnerGitHub()
    clock = Clock(end)
    clock.now = end - timedelta(seconds=6)
    nonce = nonce or sha256(f"runner:{end}".encode()).hexdigest()
    target = ReportTarget(runner, REPO, REPO_ID)
    return capture_report(target, (github.read, github.grant), clock, nonce)


def signed_report(
    key: Key, report: RunnerIdentityReport, namespace: str = RUNNER_IDENTITY_NAMESPACE
) -> SignedRunnerReport:
    data = report_bytes(report)
    return SignedRunnerReport(data, ssh_sign(key, data, namespace))


def runner_read(key: Key, report: RunnerIdentityReport | None = None, **changes: Any) -> RunnerRead:
    """A good runner read: the report signed by ``key``, and the owner's approval."""
    report = report or report_of()
    return RunnerRead(signed_report(key, report), approval(**changes))
