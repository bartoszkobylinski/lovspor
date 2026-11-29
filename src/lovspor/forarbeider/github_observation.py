"""AR7c-2: the independent verifier of owner-signed GitHub protection evidence (#1046).

:func:`verify_signed` judges one signed
:class:`~lovspor.forarbeider.github_observation_models.ProtectionEvidence`. A
verdict is ``verified`` only when every requirement passes.

**The evidence itself:**

- ``evidence_signature``: a key the engine-pinned trust root lists for
  :data:`~lovspor.forarbeider.policy_trust.OBSERVATION_NAMESPACE` signed exactly
  these bytes, valid and not revoked at the time the reading ended, **and** the
  key is bound to the expected observer App. Three things stay distinct here:

  - the observer *role*, which any observation key has;
  - the approved observer *identity*, the reviewed App in the expectation;
  - the authorized signing *key*, a key whose reviewed trust-root principal
    is ``observer-app-<that App's id>``, optionally with a ``.<label>`` suffix
    for rotation.

  The binding comes from the engine-pinned trust root, never from the
  evidence, a runtime lookup or the witness store. A key whose principal names
  another App, or no App, signs nothing for this observer;
- ``evidence_canonical``: the bytes are the record's canonical form;
- ``evidence_scope``: the reviewed repository (id and name), the reviewed
  observer App (never the runner), the reviewed refs, and ruleset identities
  that are exactly the ones in the raw responses;
- ``observer_privilege``: the token scope is exactly
  :data:`~lovspor.forarbeider.github_observation_models.OBSERVER_SCOPE`, the
  raw grant says the same, and every ruleset's bypass list was shown. Less
  cannot see bypass lists; more is not needed;
- ``evidence_window``: judged within the freshness window after the reading.

**The anchor** (``evidence_anchor``). The engine-selected witness log for the
repository and :data:`~lovspor.forarbeider.github_observation_models.ANCHOR_PURPOSE`
(AR7a pin, AR7b-1 registry) must pin the evidence's sequence with its digest
as the entry:

- an older sequence is superseded, which is replay or rollback;
- the same sequence with another digest is equivocation;
- no selected log is ``unknown``, and the verdict is never ``verified``.

**The rules.** AR7c-1's own requirements
(:func:`~lovspor.forarbeider.github_protection.rule_requirements`) run on the
signed raw responses. A missing or unparseable bypass list, or an
unknown actor type, is ``unknown``.

**Send recheck** (``send_recheck``). The runner's own read-only observation,
made just before the publication mutation, must show the same rulesets and
effective rules, bypass lists aside, which a read-only reader is not shown.
A change since the capture denies.

**The send observation has no provenance.** ``Judging.send`` is an
:class:`~lovspor.forarbeider.github_protection_models.Observation` the caller
hands in. Nothing proves that GitHub produced it, or when: a caller can supply
any consistent read-only observation, such as a copy of an earlier read, and
``send_recheck`` passes. It guards an honest engine against rules that
changed after the capture, not a dishonest caller, and every verdict names
that gap. Future authorization integration must read it itself, inside
authorization, through the engine's own read-only GET transport and
credential, never from a caller, and bind the attempt to that read. Until
then ``ar7_repository_settings`` stays ``unavailable``.

What stays open, and is named on every verdict:

- a change between that recheck and the push;
- a GitHub administrator, at any time;
- whether GitHub enforced what it reported.

Nothing here accepts a verdict from a caller. :func:`require_signed_verified`
recomputes the verdict from the signed bytes.
"""

import re
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Final, NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.github_observation_models import (
    ANCHOR_PURPOSE,
    OBSERVER_SCOPE,
    SIGNED_REQUIREMENTS,
    ObservationExpectation,
    ProtectionEvidence,
    RulesetIdentity,
    SignedProtectionVerdict,
)
from lovspor.forarbeider.github_protection import rule_requirements
from lovspor.forarbeider.github_protection_facts import (
    Facts,
    bypass_of,
    facts_of,
    rules_sha256,
    summary,
)
from lovspor.forarbeider.github_protection_models import (
    OBSERVATION_FRESH_SECONDS,
    Observation,
    Requirement,
    RequirementName,
    verdict_status,
)
from lovspor.forarbeider.github_protection_rules import main_ref, tags
from lovspor.forarbeider.policy_trust import (
    OBSERVATION_NAMESPACE,
    SignedBytes,
    TrustRoot,
    check_signature,
)
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_checkpoint import Witnessing
from lovspor.forarbeider.witness_checkpoint_models import Checkpoint
from lovspor.forarbeider.witness_log_registry import require_selected

#: The reviewed binding of an observation key to one observer App: the key's
#: principal in the engine-pinned trust root, ``observer-app-<app id>``, or with a
#: ``.<label>`` suffix for another key of the same App (rotation).
OBSERVER_PRINCIPAL: Final = re.compile(r"^observer-app-([1-9][0-9]{0,18})(?:\.[a-z0-9-]{1,32})?$")


class SignedEvidence(NamedTuple):
    """The evidence's exact bytes and the observer's detached signature over them."""

    data: bytes
    signature: bytes


class Judging(NamedTuple):
    """Everything one verdict depends on; nothing in it carries a result."""

    signed: SignedEvidence
    root: TrustRoot
    expectation: ObservationExpectation
    #: The engine-selected observer log; ``None`` where none exists (production today).
    anchor: Witnessing | None
    #: The runner's read-only observation just before the send; ``None`` when not made.
    send: Observation | None
    now: datetime


def _pass(name: RequirementName, rulesets: tuple[int, ...] = ()) -> Requirement:
    return Requirement(name=name, status="pass", rulesets=rulesets)


def _not(name: RequirementName, status: str, *reasons: str) -> Requirement:
    return Requirement(name=name, status=status, reasons=reasons)  # type: ignore[arg-type]


def bound_app(principal: str) -> int | None:
    """The observer App a trust-root principal binds its key to; ``None`` for no App."""
    match = OBSERVER_PRINCIPAL.fullmatch(principal)
    return int(match.group(1)) if match else None


def signature(judging: Judging, evidence: ProtectionEvidence) -> Requirement:
    """A key the pinned root lists for observations, bound by its principal to the expected App."""
    name: RequirementName = "evidence_signature"
    if judging.root.origin != "engine_pinned":
        return _not(name, "unknown", "trust root not engine-pinned")
    signed = SignedBytes(judging.signed.data, judging.signed.signature)
    check = check_signature(judging.root, signed, OBSERVATION_NAMESPACE, evidence.ended_at)
    if not check.verified or check.entry is None:
        return _not(name, "fail", check.reason)
    bound, expected = bound_app(check.entry.principal), judging.expectation.observer.app_id
    if bound is None:
        return _not(name, "fail", "signing key is bound to no observer App")
    if bound != expected:
        return _not(name, "fail", f"signing key bound to observer-app-{bound}, not {expected}")
    return _pass(name)


def canonical(judging: Judging, evidence: ProtectionEvidence) -> Requirement:
    if judging.signed.data != canonical_text(evidence).encode():
        return _not("evidence_canonical", "fail", "evidence bytes are not canonical")
    return _pass("evidence_canonical")


def identities(facts: Facts) -> tuple[RulesetIdentity, ...]:
    """The ruleset identities and ref patterns in the raw responses, by id."""
    found = []
    for ruleset in sorted(facts.rulesets, key=lambda r: r["id"]):
        ref_name = (ruleset.get("conditions") or {}).get("ref_name") or {}
        found.append(
            RulesetIdentity(
                ruleset_id=ruleset["id"],
                name=str(ruleset.get("name")),
                target=str(ruleset.get("target")),
                source=str(ruleset.get("source")),
                include=tuple(map(str, ref_name.get("include") or ())),
                exclude=tuple(map(str, ref_name.get("exclude") or ())),
                updated_at=str(ruleset.get("updated_at")),
            )
        )
    return tuple(found)


def scope(judging: Judging, evidence: ProtectionEvidence, facts: Facts) -> Requirement:
    name: RequirementName = "evidence_scope"
    expected = judging.expectation
    refs = (main_ref(facts).prefix, f"{tags(facts).prefix}<commit>")
    observed = {
        "repository": evidence.repository,
        "repository_id": evidence.repository_id,
        "observer": evidence.observer,
        "checked_refs": evidence.checked_refs,
        "rulesets": evidence.rulesets,
    }
    wanted = {
        "repository": expected.protection.repository,
        "repository_id": expected.protection.repository_id,
        "observer": expected.observer,
        "checked_refs": refs,
        "rulesets": identities(facts),
    }
    reasons = [f"{key} is not the reviewed one" for key in wanted if observed[key] != wanted[key]]
    return _not(name, "fail", *reasons) if reasons else _pass(name)


def privilege(evidence: ProtectionEvidence, facts: Facts) -> Requirement:
    """Exactly the scope that shows bypass lists; the raw grant agrees; every list was shown."""
    name: RequirementName = "observer_privilege"
    granted = (facts.reader_grant or {}).get("permissions")
    reasons = []
    if evidence.credential_scope != OBSERVER_SCOPE:
        reasons.append(f"observer scope {evidence.credential_scope!r}, not {OBSERVER_SCOPE!r}")
    if granted != evidence.credential_scope:
        reasons.append("the recorded grant does not match the stated scope")
    hidden = [r["id"] for r in facts.rulesets if bypass_of(r) is None]
    reasons += [f"ruleset {i}: bypass actors not shown or not understood" for i in hidden]
    return _not(name, "fail", *reasons) if reasons else _pass(name)


def window(judging: Judging, evidence: ProtectionEvidence) -> Requirement:
    ended, limit = evidence.ended_at, timedelta(seconds=OBSERVATION_FRESH_SECONDS)
    if not ended <= judging.now <= ended + limit:
        return _not("evidence_window", "fail", f"read until {ended.isoformat()}, judged later")
    return _pass("evidence_window")


def anchored(judging: Judging, evidence: ProtectionEvidence) -> Requirement:
    """The selected observer log pins exactly this evidence at exactly its sequence."""
    name: RequirementName = "evidence_anchor"
    if judging.anchor is None:
        return _not(name, "unknown", "no durable anchor: no observer log is selected")
    try:
        selected = require_selected(judging.anchor)
    except ForarbeiderRefusedError as error:
        return _not(name, "unknown", f"anchor not current: {error.detail}")
    if (selected.repository, selected.purpose) != (evidence.repository, ANCHOR_PURPOSE):
        return _not(name, "fail", "the anchor log is not this repository's observer log")
    return _against_pin(selected.checkpoint, evidence, evidence_sha256(judging.signed.data))


def _against_pin(pinned: Checkpoint, evidence: ProtectionEvidence, digest: str) -> Requirement:
    name: RequirementName = "evidence_anchor"
    if (pinned.sequence, pinned.entry_sha256) == (evidence.sequence, digest):
        return _pass(name)
    if pinned.sequence == evidence.sequence:
        return _not(
            name, "fail", f"equivocation: sequence {pinned.sequence} anchors other evidence"
        )
    if evidence.sequence < pinned.sequence:
        return _not(name, "fail", f"superseded: the anchor is at sequence {pinned.sequence}")
    return _not(name, "unknown", f"not anchored yet: the anchor is at sequence {pinned.sequence}")


def send_recheck(judging: Judging, facts: Facts) -> Requirement:
    """Just before the send, a read-only reader sees the same rules as the observer did."""
    name: RequirementName = "send_recheck"
    send = judging.send
    if send is None:
        return _not(name, "unknown", "no read-only observation just before the send")
    observed, limit = send.observed_at, timedelta(seconds=OBSERVATION_FRESH_SECONDS)
    if not facts.observation.observed_at <= observed <= judging.now <= observed + limit:
        return _not(name, "unknown", "the send observation is not fresh, or predates the capture")
    later = facts_of(send, judging.expectation.protection)
    if later.missing or later.contradictions:
        return _not(name, "unknown", "the send observation is incomplete")
    if rules_sha256(later) != rules_sha256(facts):
        return _not(name, "unknown", "rules changed between capture and send")
    return _pass(name)


def _parsed(data: bytes) -> ProtectionEvidence | str:
    try:
        return ProtectionEvidence.model_validate_json(data)
    except ValidationError as error:
        return f"evidence malformed: {error.errors()[0]['msg']}"


def verify_signed(judging: Judging) -> SignedProtectionVerdict:
    """The verdict on one signed evidence, judged at ``judging.now``."""
    evidence = _parsed(judging.signed.data)
    if isinstance(evidence, str):
        return _unparsed(judging, evidence)
    facts = facts_of(evidence.observation, judging.expectation.protection)
    rules = rule_requirements(facts, judging.now)
    found = (
        signature(judging, evidence),
        canonical(judging, evidence),
        scope(judging, evidence, facts),
        privilege(evidence, facts),
        window(judging, evidence),
        anchored(judging, evidence),
        *rules,
        send_recheck(judging, facts),
    )
    return _verdict(judging, evidence, facts, found)


def _verdict(
    judging: Judging, evidence: ProtectionEvidence, facts: Facts, found: tuple[Requirement, ...]
) -> SignedProtectionVerdict:
    missing, contradictions = tuple(facts.missing), tuple(facts.contradictions)
    return SignedProtectionVerdict(
        repository=judging.expectation.protection.repository,
        repository_id=judging.expectation.protection.repository_id,
        evidence_sha256=evidence_sha256(judging.signed.data),
        sequence=evidence.sequence,
        observed_at=evidence.ended_at,
        checked_at=judging.now,
        valid_until=evidence.ended_at + timedelta(seconds=OBSERVATION_FRESH_SECONDS),
        rulesets=tuple(summary(r) for r in sorted(facts.rulesets, key=lambda r: r["id"])),
        requirements=found,
        missing=missing,
        contradictions=contradictions,
        status=verdict_status(found, missing, contradictions),
    )


def _unparsed(judging: Judging, reason: str) -> SignedProtectionVerdict:
    found = tuple(
        _not(name, "fail" if name == "evidence_canonical" else "unknown", reason)
        for name in SIGNED_REQUIREMENTS
    )
    return SignedProtectionVerdict(
        repository=judging.expectation.protection.repository,
        repository_id=judging.expectation.protection.repository_id,
        evidence_sha256=None,
        sequence=None,
        observed_at=None,
        checked_at=judging.now,
        valid_until=None,
        rulesets=(),
        requirements=found,
        missing=(),
        contradictions=(),
        status="unsafe",
    )


def require_signed_verified(judging: Judging) -> SignedProtectionVerdict:
    """The gate: it judges the signed bytes itself, never a supplied verdict.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: github_signed_protection_<status>``.
    """
    verdict = verify_signed(judging)
    if verdict.status != "verified":
        raise ForarbeiderRefusedError(
            RefusalReason.RELEASE_NOT_ELIGIBLE, f"github_signed_protection_{verdict.status}"
        )
    return verdict


def evidence_bytes(evidence: ProtectionEvidence) -> bytes:
    """The canonical bytes the observer signs and the anchor names."""
    return canonical_text(evidence).encode()


def evidence_sha256(data: bytes) -> str:
    """The digest the observer's log names as the entry for this evidence."""
    return sha256(data).hexdigest()
