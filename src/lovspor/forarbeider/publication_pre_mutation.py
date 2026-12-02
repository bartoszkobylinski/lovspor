"""AR7c-6: the engine's GitHub recheck immediately before A6 and B9 (#1046, #738; §9.9).

AR7c-5 judged ``ar7_repository_settings`` at authorization (step 5) only.
Protection changed after that, before the mutation, was never read. AR7c-3's
contract says the recheck also runs immediately before A6
(``createCommitOnBranch``) and B9 (``git push``), on a read of at most 120 s,
reused from nothing. This module is that recheck, and only that.

:func:`recheck_before_send` calls
:func:`~lovspor.forarbeider.publication_repository_settings.judged` anew, so
the engine:

- reads GitHub itself over its pinned reader, with its own clock;
- judges the offered evidence and the runner's signed report against the owner
  approval it loads;
- uses the same challenge as at authorization
  (:func:`~lovspor.forarbeider.github_runner_identity.runner_challenge` of this
  attempt and transaction).

Nothing a caller supplies is a verdict: the authorization's sealed check is
never read here.

**Never waived.** Only ``passed`` lets the send go ahead. ``failed`` and
``unavailable`` refuse, in a simulation too. So path B, whose runner identity
stays ``unknown`` (its publisher is not a GitHub App), and an engine without a
reader configuration (the shipped state) never send.

**Separate evidence.** Each recheck is kept once, under the attempt's id, in
``pre-mutation-rechecks/``, beside (never inside) the authorization evidence
that ``source-evidence/`` holds. The record holds the check, the verdict it
rests on, the authorization digest it follows and the time.

**What it does not do.** No read is atomic with the push: a change between
this read and the mutation is not seen (a TOCTOU window remains, as AR7c-3
says). After-send verification (A7, B10) is audit and recovery, and never
turns a sent mutation into an unpublished one.
"""

import os
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, NamedTuple

from lovspor.forarbeider import publication_attempts, publication_repository_settings
from lovspor.forarbeider.github_observation_models import SignedProtectionVerdict
from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.publication_execution_models import (
    AuthorizationCheck,
    AuthorizationEvidence,
    evidence_digest,
)
from lovspor.forarbeider.publication_repository_settings import ProtectionOffer, SettingsClaim
from lovspor.forarbeider.version_models import Digest, Frozen, canonical_text

if TYPE_CHECKING:
    from lovspor.forarbeider.publication_execute import ExecutionRequest

FOLDER: Final = "pre-mutation-rechecks"
#: The first reason of a ``refused`` attempt the recheck stopped before sending.
REFUSED: Final = "pre_mutation_recheck_refused"


class PreMutationRecheck(Frozen):
    """One attempt's recheck immediately before its mutation, kept once."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_pre_mutation_recheck"] = "forarbeider_pre_mutation_recheck"
    attempt_id: Digest
    transaction_id: Digest
    path: Literal["A", "B"]
    #: The authorization evidence this recheck follows; never its result.
    authorization_sha256: Digest
    recorded_at: Instant
    check: AuthorizationCheck
    verdict: SignedProtectionVerdict | None


class BeforeSend(NamedTuple):
    """What the recheck needs: the offer, the attempt, and where its record is kept."""

    offer: ProtectionOffer | None
    claim: SettingsClaim
    workspace: Path
    authorization_sha256: str
    at: datetime


def recheck_attempt(
    request: "ExecutionRequest", evidence: AuthorizationEvidence, at: datetime
) -> tuple[str, ...]:
    """:func:`recheck_before_send` for the attempt ``evidence`` authorized, at the engine's ``at``.

    The settings, offer and workspace are the request's; the attempt and
    transaction are the sealed evidence's, so the challenge is the one
    authorization used.
    """
    inputs = request.inputs
    claim = SettingsClaim(inputs.settings, evidence.attempt_id, evidence.transaction_id)
    digest = evidence_digest(evidence)
    return recheck_before_send(BeforeSend(inputs.protection, claim, request.workspace, digest, at))


def recheck_before_send(before: BeforeSend) -> tuple[str, ...]:
    """Why the mutation must not be sent now; empty only when the engine's new read passed.

    Raises:
        ForarbeiderRefusedError: ``corpus_tree_mismatch: attempts`` when this
            attempt was already rechecked (an attempt is rechecked once), or its
            folder is unsafe. Nothing is sent.
    """
    check, verdict = publication_repository_settings.judged(before.offer, before.claim)
    record = PreMutationRecheck(
        attempt_id=before.claim.attempt_id,
        transaction_id=before.claim.transaction_id,
        path=before.claim.settings.path,
        authorization_sha256=before.authorization_sha256,
        recorded_at=before.at,
        check=check,
        verdict=verdict,
    )
    _keep(before.workspace, record)
    if check.status == "passed":
        return ()
    return (REFUSED, f"{check.name}:{check.status}", *check.reasons)


def _keep(workspace: Path, record: PreMutationRecheck) -> None:
    folder = workspace / FOLDER
    if not os.path.lexists(folder):
        folder.mkdir(mode=0o700)
    data = canonical_text(record).encode()
    publication_attempts.create_once(folder, f"{record.attempt_id}.json", data)
