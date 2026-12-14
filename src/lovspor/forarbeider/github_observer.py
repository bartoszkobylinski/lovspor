"""AR7c-2: the owner-operated protection observer, which reads, signs and announces (#1046).

The observer is not the publishing runner. It holds three things the runner
never sees:

- a GitHub App installation token scoped to exactly Administration: write and
  Metadata: read on the publication repository. GitHub shows ``bypass_actors``
  only to a caller that can write the ruleset, so less is not enough. It uses
  only GET requests, through AR7c-1's reader;
- its signing key, in the trust root under the ``protection_observer`` role;
- its witness-log key, an ``anchor_witness`` key named in its log's
  owner-signed bootstrap.

One pass:

1. read every response through
   :func:`~lovspor.forarbeider.github_protection_reader.observe`, recording the
   token grant without the token;
2. build :class:`~lovspor.forarbeider.github_observation_models.ProtectionEvidence`
   with the next sequence of its own log;
3. sign the canonical bytes in
   :data:`~lovspor.forarbeider.policy_trust.OBSERVATION_NAMESPACE`;
4. advance its log with the evidence digest (AR7a compare-and-swap).

A crash between steps 3 and 4 leaves the evidence unanchored, and an
unanchored evidence is never ``verified``. A rerun reads again and takes
the next sequence.

This PR runs the observer only against recorded fixtures and local bare
authorities. Its production deployment is an owner act, and nothing here
creates it.
"""

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any, Protocol

from lovspor.forarbeider import witness_checkpoint
from lovspor.forarbeider.github_observation import (
    SignedEvidence,
    evidence_bytes,
    evidence_sha256,
    identities,
)
from lovspor.forarbeider.github_observation_models import (
    ObservationExpectation,
    ProtectionEvidence,
)
from lovspor.forarbeider.github_protection_facts import facts_of
from lovspor.forarbeider.github_protection_reader import Get, observe
from lovspor.forarbeider.github_protection_rules import main_ref, tags
from lovspor.forarbeider.policy_trust import OBSERVATION_NAMESPACE
from lovspor.forarbeider.witness_checkpoint import Witnessing
from lovspor.forarbeider.witness_log_registry import require_selected


class Signer(Protocol):
    def sign(self, payload: bytes, namespace: str) -> bytes: ...


def next_sequence(anchor: Witnessing) -> int:
    """One past the sequence the observer's selected log pins now."""
    return require_selected(anchor).checkpoint.sequence + 1


def capture(
    expectation: ObservationExpectation,
    reading: tuple[Get, Mapping[str, Any]],
    clock: Callable[[], datetime],
    numbering: tuple[int, str],
) -> ProtectionEvidence:
    """Read once and record the evidence under ``numbering`` (sequence, nonce)."""
    get, grant = reading
    started = clock()
    observation = observe(expectation.protection, get, grant, clock)
    facts = facts_of(observation, expectation.protection)
    sequence, nonce = numbering
    return ProtectionEvidence(
        repository=expectation.protection.repository,
        repository_id=expectation.protection.repository_id,
        observer=expectation.observer,
        credential_scope=dict((grant.get("permissions") or {}).items()),
        sequence=sequence,
        nonce=nonce,
        started_at=started,
        ended_at=observation.observed_at,
        checked_refs=(main_ref(facts).prefix, f"{tags(facts).prefix}<commit>"),
        rulesets=identities(facts),
        observation=observation,
    )


def sign(evidence: ProtectionEvidence, signer: Signer) -> SignedEvidence:
    data = evidence_bytes(evidence)
    return SignedEvidence(data, signer.sign(data, OBSERVATION_NAMESPACE))


def announce(anchor: Witnessing, witness: Any, signed: SignedEvidence) -> int:
    """Advance the observer's log with the evidence digest; the sequence it now pins."""
    outcome = witness_checkpoint.advance(anchor, witness, evidence_sha256(signed.data))
    return outcome.checkpoint.sequence
