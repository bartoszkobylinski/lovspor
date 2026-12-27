"""AR7c-4A contracts: who may establish the path-A runner's GitHub identity (#1071).

AR7c-1 read the runner's installation through two pages an observer cannot
read with an installation token (#1071):

- ``GET /repos/{owner}/{repo}/installation`` takes only a JWT, and answers for
  the App whose JWT it is: with the observer's JWT, the observer's own
  installation;
- ``GET /user/installations/{id}/repositories`` takes only a GitHub App
  user access token.

GitHub's REST API gives no other App, and no fine-grained personal token, a
way to list the Apps installed on a personal account or on one of its
repositories (``GET /orgs/{org}/installations`` exists for organizations
only). So no independent observer can read the runner's installation of a
user-owned repository. This module therefore names, field by field, which
authority establishes each part of the runner's identity
(:data:`AUTHORITY`):

- **A, independent:** what the observer reads with its own token. That covers
  the repository's numeric id, and the ``Integration`` bypass actor that names
  the runner App on R-writers.
- **B, runner-supplied:** :class:`RunnerIdentityReport`, the runner App's own
  reads (:data:`RUNNER_READS`), signed by a key the trust root binds to that
  App (``runner-app-<id>``). On its own it can only show that something is
  wrong. A runner that reports a wider scope is believed; one that reports the
  pinned scope is not believed on its own word.
- **C, owner-approved:** :class:`RunnerInstallationApproval`, what the owner
  saw in the installation's settings, shipped with the engine and pinned by
  digest, with a bounded validity.
- **D, not provable through GitHub's API:** :data:`RUNNER_BEYOND`.

``runner_identity`` passes only when B and C agree with the pinned runner, B
is fresh and was read after C was approved, and C has not expired. On a
personal account, only the account owner can change an installation's
repositories, accept wider permissions, or suspend it. Within C's validity,
such a change is therefore an owner act, and that is a stated limit, not a
check.
"""

from datetime import timedelta
from typing import Final, Literal, Self

from pydantic import Field, model_validator

from lovspor.forarbeider.github_protection_models import ApiResponse
from lovspor.forarbeider.github_protection_rules import RUNNER_PERMISSIONS
from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.version_models import Digest, Frozen, NonBlank

REPORT_VERSION: Final = "github-runner-identity-report/1"
TokenType = Literal["jwt", "installation"]
#: The runner token's exact permissions for its own report: it reads metadata only.
REPORT_SCOPE: Final = {"metadata": "read"}
PAGE: Final = 100
#: The longest an owner approval of the runner installation stays valid.
MAX_APPROVAL_DAYS: Final = 90
#: The longest a runner report may take, from its first request to its last.
MAX_REPORT_SECONDS: Final = 120


def app_path() -> str:
    return "/app"


def app_installation_path(installation_id: int) -> str:
    return f"/app/installations/{installation_id}"


def repository_installation_path(repository: str) -> str:
    return f"/repos/{repository}/installation"


def installation_repositories_path() -> str:
    return f"/installation/repositories?per_page={PAGE}"


def runner_reads(runner: AppIdentity, repository: str) -> tuple[tuple[str, TokenType], ...]:
    """Every read a runner report holds, with the only token type GitHub accepts for it.

    - ``GET /app``: JWT only; the App the JWT is for, by id and slug.
    - ``GET /app/installations/{id}``: JWT only; that installation's App,
      permissions, repository selection and suspension.
    - ``GET /repos/{repo}/installation``: JWT only; the calling App's
      installation on the repository.
    - ``GET /installation/repositories``: installation token only; the
      repositories the installation can access. The token is minted with
      :data:`REPORT_SCOPE` and no repository list, which GitHub documents as
      "all repositories that the installation was granted access to".
    """
    return (
        (app_path(), "jwt"),
        (app_installation_path(runner.installation_id), "jwt"),
        (repository_installation_path(repository), "jwt"),
        (installation_repositories_path(), "installation"),
    )


#: Endpoints an App's own credentials cannot read, and which never count as evidence.
USER_TOKEN_PREFIX: Final = "/user/"  # noqa: S105 - a REST path prefix, not a secret

Authority = Literal[
    "A_observer_independent", "B_runner_reported", "C_owner_approved", "D_not_provable"
]
#: Which authorities establish each field of the runner's identity. A field
#: passes only when every authority listed for it agrees with the pin.
AUTHORITY: Final[dict[str, tuple[Authority, ...]]] = {
    "runner_app_id_and_slug": ("B_runner_reported", "C_owner_approved"),
    "installation_id": ("B_runner_reported", "C_owner_approved"),
    "installation_repository_scope": ("B_runner_reported", "C_owner_approved"),
    "installation_permissions": ("B_runner_reported", "C_owner_approved"),
    "installation_not_suspended": ("B_runner_reported",),
    "repository_numeric_id": ("A_observer_independent", "C_owner_approved"),
    "path_a_publishing_identity": ("A_observer_independent", "C_owner_approved"),
}
#: What neither the observer, the runner nor the owner's record can prove.
RUNNER_BEYOND: Final[tuple[str, ...]] = (
    "no_rest_endpoint_shows_another_apps_installation_on_a_personal_account",
    "the_runner_report_is_authenticated_by_tls_to_github_not_signed_by_github",
    "installation_changes_within_the_owner_approval_are_owner_acts_and_not_seen",
    "whether_a_suspended_installation_can_still_mint_tokens_is_undocumented",
    "the_installation_repository_list_of_a_token_minted_without_repository_ids_is_assumed_complete",
)


class RunnerIdentityReport(Frozen):
    """What the runner App read about itself, signed by its bound key; never a verdict."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_runner_identity_report"] = (
        "forarbeider_runner_identity_report"
    )
    report_version: Literal["github-runner-identity-report/1"] = REPORT_VERSION
    repository: NonBlank
    repository_id: int = Field(ge=1)
    runner: AppIdentity
    nonce: Digest
    started_at: Instant
    ended_at: Instant
    #: The token grant the runner used for its installation read, without the token.
    grant: dict[str, object]
    responses: tuple[ApiResponse, ...]
    #: The token type each response was read with, by path.
    tokens: dict[str, TokenType]

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if not self.started_at <= self.ended_at:
            raise ValueError("a report ends after it starts")
        if self.ended_at - self.started_at > timedelta(seconds=MAX_REPORT_SECONDS):
            raise ValueError("a report takes at most MAX_REPORT_SECONDS")
        if any(not self.started_at <= r.fetched_at <= self.ended_at for r in self.responses):
            raise ValueError("every response was read between start and end")
        paths = [r.path for r in self.responses]
        if len(set(paths)) != len(paths) or set(paths) != set(self.tokens):
            raise ValueError("each path is read once, with one recorded token type")
        if "token" in self.grant:
            raise ValueError("a report never holds a token")
        return self


class RunnerInstallationApproval(Frozen):
    """The owner's reviewed record of the runner installation, shipped with the engine."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_runner_installation_approval"] = (
        "forarbeider_runner_installation_approval"
    )
    repository: NonBlank
    repository_id: int = Field(ge=1)
    runner: AppIdentity
    account_type: Literal["User", "Organization"]
    permissions: dict[str, str]
    repository_selection: Literal["selected"]
    repository_ids: tuple[int, ...]
    approved_at: Instant
    valid_until: Instant

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if self.permissions != RUNNER_PERMISSIONS:
            raise ValueError(
                "the runner installation holds exactly contents: write, metadata: read"
            )
        if self.repository_ids != (self.repository_id,):
            raise ValueError("the runner installation covers exactly the publication repository")
        if (
            not self.approved_at
            < self.valid_until
            <= self.approved_at + timedelta(days=MAX_APPROVAL_DAYS)
        ):
            raise ValueError("an approval is valid for at most MAX_APPROVAL_DAYS")
        return self
