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

**Fresh at the mutation itself.** A passed recheck is a read valid for at
most :data:`~lovspor.forarbeider.github_protection_models.OBSERVATION_FRESH_SECONDS`.
After it the engine still keeps the record (fsync), proves the sandbox, builds
the payload and the transport, and none of that has an upper bound in time. So
the pass carries its bound (:class:`Gate`): the verdict's ``valid_until`` and,
when a runner report was judged, its end plus the same window. Immediately
before the post or the push, :func:`expired_at_send` reads the engine clock
again; past the bound (or before the check), nothing is sent and the attempt
is ``refused`` with :data:`EXPIRED`. No new window is invented.

**What it does not do.** No read is atomic with the push: a change between
this read and the mutation is not seen (a TOCTOU window remains, as AR7c-3
says). After-send verification (A7, B10) is audit and recovery, and never
turns a sent mutation into an unpublished one.
"""

import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider import (
    github_recheck,
    publication_attempts,
    publication_path_a,
    publication_repository_settings,
)
from lovspor.forarbeider.github_observation_models import SignedProtectionVerdict
from lovspor.forarbeider.github_protection_models import OBSERVATION_FRESH_SECONDS
from lovspor.forarbeider.github_runner_identity_models import RunnerIdentityReport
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
    from lovspor.forarbeider.withdrawal_authorize import WithdrawalAuthorizationEvidence
    from lovspor.forarbeider.withdrawal_execute import WithdrawalExecutionRequest

FOLDER: Final = "pre-mutation-rechecks"
#: The first reason of a ``refused`` attempt the recheck stopped before sending.
REFUSED: Final = "pre_mutation_recheck_refused"
#: The first reason of a ``refused`` attempt whose passed recheck expired before the send.
EXPIRED: Final = "pre_mutation_recheck_expired"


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
    #: The end of the accepted reads' freshness; ``None`` unless the check passed with a bound.
    valid_until: Instant | None


class Gate(NamedTuple):
    """The recheck's answer: why not to send, or until when its pass holds (engine clock)."""

    refused: tuple[str, ...]
    checked_at: datetime | None = None
    valid_until: datetime | None = None


class BeforeSend(NamedTuple):
    """What the recheck needs: the offer, the attempt, and where its record is kept."""

    offer: ProtectionOffer | None
    claim: SettingsClaim
    workspace: Path
    authorization_sha256: str
    at: datetime


def recheck_attempt(
    request: "ExecutionRequest | WithdrawalExecutionRequest",
    evidence: "AuthorizationEvidence | WithdrawalAuthorizationEvidence",
    at: datetime,
) -> Gate:
    """:func:`recheck_before_send` for the attempt ``evidence`` authorized, at the engine's ``at``.

    The settings, offer and workspace are the request's; the attempt and
    transaction are the sealed evidence's, so the challenge is the one
    authorization used. A release's send and a withdrawal's (FC9 slice 2) pass
    the same gate.
    """
    inputs = request.inputs
    claim = SettingsClaim(inputs.settings, evidence.attempt_id, evidence.transaction_id)
    digest = evidence_digest(evidence)
    return recheck_before_send(BeforeSend(inputs.protection, claim, request.workspace, digest, at))


def recheck_before_send(before: BeforeSend) -> Gate:
    """The engine's new read; :attr:`Gate.refused` is empty only when it passed, with a bound.

    Raises:
        ForarbeiderRefusedError: ``corpus_tree_mismatch: attempts`` when this
            attempt was already rechecked (an attempt is rechecked once), or its
            folder is unsafe. Nothing is sent.
    """
    check, verdict = publication_repository_settings.judged(before.offer, before.claim)
    valid_until = _valid_until(before.offer, verdict) if check.status == "passed" else None
    record = PreMutationRecheck(
        attempt_id=before.claim.attempt_id,
        transaction_id=before.claim.transaction_id,
        path=before.claim.settings.path,
        authorization_sha256=before.authorization_sha256,
        recorded_at=before.at,
        check=check,
        verdict=verdict,
        valid_until=valid_until,
    )
    _keep(before.workspace, record)
    return _gate(record)


def _gate(record: PreMutationRecheck) -> Gate:
    """Go ahead only on a pass bounded in time; anything else refuses."""
    check, verdict, valid_until = record.check, record.verdict, record.valid_until
    if check.status != "passed":
        return Gate((REFUSED, f"{check.name}:{check.status}", *check.reasons))
    if verdict is None or valid_until is None:
        unbounded = "the accepted reads carry no freshness bound"
        return Gate((REFUSED, f"{check.name}:passed", unbounded))
    return Gate((), verdict.checked_at, valid_until)


def expired_at_send(gate: Gate) -> tuple[str, ...]:
    """Why the passed recheck no longer holds now, on the engine clock; empty while it does.

    Called immediately before A6's post and B9's push, after everything else.
    Fresh means ``checked_at <= now <= valid_until``, as when the read was judged.
    """
    now = github_recheck._CLOCK()
    start, end = gate.checked_at, gate.valid_until
    if start is not None and end is not None and start <= now <= end:
        return ()
    bound = "none" if gate.valid_until is None else gate.valid_until.isoformat()
    return (EXPIRED, f"engine clock {now.isoformat()} is outside checked_at..valid_until {bound}")


def unsent_if_expired(gate: Gate) -> publication_path_a.Sent | None:
    """The ``refused`` send of an expired read, or ``None`` to go ahead with A6/B9."""
    stale = expired_at_send(gate)
    return publication_path_a.Sent("refused", None, stale) if stale else None


def _valid_until(
    offer: ProtectionOffer | None, verdict: SignedProtectionVerdict | None
) -> datetime | None:
    """The earliest end of freshness among the reads the pass rests on.

    The verdict's ``valid_until`` ends the evidence's window; the engine's own
    send read is no older than the evidence, so its window ends no earlier. A
    runner report, when one was judged, ends its own window.
    """
    if verdict is None or verdict.valid_until is None:
        return None
    ends = [verdict.valid_until]
    report = None if offer is None else offer.runner_report
    if report is not None:
        try:
            ended = RunnerIdentityReport.model_validate_json(report.data).ended_at
        except ValidationError:
            return None
        ends.append(ended + timedelta(seconds=OBSERVATION_FRESH_SECONDS))
    return min(ends)


def _keep(workspace: Path, record: PreMutationRecheck) -> None:
    folder = workspace / FOLDER
    if not os.path.lexists(folder):
        folder.mkdir(mode=0o700)
    data = canonical_text(record).encode()
    publication_attempts.create_once(folder, f"{record.attempt_id}.json", data)
