"""AR7c-3: the trusted send recheck, read by the engine itself (#1046, #738).

AR7c-2 judged owner-signed protection evidence, but its ``send_recheck``
took the "fresh" read-only observation from the caller (``Judging.send``).
A caller could hand in a copy of an earlier read and hide a ruleset change
made since. This module removes that input.

:func:`recheck` takes the signed evidence and the observer's witness log, and
nothing else. It:

1. loads the engine-pinned reader configuration
   (:func:`~lovspor.forarbeider.github_reader_config.load_reader_config`) and,
   from the same engine trust directory, the engine-pinned trust root;
2. reads the reader App's private key from the configured file on the
   engine host;
3. through :class:`~lovspor.forarbeider.github_transport.GitHubReader`, over
   verified TLS to ``api.github.com``: mints a token down-scoped to the
   reader scope on the one repository id, checks ``/app`` and the reader's
   installation on the repository, then reads every response AR7c-1's reader
   asks for;
4. judges the evidence with AR7c-2's requirements, with that read as the send
   observation: the reviewed repository and reader, a read-only grant, the
   same rulesets, effective rules and deploy keys as the evidence (bypass
   lists aside), after the evidence and fresh.

Any refusal on the way (no configuration, no key, TLS, a redirect, a page
unread, a stale ``Date``, another App, another installation, another grant)
leaves ``send_recheck`` ``unknown``, and the verdict is never ``verified``.

**What a caller cannot supply.** An observation, a verdict, a clock, a token,
an App identity, a host or an endpoint. The witness log a caller passes is
judged by AR7b-1's :func:`~lovspor.forarbeider.witness_log_registry.require_selected`
at the engine's own time; a log the registry does not select anchors nothing.

**Trusted wiring.** The engine clock is :data:`_CLOCK`. Tests replace it, the
transport's test wiring and the engine pins with ``monkeypatch``; those are
code and reviewed configuration, never publication inputs.

**Where it belongs** (proposal §9.9, AR7c-3; not wired by this PR):

- during authorization (step 5), so that an attempt is authorized only on a
  fresh engine read;
- again immediately before the remote mutation (A6 ``createCommitOnBranch``,
  B9 ``git push``), because a read is valid for at most
  :data:`~lovspor.forarbeider.github_protection_models.OBSERVATION_FRESH_SECONDS`
  and never longer;
- after the mutation (A7, B10), for audit and recovery only. A recheck that
  fails after the mutation never relabels the publication unpublished: the
  publication happened, and it is classified and reported (§9.3a).

**What stays open.** No recheck is atomic with the push. A ruleset changed
between the last read and the mutation is not seen. A change to bypass lists
alone is invisible to a read-only reader at any time. Neither is claimed
closed, and both are named on every verdict.
"""

from collections.abc import Callable
from datetime import UTC, datetime

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.github_observation import (
    Judging,
    SendRead,
    SignedEvidence,
    _judge,
)
from lovspor.forarbeider.github_observation_models import SignedProtectionVerdict
from lovspor.forarbeider.github_protection_reader import observe
from lovspor.forarbeider.github_reader_config import (
    ReaderConfig,
    engine_directory,
    load_reader_config,
)
from lovspor.forarbeider.github_runner_identity import (
    RunnerRead,
    SignedRunnerReport,
    load_runner_approval,
)
from lovspor.forarbeider.github_transport import (
    GitHubReader,
    TransportRefused,
    read_private_key,
)
from lovspor.forarbeider.policy_trust import load_trust_root
from lovspor.forarbeider.witness_checkpoint import Witnessing


def _utc_now() -> datetime:
    return datetime.now(UTC)


#: The engine clock; trusted wiring only.
_CLOCK: Callable[[], datetime] = _utc_now


def read_send(config: ReaderConfig) -> SendRead:
    """The engine's own read-only read of GitHub, or why there is none."""
    expectation = config.send_expectation
    try:
        reader = GitHubReader(config, _CLOCK, read_private_key(config.private_key_file))
        grant = reader.mint()
        reader.identify()
        observation = observe(expectation, reader.get, grant, _CLOCK)
    except TransportRefused as error:
        return SendRead(None, expectation, str(error))
    return SendRead(observation, expectation)


def runner_read(report: SignedRunnerReport | None, challenge: str | None = None) -> RunnerRead:
    """The runner's signed report beside the engine's own approval, or why there is none."""
    try:
        approval = load_runner_approval()
    except ForarbeiderRefusedError as error:
        return RunnerRead(report, None, error.detail, challenge)
    return RunnerRead(report, approval, challenge=challenge)


def recheck(
    signed: SignedEvidence,
    anchor: Witnessing | None,
    runner_report: SignedRunnerReport | None = None,
    challenge: str | None = None,
) -> SignedProtectionVerdict:
    """The verdict on ``signed`` with a send observation the engine read itself, just now.

    ``runner_report`` is the path-A runner's signed report of its own
    installation (AR7c-4A). Like the evidence, it is an untrusted publication
    input that is judged, never believed: its key must be bound to the pinned
    runner App, and it must agree with the owner's approval, which only the
    engine loads.

    ``challenge`` is the engine's
    :func:`~lovspor.forarbeider.github_runner_identity.runner_challenge` for the
    attempt being authorized (AR7c-5): a report whose nonce is not it does not
    establish the runner's identity. It is derived by the engine from the
    attempt, never a value a publication input supplies.

    Raises:
        ForarbeiderRefusedError: ``reader_unconfigured`` and the other refusals of
            :func:`~lovspor.forarbeider.github_reader_config.load_reader_config`.
    """
    config = load_reader_config()
    root = load_trust_root(engine_directory())
    send = read_send(config)
    now = _CLOCK()
    at_now = None if anchor is None else anchor._replace(at=now)
    judging = Judging(signed, root, config.expectation, at_now, now)
    return _judge(judging, send, runner_read(runner_report, challenge))


def require_rechecked(
    signed: SignedEvidence,
    anchor: Witnessing | None,
    runner_report: SignedRunnerReport | None = None,
    challenge: str | None = None,
) -> SignedProtectionVerdict:
    """The publication-facing gate: ``verified`` on the engine's own read, or refused.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: github_signed_protection_<status>``,
            or a reader configuration refusal.
    """
    verdict = recheck(signed, anchor, runner_report, challenge)
    if verdict.status != "verified":
        raise ForarbeiderRefusedError(
            RefusalReason.RELEASE_NOT_ELIGIBLE, f"github_signed_protection_{verdict.status}"
        )
    return verdict
