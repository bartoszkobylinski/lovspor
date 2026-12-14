"""M9-2: whether a GitHub pin is monotonic, proved from two independent views (#738; M9 §3, §4).

A GitHub ref is monotonic when the pin repository's rulesets forbid its
deletion and every non-fast-forward update, with nobody able to bypass that,
and when only the witness App may move it. No single reader can see all of
it, so the proof combines two views (M9 design §4, P2-1):

- **the reader's rules**: the engine's read-only reader sees, now, that the
  two rulesets are active and that their rules apply to the ref
  (``GET /repos/<pin>/rulesets``, ``GET /repos/<pin>/rules/branches/<ref>``);
- **the observer's bypass lists**: GitHub shows ``bypass_actors`` only to a
  caller that can write the ruleset, so they come only from the observer's
  signed evidence, pinned in the ``github-protection`` log of the same pin
  repository.

**Bootstrap, once and bounded.** The ``github-protection`` log itself is
pinned on that repository, so its own first state cannot be proved by its own
evidence. The owner-signed bootstrap declares the expected protection
(:class:`~lovspor.forarbeider.witness_checkpoint_models.PinProtectionDeclaration`):

- before the first observation is pinned, only the protection log is judged,
  against the declaration and the reader's rules, and only until
  ``bootstrap_valid_until``; every other log is ``authority_bootstrapping``;
- the first observation must equal the declaration exactly, and must have
  been read before it expired; otherwise the log is ``bootstrap_expired`` or
  ``authority_not_monotonic``, for good.

**Renewal without a circle.** From the first observation on, observation
*k* is judged against observation *k - 1* and never against itself: it must
show the same protection, be read after the one before it and before that one
expired (:data:`EVIDENCE_VALID_SECONDS`). The newest observation proves
monotonicity only while it is itself valid. A lapse, a change of protection
or a gap fails closed; recovery is a new owner bootstrap of a new log.

Nothing here reads GitHub or holds a credential; it judges what it is given.
"""

import json
from datetime import datetime, timedelta
from hashlib import sha256
from itertools import pairwise
from typing import Any, Final, Literal, NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider.github_observation import SignedEvidence, bound_app, evidence_bytes
from lovspor.forarbeider.github_observation_models import OBSERVER_SCOPE, ProtectionEvidence
from lovspor.forarbeider.github_protection_facts import READER_GRANT
from lovspor.forarbeider.pin_authority import NotMonotonic
from lovspor.forarbeider.policy_trust import (
    OBSERVATION_NAMESPACE,
    SignedBytes,
    TrustRoot,
    check_signature,
)
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.witness_checkpoint_models import PinProtectionDeclaration

#: The ref pattern both rulesets target, and the one ref family an observation checks.
PIN_PATTERN: Final = "refs/heads/witness/*"
#: How long one observation proves the bypass lists: the next must be read within it.
EVIDENCE_VALID_SECONDS: Final = 24 * 60 * 60
INTEGRITY_RULES: Final = frozenset({"deletion", "non_fast_forward", "required_linear_history"})
WRITER_RULES: Final = frozenset({"creation", "update"})
_OK: Final = 200

Bypass = tuple[str, int | None, str]


class PinRuleset(NamedTuple):
    """One ruleset of the pin repository, as far as it protects the pin."""

    ruleset_id: int
    name: str
    target: str
    enforcement: str
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    #: Each rule as ``(type, canonical JSON of its parameters)``, sorted.
    rules: tuple[tuple[str, str], ...]
    bypass: tuple[Bypass, ...]

    @property
    def types(self) -> frozenset[str]:
        return frozenset(kind for kind, _ in self.rules)


Protection = tuple[PinRuleset, ...]


class Observed(NamedTuple):
    """One pinned observation and the protection it shows."""

    evidence: ProtectionEvidence
    protection: Protection


class ReaderView(NamedTuple):
    """What the engine's read-only reader sees now: the ruleset list and the ref's rules."""

    rulesets: Any
    effective: Any


class EvidenceContext(NamedTuple):
    """What one observation is checked against: the trust root, the observer, the declaration."""

    root: TrustRoot
    observer: AppIdentity
    declaration: PinProtectionDeclaration


def _texts(value: Any) -> tuple[str, ...]:
    return tuple(map(str, value)) if isinstance(value, list) else ("<malformed>",)


def _bypass(raw: Any) -> tuple[Bypass, ...] | None:
    if not isinstance(raw, list) or not all(isinstance(a, dict) for a in raw):
        return None
    found = [(str(a.get("actor_type")), a.get("actor_id"), str(a.get("bypass_mode"))) for a in raw]
    return tuple(sorted(found, key=repr))


def ruleset_of(body: Any) -> PinRuleset | None:
    """The protecting part of one ``GET /repos/<pin>/rulesets/<id>`` body; ``None`` if unusable."""
    if not isinstance(body, dict) or not isinstance(body.get("id"), int):
        return None
    bypass, rules = _bypass(body.get("bypass_actors")), body.get("rules")
    if bypass is None or not isinstance(rules, list) or not all(isinstance(r, dict) for r in rules):
        return None
    ref_name = (body.get("conditions") or {}).get("ref_name") or {}
    return PinRuleset(
        ruleset_id=body["id"],
        name=str(body.get("name")),
        target=str(body.get("target")),
        enforcement=str(body.get("enforcement")),
        include=_texts(ref_name.get("include")),
        exclude=_texts(ref_name.get("exclude")),
        rules=tuple(sorted((str(r.get("type")), _canonical(r.get("parameters"))) for r in rules)),
        bypass=bypass,
    )


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def protection_of(evidence: ProtectionEvidence) -> Protection | str:
    """Every ruleset the observation listed, each from its own detail response, by id."""
    bodies = {r.path: (r.status, r.body) for r in evidence.observation.responses}
    base = f"/repos/{evidence.repository}/rulesets"
    status, listing = bodies.get(base, (404, None))
    if status != _OK or not isinstance(listing, list):
        return "observation_lists_no_rulesets"
    found: list[PinRuleset] = []
    for entry in listing:
        ruleset_id = entry.get("id") if isinstance(entry, dict) else None
        status, body = bodies.get(f"{base}/{ruleset_id}", (404, None))
        ruleset = ruleset_of(body) if status == _OK else None
        if ruleset is None or ruleset.ruleset_id != ruleset_id:
            return f"observation_ruleset_{ruleset_id}_unreadable"
        found.append(ruleset)
    return tuple(sorted(found))


# --- one observation ---------------------------------------------------------------------------


def _signed_by_observer(
    context: EvidenceContext, signed: SignedEvidence, at: datetime
) -> str | None:
    if context.root.origin != "engine_pinned":
        return "trust_root_not_engine_pinned"
    body = SignedBytes(signed.data, signed.signature)
    check = check_signature(context.root, body, OBSERVATION_NAMESPACE, at)
    if not check.verified or check.entry is None:
        return f"evidence_{check.reason}"
    if bound_app(check.entry.principal) != context.observer.app_id:
        return "evidence_signer_not_the_observer"
    return None


def _scope(context: EvidenceContext, evidence: ProtectionEvidence, sequence: int) -> str | None:
    declared = context.declaration
    grants = [r.body for r in evidence.observation.responses if r.path == READER_GRANT]
    granted = (
        grants[0].get("permissions") if len(grants) == 1 and isinstance(grants[0], dict) else None
    )
    checks = {
        "evidence_of_another_repository": (evidence.repository, evidence.repository_id)
        == (declared.repository, declared.repository_id),
        "evidence_of_another_observer": evidence.observer == context.observer,
        "evidence_sequence_not_its_checkpoint": evidence.sequence == sequence,
        "evidence_checks_other_refs": evidence.checked_refs == (PIN_PATTERN,),
        "evidence_scope_not_the_observer_scope": evidence.credential_scope == OBSERVER_SCOPE,
        "evidence_grant_not_its_scope": granted == evidence.credential_scope,
    }
    return next((reason for reason, held in checks.items() if not held), None)


def evidence_of(
    context: EvidenceContext, signed: SignedEvidence, place: tuple[int, str | None]
) -> ProtectionEvidence | str:
    """The observation at ``place`` (log sequence, entry digest), when genuine and in scope."""
    sequence, entry = place
    if sha256(signed.data).hexdigest() != entry:
        return "evidence_not_the_pinned_entry"
    try:
        evidence = ProtectionEvidence.model_validate_json(signed.data)
    except ValidationError:
        return "evidence_malformed"
    if evidence_bytes(evidence) != signed.data:
        return "evidence_not_canonical"
    refused = _signed_by_observer(context, signed, evidence.ended_at)
    return refused or _scope(context, evidence, sequence) or evidence


# --- protection against a declaration or a previous observation ---------------------------------


def _common(ruleset: PinRuleset) -> str | None:
    if (ruleset.target, ruleset.enforcement) != ("branch", "active"):
        return f"ruleset_{ruleset.name}_not_an_active_branch_ruleset"
    if (ruleset.include, ruleset.exclude) != ((PIN_PATTERN,), ()):
        return f"ruleset_{ruleset.name}_not_targeting_{PIN_PATTERN}"
    return None


def _integrity(ruleset: PinRuleset) -> str | None:
    if ruleset.types != INTEGRITY_RULES:
        return "integrity_rules_not_the_declared_ones"
    return None if ruleset.bypass == () else "integrity_bypass_not_empty"


def _writer(ruleset: PinRuleset, witness_app_id: int) -> str | None:
    if ruleset.types != WRITER_RULES:
        return "writer_rules_not_the_declared_ones"
    updates = [json.loads(params) or {} for kind, params in ruleset.rules if kind == "update"]
    if any(params.get("update_allows_fetch_and_merge") for params in updates):
        return "writer_update_allows_fetch_and_merge"
    only = (("Integration", witness_app_id, "always"),)
    return None if ruleset.bypass == only else "writer_bypass_not_exactly_the_witness_app"


def declared(protection: Protection, declaration: PinProtectionDeclaration) -> str | None:
    """Why ``protection`` is not exactly what the owner declared; ``None`` when it is."""
    names = sorted(r.name for r in protection)
    if names != sorted((declaration.integrity_ruleset, declaration.writer_ruleset)):
        return "rulesets_not_exactly_the_declared_two"
    by_name = {r.name: r for r in protection}
    integrity = by_name[declaration.integrity_ruleset]
    writer = by_name[declaration.writer_ruleset]
    return (
        _common(integrity)
        or _common(writer)
        or _integrity(integrity)
        or _writer(writer, declaration.witness_app_id)
    )


def _valid_until(observed: Observed) -> datetime:
    return observed.evidence.ended_at + timedelta(seconds=EVIDENCE_VALID_SECONDS)


def first(observed: Observed, declaration: PinProtectionDeclaration) -> str | None:
    """Why the first observation does not end the bootstrap; ``None`` when it does."""
    evidence = observed.evidence
    if not declaration.signed_at <= evidence.started_at:
        return "first_observation_before_the_declaration"
    if evidence.ended_at > declaration.bootstrap_valid_until:
        return "first_observation_after_the_declaration_expired"
    found = declared(observed.protection, declaration)
    return None if found is None else f"first_observation_differs_from_declaration: {found}"


def renewed(previous: Observed, observed: Observed) -> str | None:
    """Why ``observed`` does not renew ``previous``; judged against ``previous`` alone."""
    if observed.protection != previous.protection:
        return "protection_changed_since_the_previous_observation"
    if not previous.evidence.ended_at <= observed.evidence.started_at:
        return "observation_not_after_the_previous_one"
    if observed.evidence.ended_at > _valid_until(previous):
        return "observation_read_after_the_previous_one_expired"
    return None


def history(observed: tuple[Observed, ...], declaration: PinProtectionDeclaration) -> str | None:
    """Why the pinned observations, in order, are not one unbroken renewal of the declaration."""
    found = first(observed[0], declaration)
    for previous, later in pairwise(observed):
        found = found or renewed(previous, later)
    return found


# --- the reader's rules ------------------------------------------------------------------------


def _listed(view: ReaderView, name: str) -> int | str:
    entries = view.rulesets if isinstance(view.rulesets, list) else []
    named = [e for e in entries if isinstance(e, dict) and e.get("name") == name]
    if len(named) != 1 or not isinstance(named[0].get("id"), int):
        return f"reader_sees_no_single_ruleset_{name}"
    if named[0].get("enforcement") != "active":
        return f"reader_sees_ruleset_{name}_inactive"
    return int(named[0]["id"])


def reader_rules(
    view: ReaderView, names: tuple[str, str], ids: tuple[int, int] | None
) -> str | None:
    """Why the reader does not see both rulesets' rules on the ref now; ``None`` when it does.

    ``ids`` are the rulesets' ids from the latest pinned observation, or
    ``None`` during the bootstrap, when only the declared names are known.
    """
    listed = tuple(_listed(view, name) for name in names)
    refused = next((found for found in listed if isinstance(found, str)), None)
    if refused is not None:
        return refused
    if ids is not None and listed != ids:
        return "reader_sees_other_rulesets_than_the_observer"
    effective = view.effective if isinstance(view.effective, list) else []
    applied = {(e.get("type"), e.get("ruleset_id")) for e in effective if isinstance(e, dict)}
    wanted = {(kind, listed[0]) for kind in INTEGRITY_RULES}
    wanted |= {(kind, listed[1]) for kind in WRITER_RULES}
    missing = sorted(str(kind) for kind, _ in wanted - applied)
    return None if not missing else f"reader_sees_rules_missing_on_the_ref: {','.join(missing)}"


# --- the verdict -------------------------------------------------------------------------------


class ProtectionState(NamedTuple):
    """The declaration and every pinned observation, sequence 1 first."""

    declaration: PinProtectionDeclaration
    observed: tuple[Observed, ...]


def _no(status: str, reason: str) -> NotMonotonic:
    return NotMonotonic(status, reason)  # type: ignore[arg-type]


def _ids(observed: Observed, declaration: PinProtectionDeclaration) -> tuple[int, int]:
    by_name = {r.name: r.ruleset_id for r in observed.protection}
    return by_name[declaration.integrity_ruleset], by_name[declaration.writer_ruleset]


def _bootstrapping(
    state: ProtectionState, view: ReaderView, now: datetime, own: bool
) -> Literal[True] | NotMonotonic:
    declaration = state.declaration
    if now > declaration.bootstrap_valid_until:
        return _no("bootstrap_expired", "no_matching_observation_before_bootstrap_valid_until")
    if not own:
        return _no("authority_bootstrapping", "protection_not_yet_observed")
    names = (declaration.integrity_ruleset, declaration.writer_ruleset)
    refused = reader_rules(view, names, None)
    return True if refused is None else _no("authority_not_monotonic", refused)


def judge(
    state: ProtectionState, view: ReaderView, now: datetime, own: bool
) -> Literal[True] | NotMonotonic:
    """Whether the ref is monotonic now; ``own`` says the ref is the protection log's own."""
    if not state.observed:
        return _bootstrapping(state, view, now, own)
    declaration, latest = state.declaration, state.observed[-1]
    refused = history(state.observed, declaration)
    if refused is None and not latest.evidence.ended_at <= now <= _valid_until(latest):
        refused = "protection_evidence_expired_or_not_yet_read"
    names = (declaration.integrity_ruleset, declaration.writer_ruleset)
    refused = refused or reader_rules(view, names, _ids(latest, declaration))
    return True if refused is None else _no("authority_not_monotonic", refused)
