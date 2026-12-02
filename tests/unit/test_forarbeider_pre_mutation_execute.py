"""AR7c-6: the engine's own GitHub recheck immediately before A6 and B9 (#1046, #738).

AR7c-5 judged ``ar7_repository_settings`` once, at authorization (step 5).
Nothing read GitHub again before the mutation, so protection changed after
authorization still published. These tests drive :func:`execute` with the
sandbox adapters only and prove, for both paths:

- exactly one fresh recheck runs after ``prepared_to_send`` is recorded and
  before the GraphQL post or the push, for this attempt and transaction;
- it is never waived: anything but ``passed`` refuses, nothing is sent, and the
  refusal is recorded as ``refused`` (never ``outcome_unknown``) with no latch;
- a verdict sealed at authorization is never reused as the pre-mutation result.

The engine's judgement is replaced by a spy here (``judged``), so these tests
are about *where* and *how* the gate holds. What the judgement itself refuses
(rulesets, bypass, permissions, stale or replayed reports, the runner, the
trust pins, GitHub failures, path B) is proved against the real engine and the
AR7c-3 fixture GitHub in ``test_forarbeider_ar7_pre_mutation_gate``.
"""

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from lovspor.forarbeider import github_recheck, publication_attempts, publication_path_b
from lovspor.forarbeider.github_observation import SignedEvidence
from lovspor.forarbeider.github_runner_identity import runner_challenge
from lovspor.forarbeider.publication_authorize import AdapterFacts, AuthorizationContext, authorize
from lovspor.forarbeider.publication_execute import (
    Production,
    Simulation,
    execute,
    next_attempt_id,
    publish_authorized,
)
from lovspor.forarbeider.publication_execution_models import AuthorizationCheck
from lovspor.forarbeider.publication_repository_settings import ProtectionOffer, SettingsClaim
from lovspor.forarbeider.publication_sandbox import SimulatedGitHub
from tests.unit.forarbeider_execution_support import APP, NOW, KeySigner, Rig, make_rig
from tests.unit.forarbeider_publication_support import git
from tests.unit.forarbeider_release_control_support import BOT
from tests.unit.test_forarbeider_pre_mutation_freshness import Clock, verified

JUDGED = "lovspor.forarbeider.publication_repository_settings.judged"
REFUSED = "pre_mutation_recheck_refused"
#: The engine clock, held still: a passing spy's verdict stays fresh through the send.
CLOCK = Clock()


@pytest.fixture(autouse=True)
def engine_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(github_recheck, "_CLOCK", CLOCK)


@pytest.fixture
def rig_a(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "a", "A")


@pytest.fixture
def rig_b(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "b", "B")


def stub(rig: Rig) -> SimulatedGitHub:
    return SimulatedGitHub(head_oid=rig.base, identity=APP)


def simulation_a(github: SimulatedGitHub) -> Simulation:
    return Simulation(clock=lambda: NOW, transport=github)


def simulation_b(rig: Rig) -> Simulation:
    return Simulation(clock=lambda: NOW, remote=rig.remote, signer=KeySigner(BOT, rig.bot))


def offered(rig: Rig) -> Rig:
    """The rig with an AR7 offer: untrusted bytes, judged only by the engine."""
    offer = ProtectionOffer(SignedEvidence(b"{}", b"x"), None, None)
    return dataclasses.replace(rig, inputs=rig.inputs._replace(protection=offer))


def passed() -> AuthorizationCheck:
    return AuthorizationCheck(name="ar7_repository_settings", status="passed")


def not_passed(status: str, reason: str) -> AuthorizationCheck:
    return AuthorizationCheck(name="ar7_repository_settings", status=status, reasons=(reason,))  # type: ignore[arg-type]


def states(rig: Rig) -> list[str]:
    tid = rig.transaction.transaction_id
    return [r.state for r in publication_attempts.records(rig.workspace, tid)]


def last(rig: Rig) -> Any:
    return publication_attempts.records(rig.workspace, rig.transaction.transaction_id)[-1]


class Call(NamedTuple):
    claim: SettingsClaim
    states: tuple[str, ...]
    sent: int


class Judge:
    """The engine's judgement, replaced: answers in order, and notes when it was asked."""

    def __init__(self, rig: Rig, answers: list[AuthorizationCheck], sent: Callable[[], int]):
        self.rig, self.answers, self.sent = rig, answers, sent
        self.calls: list[Call] = []

    def __call__(self, offer: ProtectionOffer | None, claim: SettingsClaim) -> Any:
        self.calls.append(Call(claim, tuple(states(self.rig)), self.sent()))
        answer = self.answers[len(self.calls) - 1]
        return answer, verified(CLOCK) if answer.status == "passed" else None


def install(
    monkeypatch: pytest.MonkeyPatch,
    rig: Rig,
    answers: list[AuthorizationCheck],
    sent: Callable[[], int],
) -> Judge:
    judge = Judge(rig, answers, sent)
    monkeypatch.setattr(JUDGED, judge)
    return judge


class Pushes:
    """A spy on B9: counts pushes, and pushes for real only when told to."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.count = 0
        real = publication_path_b.push

        def push(*args: Any) -> Any:
            self.count += 1
            return real(*args)

        monkeypatch.setattr(publication_path_b, "push", push)


# --- the shipped engine: nothing is read, nothing is sent ----------------------------------------


def test_path_a_without_an_offer_is_refused_before_the_post(rig_a: Rig) -> None:
    """The RED: before AR7c-6 this published, the AR7 check waived at authorization."""
    github = stub(rig_a)

    outcome = execute(rig_a.request(), simulation_a(github))

    assert outcome.status == "refused"
    assert github.calls == []
    assert states(rig_a) == ["prepared_to_send", "refused"]
    assert last(rig_a).reasons[0] == REFUSED
    assert "repository_settings_unverified_ar7_pending" in last(rig_a).reasons
    assert not publication_attempts.latched(rig_a.workspace)


def test_path_a_offer_the_shipped_engine_cannot_read_is_refused(rig_a: Rig) -> None:
    rig = offered(rig_a)
    github = stub(rig)

    outcome = execute(rig.request(), simulation_a(github))

    assert outcome.status == "refused"
    assert github.calls == []
    assert any("reader_unconfigured" in r for r in last(rig).reasons)


def test_path_b_is_refused_before_the_push(rig_b: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    pushes = Pushes(monkeypatch)

    outcome = execute(offered(rig_b).request(), simulation_b(rig_b))

    assert outcome.status == "refused"
    assert pushes.count == 0
    assert git(rig_b.bare, "rev-parse", "main") == rig_b.base
    assert last(rig_b).reasons[0] == REFUSED


def test_the_refusal_is_not_an_unknown_outcome_and_sends_nothing_later(rig_a: Rig) -> None:
    """Refused before sending: no latch, no recovery, and the next attempt is gated again."""
    github = stub(rig_a)

    first = execute(rig_a.request(), simulation_a(github))
    second = execute(rig_a.request(), simulation_a(github))

    assert (first.status, second.status) == ("refused", "refused")
    assert github.calls == []
    assert states(rig_a) == ["prepared_to_send", "refused", "prepared_to_send", "refused"]
    assert not publication_attempts.latched(rig_a.workspace)


def test_production_never_reaches_the_gate(rig_a: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = offered(rig_a)
    judge = install(monkeypatch, rig, [passed(), passed()], lambda: 0)

    outcome = execute(rig.request(), Production())

    assert outcome.status == "denied"
    assert len(judge.calls) == 1  # authorization only: nothing prepared, nothing rechecked
    assert states(rig) == ["denied"]


# --- one fresh recheck, at the right point -----------------------------------------------------


def test_exactly_one_fresh_recheck_runs_after_prepared_and_before_the_post(
    rig_a: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = offered(rig_a)
    github = stub(rig)
    judge = install(monkeypatch, rig, [passed(), passed()], lambda: len(github.calls))

    outcome = execute(rig.request(), simulation_a(github))

    assert outcome.status == "published"
    assert len(github.calls) == 1
    authorization, before_send = judge.calls
    assert authorization.states == ()
    assert before_send.states == ("prepared_to_send",)
    assert before_send.sent == 0
    assert outcome.attempt is not None
    attempt = outcome.attempt.attempt_id
    tid = rig.transaction.transaction_id
    assert (before_send.claim.attempt_id, before_send.claim.transaction_id) == (attempt, tid)
    assert before_send.claim.settings == rig.inputs.settings
    assert runner_challenge(attempt, tid) == runner_challenge(*before_send.claim[1:])


def test_path_b_with_a_passing_recheck_pushes_once_after_it(
    rig_b: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate's placement on B9; that path B never passes for real is the gate file's."""
    rig = offered(rig_b)
    pushes = Pushes(monkeypatch)
    judge = install(monkeypatch, rig, [passed(), passed()], lambda: pushes.count)

    outcome = execute(rig.request(), simulation_b(rig))

    assert outcome.status == "published"
    assert pushes.count == 1
    assert judge.calls[1].states == ("prepared_to_send",)
    assert judge.calls[1].sent == 0


def test_the_pre_mutation_recheck_is_kept_apart_from_the_authorization(
    rig_a: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = offered(rig_a)
    github = stub(rig)
    install(monkeypatch, rig, [passed(), passed()], lambda: len(github.calls))

    outcome = execute(rig.request(), simulation_a(github))

    assert outcome.attempt is not None and outcome.evidence_sha256 is not None
    kept = list((rig.workspace / "pre-mutation-rechecks").iterdir())
    assert [p.name for p in kept] == [f"{outcome.attempt.attempt_id}.json"]
    text = kept[0].read_text()
    assert outcome.evidence_sha256 in text
    assert '"status":"passed"' in text.replace(" ", "")


# --- protection changed after authorization ----------------------------------------------------


@pytest.mark.parametrize(
    "found",
    [
        not_passed("failed", "rulesets: ruleset changed after authorization"),
        not_passed("failed", "rulesets: bypass actor added"),
        not_passed("failed", "runner_identity: installation_permissions differ"),
        not_passed("unavailable", "send_recheck: github unreachable"),
        not_passed("unavailable", "evidence_fresh: stale"),
        not_passed("unavailable", "runner_identity: does not answer this attempt's challenge"),
        not_passed("unavailable", "ar7_reader: reader_unconfigured"),
    ],
)
def test_a_pass_at_authorization_and_anything_else_before_the_post_refuses(
    rig_a: Rig, monkeypatch: pytest.MonkeyPatch, found: AuthorizationCheck
) -> None:
    rig = offered(rig_a)
    github = stub(rig)
    install(monkeypatch, rig, [passed(), found], lambda: len(github.calls))

    outcome = execute(rig.request(), simulation_a(github))

    assert outcome.status == "refused"
    assert github.calls == []
    assert states(rig) == ["prepared_to_send", "refused"]
    assert last(rig).reasons == (REFUSED, f"ar7_repository_settings:{found.status}", *found.reasons)
    assert not publication_attempts.latched(rig.workspace)


def test_path_b_changed_after_authorization_never_pushes(
    rig_b: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = offered(rig_b)
    pushes = Pushes(monkeypatch)
    install(
        monkeypatch,
        rig,
        [passed(), not_passed("unavailable", "runner_identity: path B")],
        lambda: pushes.count,
    )

    outcome = execute(rig.request(), simulation_b(rig))

    assert outcome.status == "refused"
    assert pushes.count == 0


def test_sealed_evidence_of_a_pass_is_never_the_pre_mutation_result(
    rig_a: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller holding genuine evidence of a pass still faces the engine's own read."""
    rig = offered(rig_a)
    github = stub(rig)
    judge = install(
        monkeypatch, rig, [passed(), not_passed("failed", "rulesets: changed")], lambda: 0
    )
    attempt = next_attempt_id(rig.request())
    context = AuthorizationContext(
        rig.inputs,
        rig.root,
        rig.clone,
        lambda: github.head(github.repository, "main"),
        NOW,
        attempt,
        "simulation",
        AdapterFacts(app=github.identity),
        rig.anchoring(),
        rig.workspace,
        rig.ledger,
        rig.quarantine,
        rig.source_log,
    )
    evidence = authorize(context)
    sealed = next(c for c in evidence.checks if c.name == "ar7_repository_settings")
    assert sealed.status == "passed"

    outcome = publish_authorized(evidence, rig.request(), simulation_a(github))

    assert outcome.status == "refused"
    assert github.calls == []
    assert len(judge.calls) == 2


# --- after the send: unchanged ----------------------------------------------------------------


def test_an_ambiguous_send_after_a_passing_recheck_stays_outcome_unknown(
    rig_a: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = offered(rig_a)
    github = stub(rig)
    github.fault = "lost"
    install(monkeypatch, rig, [passed(), passed()], lambda: len(github.calls))

    outcome = execute(rig.request(), simulation_a(github))

    assert outcome.status == "outcome_unknown"
    assert states(rig) == ["prepared_to_send", "outcome_unknown"]
    assert publication_attempts.latched(rig.workspace)
    assert execute(rig.request(), simulation_a(github)).status == "recovery_required"
