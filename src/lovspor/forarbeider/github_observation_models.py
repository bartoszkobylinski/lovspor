"""AR7c-2 contracts: owner-signed GitHub protection evidence and its verdict (#1046, #738).

AR7c-1 cannot prove who may bypass a ruleset. GitHub shows ``bypass_actors``
only to a caller with write access to the ruleset, and the verifier's reader
is read-only by contract. AR7c-2 adds a **protection observer**:

- the owner operates it, off the publishing runner;
- it reads with Administration: write, the minimum GitHub requires to show
  bypass lists;
- it signs what it read in its own namespace,
  :data:`~lovspor.forarbeider.policy_trust.OBSERVATION_NAMESPACE`, with a key
  of its own trust-root role (``protection_observer``). That key is never the
  owner's policy key, the bot's or a witness's;
- it announces the evidence digest in a witness log of its own, which gives
  the durable anchor below.

**Evidence** (:class:`ProtectionEvidence`, ``github-protection-evidence/2``)
carries:

- the repository's numeric id and full name;
- the checked refs, and the rulesets' identities and ref patterns;
- the raw REST responses, bypass lists included;
- when the reading started and ended;
- the observer App, and the permissions of the token that read;
- a nonce, and the sequence this evidence takes in the observer's log.

Version 2 (AR7c-4A, #1071) no longer holds the runner's installation pages,
which the observer's installation token cannot read. Version 1 is refused by
name.

Its digest is the SHA-256 of its canonical bytes. It holds no token or other
secret: a token-shaped key or value refuses the record.

**What a signature proves.** That the observer reported these responses. Not
that GitHub enforced them.

**The anchor.** The engine-selected witness log for the publication
repository and purpose :data:`ANCHOR_PURPOSE` (AR7a, AR7b-1) must pin a
checkpoint whose sequence is the evidence's and whose entry is its digest.

- An older evidence is superseded (replay, rollback).
- Another evidence under the same sequence is equivocation.
- Without a selected log there is no anchor, and the verdict is
  ``incomplete``.

A timestamp or a nonce alone never stands in for this.
"""

import re
from datetime import timedelta
from typing import Any, Final, Literal, Self

from pydantic import Field, model_validator

from lovspor.forarbeider.github_protection_models import (
    Observation,
    ProtectionExpectation,
    Requirement,
    RequirementName,
    RulesetSummary,
    verdict_status,
)
from lovspor.forarbeider.github_runner_identity_models import RUNNER_BEYOND
from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.version_models import Digest, Frozen, NonBlank

EVIDENCE_VERSION: Final = "github-protection-evidence/2"
#: Retired: its path-A observations held runner pages an installation token cannot
#: read (#1071). Such evidence is refused by name, never reinterpreted.
RETIRED_EVIDENCE_VERSIONS: Final = frozenset({"github-protection-evidence/1"})
#: The purpose of the observer's witness log in the engine's log registry.
ANCHOR_PURPOSE: Final = "github_protection"
#: The token scope that shows bypass lists, and nothing more.
OBSERVER_SCOPE: Final = {"administration": "write", "metadata": "read"}
#: The longest a reading may take, from its first request to its last.
MAX_READING_SECONDS: Final = 120
SIGNED_REQUIREMENTS: Final[tuple[RequirementName, ...]] = (
    "evidence_signature",
    "evidence_canonical",
    "evidence_scope",
    "observer_privilege",
    "evidence_window",
    "evidence_anchor",
    "observation_complete",
    "observation_fresh",
    "repository_identity",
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
    "send_recheck",
)
SIGNED_BEYOND: Final[tuple[str, ...]] = (
    "the_signature_proves_what_the_observer_reported_not_what_github_enforced",
    "github_administrator_can_change_rules_and_bypass_after_the_observation",
    "rules_changed_between_the_send_recheck_and_the_push",
    "bypass_only_changes_are_invisible_to_the_read_only_send_recheck",
    "the_send_read_is_authenticated_by_tls_to_api_github_com_not_signed_by_github",
    "the_observer_clock_dates_the_evidence_only_the_anchor_orders_it",
    "integration_actor_id_is_the_app_id_assumed_per_section_9_7",
    "tag_and_branch_rule_enforcement_was_live_probed_once_on_2026_11_30_not_on_every_run",
    *RUNNER_BEYOND,
)
_SECRET_KEYS: Final = frozenset(
    {"token", "access_token", "refresh_token", "authorization", "private_key", "client_secret"}
)
_SECRET_VALUE: Final = re.compile(
    r"^(ghs|ghp|gho|ghu|ghr|github_pat)_|-----BEGIN [A-Z ]*PRIVATE KEY"
)


def _secrets(value: Any, path: str = "$") -> list[str]:
    """Where a token-shaped key or value sits in ``value``."""
    if isinstance(value, dict):
        found = [f"{path}.{key}" for key in value if str(key).lower() in _SECRET_KEYS]
        return found + [hit for k, v in value.items() for hit in _secrets(v, f"{path}.{k}")]
    if isinstance(value, list):
        return [hit for i, item in enumerate(value) for hit in _secrets(item, f"{path}[{i}]")]
    return [path] if isinstance(value, str) and _SECRET_VALUE.search(value) else []


class RulesetIdentity(Frozen):
    """One ruleset the observer read, by identity and ref patterns."""

    ruleset_id: int
    name: str
    target: str
    source: str
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    updated_at: str


class ProtectionEvidence(Frozen):
    """What the observer read, signed by it; never a verdict."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_github_protection_evidence"] = (
        "forarbeider_github_protection_evidence"
    )
    evidence_version: Literal["github-protection-evidence/2"] = EVIDENCE_VERSION
    repository: NonBlank
    repository_id: int = Field(ge=1)
    observer: AppIdentity
    credential_scope: dict[str, str]
    sequence: int = Field(ge=1)
    nonce: Digest
    started_at: Instant
    ended_at: Instant
    checked_refs: tuple[NonBlank, ...]
    rulesets: tuple[RulesetIdentity, ...]
    observation: Observation

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if not self.started_at <= self.ended_at == self.observation.observed_at:
            raise ValueError("the reading ends when the observation does, after it started")
        if any(
            not self.started_at <= r.fetched_at <= self.ended_at for r in self.observation.responses
        ):
            raise ValueError("every response was read between start and end")
        if self.ended_at - self.started_at > timedelta(seconds=MAX_READING_SECONDS):
            raise ValueError("a reading takes at most MAX_READING_SECONDS")
        found = _secrets(self.model_dump(mode="json"))
        if found:
            raise ValueError(f"evidence never holds a secret: {found[:3]}")
        return self


class ObservationExpectation(Frozen):
    """The reviewed observer, beside AR7c-1's reviewed protection configuration.

    The observer is the reader whose observation is judged. AR7c-1's
    expectation already refuses a reader that is the runner, so the observer
    is never the runner.
    """

    protection: ProtectionExpectation
    observer: AppIdentity

    @model_validator(mode="after")
    def _apart(self) -> Self:
        if self.protection.reader_app_id != self.observer.app_id:
            raise ValueError("the observer is the reader whose observation is judged")
        return self


class SignedProtectionVerdict(Frozen):
    """The verdict on one signed evidence; its status follows from its requirements."""

    schema_version: Literal[1] = 1
    record_type: Literal["github_signed_protection_verdict"] = "github_signed_protection_verdict"
    repository: NonBlank
    repository_id: int
    evidence_sha256: Digest | None
    sequence: int | None
    observed_at: Instant | None
    checked_at: Instant
    valid_until: Instant | None
    rulesets: tuple[RulesetSummary, ...]
    requirements: tuple[Requirement, ...]
    missing: tuple[NonBlank, ...]
    contradictions: tuple[NonBlank, ...]
    beyond_github_api: tuple[NonBlank, ...] = SIGNED_BEYOND
    status: Literal["verified", "unsafe", "incomplete"]

    @model_validator(mode="after")
    def _derived(self) -> Self:
        if tuple(r.name for r in self.requirements) != SIGNED_REQUIREMENTS:
            raise ValueError("a signed verdict judges every requirement, in order")
        if self.status != verdict_status(self.requirements, self.missing, self.contradictions):
            raise ValueError("the status follows from the requirements alone")
        return self
