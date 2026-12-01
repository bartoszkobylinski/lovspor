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

**Send recheck** (``send_recheck``). A read-only observation, made just
before the publication mutation, must show the reviewed repository, and the
same rulesets, effective rules and deploy keys as the signed evidence, bypass lists aside,
which a read-only reader is not shown. It must be made by the engine's own
reviewed reader App, with a read-only grant, after the evidence and within
the freshness window. A change since the capture denies.

**Only the engine reads it.** :class:`Judging` carries no send observation,
and :func:`verify_signed` judges the evidence alone, so its ``send_recheck``
is ``unknown`` and its verdict is never ``verified``. The one place that
supplies a send observation is
:func:`~lovspor.forarbeider.github_recheck.recheck` (AR7c-3), which reads it
itself through the engine-configured transport and passes it to
:func:`_judge`. No caller hands in an observation, a clock, a token, an App
identity or an endpoint there.

What stays open, and is named on every verdict:

- a change between that recheck and the push;
- a GitHub administrator, at any time;
- whether GitHub enforced what it reported.

Nothing here accepts a verdict from a caller, and nothing here is a
publication gate: the gate is
:func:`~lovspor.forarbeider.github_recheck.require_rechecked`.
"""

import json
import re
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Final, NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_observation_models import (
    ANCHOR_PURPOSE,
    OBSERVER_SCOPE,
    RETIRED_EVIDENCE_VERSIONS,
    SIGNED_REQUIREMENTS,
    ObservationExpectation,
    ProtectionEvidence,
    RulesetIdentity,
    SignedProtectionVerdict,
)
from lovspor.forarbeider.github_protection import identity, reader, rule_requirements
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
    ProtectionExpectation,
    Requirement,
    RequirementName,
    verdict_status,
)
from lovspor.forarbeider.github_protection_rules import main_ref, tags
from lovspor.forarbeider.github_runner_identity import RunnerRead, runner_identity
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
    now: datetime


class SendRead(NamedTuple):
    """What the engine's own recheck read, or why it read nothing.

    Only :func:`~lovspor.forarbeider.github_recheck.recheck` builds one.
    """

    #: The read-only observation, or ``None`` when the read was refused.
    observation: Observation | None
    #: The reviewed reader's expectation: the protection one with the reader App.
    expectation: ProtectionExpectation
    #: Why nothing was read; empty when ``observation`` is set.
    refused: str = ""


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


def _keys(facts: Facts) -> list[tuple[object, object]]:
    """The deploy keys by id and write access; ``last_used`` and the like move on their own."""
    return sorted((str(k.get("id")), str(k.get("read_only"))) for k in facts.keys or ())


def send_recheck(judging: Judging, facts: Facts, send: SendRead | None) -> Requirement:
    """Just before the send, the engine's read-only reader sees what the observer saw."""
    name: RequirementName = "send_recheck"
    if send is None:
        return _not(name, "unknown", "no send observation read by the engine's recheck")
    if send.observation is None:
        return _not(name, "unknown", f"the engine's read was refused: {send.refused}")
    observed, limit = send.observation.observed_at, timedelta(seconds=OBSERVATION_FRESH_SECONDS)
    if not facts.observation.observed_at <= observed <= judging.now <= observed + limit:
        return _not(name, "unknown", "the send observation is not fresh, or predates the capture")
    return _against_capture(facts, facts_of(send.observation, send.expectation))


def _against_capture(facts: Facts, later: Facts) -> Requirement:
    """The reviewed repository and reader, read-only, and nothing visible changed."""
    name: RequirementName = "send_recheck"
    if later.missing or later.contradictions:
        return _not(name, "unknown", "the send observation is incomplete")
    who = (identity(later), reader(later))
    failed = [reason for found in who if found.status != "pass" for reason in found.reasons]
    if failed:
        return _not(name, "fail", *failed)
    if (rules_sha256(later), _keys(later)) != (rules_sha256(facts), _keys(facts)):
        return _not(name, "unknown", "rules or deploy keys changed since the capture")
    return _pass(name)


def _retired(data: bytes) -> str | None:
    """The retired evidence version ``data`` declares, when it declares one."""
    try:
        declared = json.loads(data).get("evidence_version")
    except (ValueError, AttributeError):
        return None
    return declared if declared in RETIRED_EVIDENCE_VERSIONS else None


def _with_runner(
    judging: Judging, facts: Facts, runner: RunnerRead | None
) -> tuple[Requirement, ...]:
    """AR7c-1's rules, with ``runner_identity`` judged from the runner read, never the evidence."""
    protection = judging.expectation.protection
    found = runner_identity(protection, judging.root, runner, judging.now)
    return tuple(
        found if r.name == "runner_identity" else r for r in rule_requirements(facts, judging.now)
    )


def _parsed(data: bytes) -> ProtectionEvidence | str:
    retired = _retired(data)
    if retired is not None:
        return (
            f"evidence version {retired} is retired (#1071): it held runner pages "
            "an installation token cannot read"
        )
    try:
        return ProtectionEvidence.model_validate_json(data)
    except ValidationError as error:
        return f"evidence malformed: {error.errors()[0]['msg']}"


def verify_signed(judging: Judging) -> SignedProtectionVerdict:
    """The verdict on the evidence alone: never ``verified``, the engine's send read is missing."""
    return _judge(judging, None)


def _judge(
    judging: Judging, send: SendRead | None, runner: RunnerRead | None = None
) -> SignedProtectionVerdict:
    """The verdict with the engine's own reads; only ``github_recheck`` supplies them.

    ``runner`` holds the runner's signed report and the engine's own approval
    of the runner installation (AR7c-4A); ``runner_identity`` is judged from
    them, never from the observer's evidence.
    """
    evidence = _parsed(judging.signed.data)
    if isinstance(evidence, str):
        retired = evidence.startswith("evidence version ")
        return _unparsed(judging, evidence, "unknown" if retired else "fail")
    facts = facts_of(evidence.observation, judging.expectation.protection)
    rules = _with_runner(judging, facts, runner)
    found = (
        signature(judging, evidence),
        canonical(judging, evidence),
        scope(judging, evidence, facts),
        privilege(evidence, facts),
        window(judging, evidence),
        anchored(judging, evidence),
        *rules,
        send_recheck(judging, facts, send),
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


def _unparsed(judging: Judging, reason: str, canonical: str = "fail") -> SignedProtectionVerdict:
    found = tuple(
        _not(name, canonical if name == "evidence_canonical" else "unknown", reason)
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
        status=verdict_status(found, (), ()),
    )


def evidence_bytes(evidence: ProtectionEvidence) -> bytes:
    """The canonical bytes the observer signs and the anchor names."""
    return canonical_text(evidence).encode()


def evidence_sha256(data: bytes) -> str:
    """The digest the observer's log names as the entry for this evidence."""
    return sha256(data).hexdigest()
