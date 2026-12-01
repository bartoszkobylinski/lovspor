"""AR7c-1 contracts: what GitHub must enforce, what was observed, and the verdict (#1046).

**Expectation.** :class:`ProtectionExpectation` is the reviewed configuration
the verifier holds GitHub to:

- the publication repository, by name *and* by its numeric id;
- its owner type;
- the release branch and the attestation tag family;
- the runner App (path A);
- the exact actors allowed to update ``main``;
- the read-only App whose installation token made the observation.

Nothing in an observation can change it.

**Observation.** :class:`Observation` holds the raw GitHub REST responses, keyed by
request path, and the time they were read. The reader of
:mod:`~lovspor.forarbeider.github_protection_reader` makes them with GET requests
only. The verifier parses the bodies itself. An observation carries no verdict,
and no field in it can say "passed".

**Verdict.** :class:`ProtectionVerdict` is derived, never supplied:

- ``verified`` only when every requirement passed;
- ``unsafe`` when any requirement failed;
- otherwise ``incomplete``: something is unknown, missing, stale or
  contradictory.

The validator recomputes the status from the requirements, so a verdict
claiming ``verified`` beside a non-passing requirement cannot be built. A
consumer never accepts a verdict from a caller either:
:func:`~lovspor.forarbeider.github_protection.require_verified` recomputes it
from an observation.
"""

from typing import Any, Final, Literal, Self

from pydantic import Field, model_validator

from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.version_models import Digest, Frozen, NonBlank

PROTECTION_VERSION: Final = "github-protection/1"
#: How long an observation may be relied on, measured from when it was read.
OBSERVATION_FRESH_SECONDS: Final = 120
ATTESTATION_TAG_PREFIX: Final = "forarbeider-attestation-"

ActorType = Literal[
    "Integration",
    "OrganizationAdmin",
    "RepositoryRole",
    "Team",
    "DeployKey",
    "User",
    "EnterpriseOwner",
]
RequirementStatus = Literal["pass", "fail", "unknown"]
VerdictStatus = Literal["verified", "unsafe", "incomplete"]
RequirementName = Literal[
    "observation_complete",
    "observation_fresh",
    "repository_identity",
    "reader_read_only",
    "independent_bypass_evidence",
    "runner_identity",
    "main_no_force_push",
    "main_no_deletion",
    "main_linear_history",
    "main_signed_commits",
    "main_writers_restricted",
    "main_effective_rules_agree",
    "tag_no_update",
    "tag_no_deletion",
    "tag_runner_can_create",
    "deploy_keys",
    # AR7c-2: the signed observation's own requirements.
    "evidence_signature",
    "evidence_canonical",
    "evidence_scope",
    "observer_privilege",
    "evidence_window",
    "evidence_anchor",
    "send_recheck",
]
REQUIREMENTS: Final[tuple[RequirementName, ...]] = (
    "observation_complete",
    "observation_fresh",
    "repository_identity",
    "reader_read_only",
    "independent_bypass_evidence",
    "runner_identity",
    "main_no_force_push",
    "main_no_deletion",
    "main_linear_history",
    "main_signed_commits",
    "main_writers_restricted",
    "main_effective_rules_agree",
    "tag_no_update",
    "tag_no_deletion",
    "tag_runner_can_create",
    "deploy_keys",
)
#: What no GitHub read can prove; listed on every verdict, verified or not.
BEYOND_GITHUB_API: Final[tuple[str, ...]] = (
    "github_administrator_can_change_rules_and_bypass",
    "rules_changed_between_last_check_and_the_push",
    "github_enforces_what_its_api_reports",
    "witness_authority_refs_not_on_github_ar7a_local",
    "collaborators_and_visibility_not_in_ar7c1",
    "integration_actor_id_is_the_app_id_assumed_per_section_9_7",
    "tag_and_branch_rule_enforcement_was_live_probed_once_on_2026_11_30_not_on_every_run",
    "whether_one_rulesets_bypass_escapes_another_is_undocumented",
)


class Actor(Frozen):
    """A ruleset bypass actor as GitHub names it; ``DeployKey`` has no id."""

    actor_type: ActorType
    actor_id: int | None

    @model_validator(mode="after")
    def _id(self) -> Self:
        if (self.actor_type == "DeployKey") != (self.actor_id is None):
            raise ValueError("only a DeployKey actor has no id")
        return self


class ProtectionExpectation(Frozen):
    """The reviewed configuration of §9.7 that GitHub must be shown to enforce."""

    repository: Literal["bartoszkobylinski/lovverk-forarbeider"] = (
        "bartoszkobylinski/lovverk-forarbeider"
    )
    #: Pinned when the owner creates the repository (FC9b); a renamed or
    #: recreated repository has another id.
    repository_id: int = Field(ge=1)
    owner_type: Literal["User", "Organization"]
    branch: Literal["main"] = "main"
    tag_prefix: Literal["forarbeider-attestation-"] = ATTESTATION_TAG_PREFIX
    path: Literal["A", "B"]
    runner: AppIdentity | None
    #: Exactly the actors that may update ``main`` (R-writers).
    writers: tuple[Actor, ...] = Field(min_length=1)
    #: The App whose read-only installation token made the observation.
    reader_app_id: int = Field(ge=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.path == "A") != (self.runner is not None):
            raise ValueError("path A names its runner App; path B names none")
        if self.runner is not None and self.runner.app_id == self.reader_app_id:
            raise ValueError("the reader App is never the runner App")
        if len(set(self.writers)) != len(self.writers):
            raise ValueError("a writer is listed twice")
        if (
            self.runner is not None
            and Actor(actor_type="Integration", actor_id=self.runner.app_id) not in self.writers
        ):
            raise ValueError("on path A the runner App is a writer")
        return self


class ApiResponse(Frozen):
    """One GitHub REST response exactly as read: the request path, status and JSON body."""

    path: NonBlank
    status: int = Field(ge=100, le=599)
    fetched_at: Instant
    body: Any = None


class Observation(Frozen):
    """Raw responses read in one pass, and when the pass ended; never a verdict."""

    schema_version: Literal[1] = 1
    record_type: Literal["github_protection_observation"] = "github_protection_observation"
    protection_version: Literal["github-protection/1"] = PROTECTION_VERSION
    observed_at: Instant
    responses: tuple[ApiResponse, ...]

    @model_validator(mode="after")
    def _one_per_path(self) -> Self:
        paths = [response.path for response in self.responses]
        if len(set(paths)) != len(paths):
            raise ValueError("a path is read once per observation")
        return self


class Requirement(Frozen):
    name: RequirementName
    status: RequirementStatus
    #: The rulesets this result rests on, by id.
    rulesets: tuple[int, ...] = ()
    reasons: tuple[NonBlank, ...] = ()

    @model_validator(mode="after")
    def _explained(self) -> Self:
        if (self.status == "pass") == bool(self.reasons):
            raise ValueError("a requirement has reasons exactly when it did not pass")
        return self


class RulesetSummary(Frozen):
    """One ruleset the verifier considered, as observed."""

    ruleset_id: int
    name: str
    target: str
    source_type: str
    source: str
    enforcement: str
    bypass_actors: tuple[Actor, ...] | None
    rule_types: tuple[str, ...]


class ProtectionVerdict(Frozen):
    """The verifier's result for one observation; its status follows from the requirements."""

    schema_version: Literal[1] = 1
    record_type: Literal["github_protection_verdict"] = "github_protection_verdict"
    protection_version: Literal["github-protection/1"] = PROTECTION_VERSION
    repository: NonBlank
    repository_id: int
    observed_at: Instant
    checked_at: Instant
    #: Fresh until then at most; a later decision needs a new observation.
    valid_until: Instant
    #: SHA-256 of the normalized configuration this verdict judged.
    configuration_sha256: Digest
    checked_refs: tuple[NonBlank, ...]
    rulesets: tuple[RulesetSummary, ...]
    requirements: tuple[Requirement, ...]
    missing: tuple[NonBlank, ...]
    contradictions: tuple[NonBlank, ...]
    beyond_github_api: tuple[NonBlank, ...] = BEYOND_GITHUB_API
    status: VerdictStatus

    @model_validator(mode="after")
    def _derived(self) -> Self:
        if tuple(r.name for r in self.requirements) != REQUIREMENTS:
            raise ValueError("a verdict judges every requirement, in order")
        if self.status != verdict_status(self.requirements, self.missing, self.contradictions):
            raise ValueError("the status follows from the requirements alone")
        return self


def verdict_status(
    requirements: tuple[Requirement, ...],
    missing: tuple[str, ...],
    contradictions: tuple[str, ...],
) -> VerdictStatus:
    """``unsafe`` on a failure; ``verified`` only with nothing unknown, missing or contradictory."""
    statuses = {requirement.status for requirement in requirements}
    if "fail" in statuses:
        return "unsafe"
    if statuses == {"pass"} and not missing and not contradictions:
        return "verified"
    return "incomplete"
