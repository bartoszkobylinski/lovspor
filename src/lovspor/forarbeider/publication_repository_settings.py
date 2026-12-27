"""AR7c-5: ``ar7_repository_settings`` from the engine's own recheck (#1046, #1071, #738).

Until AR7c-5, :func:`~lovspor.forarbeider.publication_authorize.authorize`
listed ``ar7_repository_settings`` as ``unavailable`` without looking, and the
gate that can establish it, AR7c-3's
:func:`~lovspor.forarbeider.github_recheck.recheck` with AR7c-4A's runner
identity, was reached by nothing on the publication path. This module is that
connection, and only that: it adds no requirement of its own beyond binding
the recheck to the attempt and to the publication settings.

:func:`repository_settings` takes what a caller offers
(:class:`ProtectionOffer`: the owner-signed protection evidence, the
observer's witness log and the runner's signed report) and what the attempt
is (:class:`SettingsClaim`). Every part of the offer is an untrusted input
that the engine judges:

- the evidence by its signature, its anchor in the engine-selected log, and
  AR7c-1's rules;
- the repository's current state by the engine's own read-only read
  (``send_recheck``), never by the caller;
- the runner's identity by its signed report against the owner's approval the
  engine itself loads (``runner_identity``). The report must answer the
  attempt's challenge
  (:func:`~lovspor.forarbeider.github_runner_identity.runner_challenge`), so a
  genuine report made for one attempt never counts for another.

The check:

- **passed** only on a ``verified`` verdict, for the repository and the
  publishing identity the engine pins, and the settings this attempt runs
  with;
- **failed** on an ``unsafe`` verdict (what GitHub or the runner shows is
  wrong), or on settings that are not the engine-pinned expectation;
- **unavailable** otherwise: no offer, no engine reader configuration (the
  shipped state), a refused or stale read, anything missing or unsigned.

What it does not change. :func:`~lovspor.forarbeider.publication_execution_models.decide`
denies every production attempt (``production_execution_disabled``) whatever
the checks say, and a simulation already waived this check. A ``passed`` check
therefore decides nothing a waiver did not, and a ``failed`` one now denies a
simulation that a waiver would have let through. The limits AR7c-3 and
AR7c-4A name on every verdict stay: no recheck is atomic with the push, and
the completeness of the installation's repository list is an assumption,
supported by one live observation (#1077, #1094) but not guaranteed by GitHub.
"""

from typing import Final, NamedTuple

from lovspor.forarbeider import github_recheck
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_observation import SignedEvidence
from lovspor.forarbeider.github_observation_models import SignedProtectionVerdict
from lovspor.forarbeider.github_reader_config import load_reader_config
from lovspor.forarbeider.github_runner_identity import SignedRunnerReport, runner_challenge
from lovspor.forarbeider.publication_execution_models import (
    AuthorizationCheck,
    CheckName,
    PublicationSettings,
)
from lovspor.forarbeider.witness_checkpoint import Witnessing

NAME: Final[CheckName] = "ar7_repository_settings"
#: The reason while nothing is offered: unchanged from before AR7c-5.
PENDING_REASON: Final = "repository_settings_unverified_ar7_pending"


class ProtectionOffer(NamedTuple):
    """What a caller offers for AR7; nothing here is trusted until the engine judges it."""

    evidence: SignedEvidence
    #: The observer's witness log; the engine's registry decides whether it anchors anything.
    anchor: Witnessing | None
    runner_report: SignedRunnerReport | None


class SettingsClaim(NamedTuple):
    """The attempt being authorized: its settings, and the ids its challenge derives from."""

    settings: PublicationSettings
    attempt_id: str
    transaction_id: str


def _check(status: str, *reasons: str) -> AuthorizationCheck:
    return AuthorizationCheck(name=NAME, status=status, reasons=reasons)  # type: ignore[arg-type]


def _unbound(settings: PublicationSettings) -> str | None:
    """Why the settings are not the engine-pinned expectation the recheck judges against."""
    pinned = load_reader_config().expectation.protection
    found = (settings.repository, settings.path, settings.app)
    if found != (pinned.repository, pinned.path, pinned.runner):
        return "settings_not_the_engine_pinned_expectation"
    return None


def _reasons(verdict: SignedProtectionVerdict) -> tuple[str, ...]:
    found = [
        f"{r.name}: {reason}"
        for r in verdict.requirements
        if r.status != "pass"
        for reason in (r.reasons or (r.status,))
    ]
    found += [f"missing: {m}" for m in verdict.missing]
    found += [f"contradiction: {c}" for c in verdict.contradictions]
    return tuple(found) or (f"verdict_{verdict.status}",)


def repository_settings(offer: ProtectionOffer | None, claim: SettingsClaim) -> AuthorizationCheck:
    """The ``ar7_repository_settings`` check for one attempt, from the engine's recheck alone."""
    return judged(offer, claim)[0]


def judged(
    offer: ProtectionOffer | None, claim: SettingsClaim
) -> tuple[AuthorizationCheck, SignedProtectionVerdict | None]:
    """The check and the verdict it rests on; ``None`` when nothing was read.

    Every call is a new read by the engine: AR7c-6 calls it again immediately
    before the mutation and never reuses the authorization's verdict.
    """
    if offer is None:
        return _check("unavailable", PENDING_REASON), None
    try:
        unbound = _unbound(claim.settings)
        if unbound is not None:
            return _check("failed", unbound), None
        challenge = runner_challenge(claim.attempt_id, claim.transaction_id)
        verdict = github_recheck.recheck(
            offer.evidence, offer.anchor, offer.runner_report, challenge
        )
    except ForarbeiderRefusedError as error:
        return _check("unavailable", f"ar7_reader: {error.detail}"), None
    return _of(verdict, claim.settings), verdict


def _of(verdict: SignedProtectionVerdict, settings: PublicationSettings) -> AuthorizationCheck:
    """``unsafe`` fails, ``verified`` for the settings' repository passes, the rest is unknown."""
    if verdict.status == "unsafe":
        return _check("failed", *_reasons(verdict))
    if verdict.status != "verified":
        return _check("unavailable", *_reasons(verdict))
    if verdict.repository != settings.repository:
        return _check("failed", "verdict_for_another_repository")
    return _check("passed")
