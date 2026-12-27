"""M9-2: the protection observer pointed at the GitHub pin repository (#738; M9 design §4).

AR7c-2's observer reads the publication repository; here the same observer
(its App with Administration: write used GET-only, its observation key, its
own witness log) reads the **pin repository**, whose bypass lists only it can
see. One pass, as AR7c-2's:

1. :func:`capture_pin` reads ``/repos/<pin>``, the ruleset list and every
   ruleset in full (bypass lists included), recording each response raw and
   the token grant without the token, into
   :class:`~lovspor.forarbeider.github_observation_models.ProtectionEvidence`
   checking :data:`~lovspor.forarbeider.pin_protection.PIN_PATTERN`;
2. the caller signs it (:func:`~lovspor.forarbeider.github_observer.sign`);
3. :func:`announce_pin` advances the pin repository's ``github-protection``
   log with the evidence digest, but only after judging it as a verifier
   will: genuine and in scope, and either the first observation, equal to the
   owner's declaration, or a renewal of the last pinned observation. Anything
   else is refused before the log moves, so a wrong observation is never
   pinned by this code.

Recorded fixtures and stub transports only in this repository; the owner runs
the observer (runbook R9).
"""

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any, NamedTuple

from lovspor.forarbeider import witness_checkpoint
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.github_observation import SignedEvidence, evidence_sha256
from lovspor.forarbeider.github_observation_models import ProtectionEvidence, RulesetIdentity
from lovspor.forarbeider.github_pin_authority import PinAccess, authorities, pinned_protection
from lovspor.forarbeider.github_pin_git import Get
from lovspor.forarbeider.github_protection_facts import READER_GRANT
from lovspor.forarbeider.github_protection_models import ApiResponse, Observation
from lovspor.forarbeider.pin_protection import (
    PIN_PATTERN,
    EvidenceContext,
    Observed,
    evidence_of,
    first,
    protection_of,
    renewed,
)
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.publication_path_b import Signer
from lovspor.forarbeider.witness_checkpoint import Witnessing


class PinObservationTarget(NamedTuple):
    """The pin repository the observer reads, and the observer App reading it."""

    repository: str
    repository_id: int
    observer: AppIdentity


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, f"pin_observation_{detail}")


def _ids(body: Any) -> list[int]:
    if not isinstance(body, list):
        return []
    return [e["id"] for e in body if isinstance(e, dict) and isinstance(e.get("id"), int)]


def observe_pin(
    repository: str, get: Get, grant: Mapping[str, Any], clock: Callable[[], datetime]
) -> Observation:
    """Every response the pin's protection needs, read once, raw, then stamped."""
    responses: list[ApiResponse] = []

    def read(path: str) -> Any:
        status, body = get(path)
        responses.append(ApiResponse(path=path, status=status, fetched_at=clock(), body=body))
        return body

    read(f"/repos/{repository}")
    for ruleset_id in _ids(read(f"/repos/{repository}/rulesets")):
        read(f"/repos/{repository}/rulesets/{ruleset_id}")
    tokenless = {key: value for key, value in grant.items() if key != "token"}
    responses.append(ApiResponse(path=READER_GRANT, status=200, fetched_at=clock(), body=tokenless))
    return Observation(observed_at=clock(), responses=tuple(responses))


def _identities(observation: Observation, repository: str) -> tuple[RulesetIdentity, ...]:
    prefix = f"/repos/{repository}/rulesets/"
    found = []
    for response in observation.responses:
        body = response.body
        if not response.path.startswith(prefix) or not isinstance(body, dict):
            continue
        ref_name = (body.get("conditions") or {}).get("ref_name") or {}
        found.append(
            RulesetIdentity(
                ruleset_id=int(body.get("id", 0)),
                name=str(body.get("name")),
                target=str(body.get("target")),
                source=str(body.get("source")),
                include=tuple(map(str, ref_name.get("include") or ())),
                exclude=tuple(map(str, ref_name.get("exclude") or ())),
                updated_at=str(body.get("updated_at")),
            )
        )
    return tuple(sorted(found, key=lambda r: r.ruleset_id))


def capture_pin(
    target: PinObservationTarget,
    reading: tuple[Get, Mapping[str, Any]],
    clock: Callable[[], datetime],
    numbering: tuple[int, str],
) -> ProtectionEvidence:
    """Read the pin repository once; the evidence under ``numbering`` (sequence, nonce)."""
    get, grant = reading
    started = clock()
    observation = observe_pin(target.repository, get, grant, clock)
    sequence, nonce = numbering
    return ProtectionEvidence(
        repository=target.repository,
        repository_id=target.repository_id,
        observer=target.observer,
        credential_scope=dict((grant.get("permissions") or {}).items()),
        sequence=sequence,
        nonce=nonce,
        started_at=started,
        ended_at=observation.observed_at,
        checked_refs=(PIN_PATTERN,),
        rulesets=_identities(observation, target.repository),
        observation=observation,
    )


def admitted(access: PinAccess, signed: SignedEvidence, now: datetime) -> int:
    """The sequence the evidence takes, when a verifier would accept it there.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: pin_observation_<reason>``.
        PinAuthorityUnavailableError: the pin repository cannot be read.
    """
    found = pinned_protection(access, now)
    if isinstance(found, str):
        raise _refused(found)
    declaration, observed = found
    sequence = len(observed) + 1
    context = EvidenceContext(access.protection.root, access.observer, declaration)
    evidence = evidence_of(context, signed, (sequence, evidence_sha256(signed.data)))
    if isinstance(evidence, str):
        raise _refused(evidence)
    protection = protection_of(evidence)
    if isinstance(protection, str):
        raise _refused(protection)
    later = Observed(evidence, protection)
    reason = first(later, declaration) if not observed else renewed(observed[-1], later)
    if reason is not None:
        raise _refused(reason)
    return sequence


def announce_pin(
    anchor: Witnessing, witness: Signer, signed: SignedEvidence, access: PinAccess
) -> int:
    """Pin the evidence in the pin repository's protection log; the sequence it now pins.

    ``anchor`` is that log, read through ``access``; the evidence is judged
    first (:func:`admitted`) and the log never moves for one a verifier
    would refuse.

    Raises:
        ForarbeiderRefusedError: another log, or an observation refused as above.
    """
    if anchor.log != access.protection:
        raise _refused("anchor_is_not_the_pin_repositorys_protection_log")
    sequence = admitted(access, signed, anchor.at)
    pinned = anchor._replace(github=authorities(access))
    outcome = witness_checkpoint.advance(pinned, witness, evidence_sha256(signed.data))
    if outcome.checkpoint.sequence != sequence:
        raise _refused(f"pinned_at_sequence_{outcome.checkpoint.sequence}_not_{sequence}")
    return sequence
