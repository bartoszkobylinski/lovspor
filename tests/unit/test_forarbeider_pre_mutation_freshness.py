"""AR7c-6: the accepted GitHub read must still be fresh at the mutation itself (#1046, #738).

The pre-mutation recheck passes on a read valid for at most
:data:`~lovspor.forarbeider.github_protection_models.OBSERVATION_FRESH_SECONDS`.
After it, the engine still writes the recheck record (fsync), proves the
sandbox, re-hashes the clone (path A), builds the payload and the transport,
and only then posts (A6) or pushes (B9). None of those steps has an upper
bound in time.

These tests hold the engine clock (``github_recheck._CLOCK``) and move it
forward inside each of those steps. A read that expired on the way must never
send: nothing is posted or pushed, and the attempt is recorded ``refused``
with a precise reason, never ``outcome_unknown``, with no latch.

The engine's judgement is a spy (``judged``) that passes with a verified
verdict whose timestamps follow the engine clock. Path B never passes for real
(its runner identity stays ``unknown``, proved in
``test_forarbeider_ar7_pre_mutation_gate``); its cases here only show that the
same guard sits before B9.
"""

import dataclasses
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import (
    github_recheck,
    publication_attempts,
    publication_path_a,
    publication_path_b,
    publication_sandbox,
)
from lovspor.forarbeider.github_observation import SignedEvidence
from lovspor.forarbeider.github_observation_models import (
    SIGNED_REQUIREMENTS,
    SignedProtectionVerdict,
)
from lovspor.forarbeider.github_protection_models import OBSERVATION_FRESH_SECONDS, Requirement
from lovspor.forarbeider.publication_execute import Simulation, execute
from lovspor.forarbeider.publication_execution_models import AuthorizationCheck
from lovspor.forarbeider.publication_repository_settings import ProtectionOffer, SettingsClaim
from lovspor.forarbeider.publication_sandbox import SimulatedGitHub
from tests.unit.forarbeider_execution_support import APP, NOW, KeySigner, Rig, make_rig
from tests.unit.forarbeider_publication_support import git
from tests.unit.forarbeider_release_control_support import BOT

JUDGED = "lovspor.forarbeider.publication_repository_settings.judged"
EXPIRED = "pre_mutation_recheck_expired"
FOLDER = "pre-mutation-rechecks"
#: The read was taken this long before it was judged.
AGE = timedelta(seconds=5)
WINDOW = timedelta(seconds=OBSERVATION_FRESH_SECONDS)
LATE = WINDOW + timedelta(seconds=1)


class Clock:
    """The engine clock, held still: it moves only when a test moves it."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def verified(clock: Clock) -> SignedProtectionVerdict:
    """A verified verdict judged now, on a read taken :data:`AGE` ago."""
    observed = clock.now - AGE
    return SignedProtectionVerdict(
        repository="bartoszkobylinski/lovspor-forarbeider",
        repository_id=1,
        evidence_sha256=None,
        sequence=None,
        observed_at=observed,
        checked_at=clock.now,
        valid_until=observed + WINDOW,
        rulesets=(),
        requirements=tuple(Requirement(name=n, status="pass") for n in SIGNED_REQUIREMENTS),
        missing=(),
        contradictions=(),
        status="verified",
    )


class Judge:
    """The engine's judgement, replaced: it passes, with a verdict on the engine clock."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.calls = 0

    def __call__(self, offer: ProtectionOffer | None, claim: SettingsClaim) -> Any:
        self.calls += 1
        check = AuthorizationCheck(name="ar7_repository_settings", status="passed")
        return check, verified(self.clock)


class World:
    """The held clock, the judge, and the spies on A6 and B9."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.patch = monkeypatch
        self.clock = Clock()
        self.judge = Judge(self.clock)
        self.pushes = 0
        monkeypatch.setattr(github_recheck, "_CLOCK", self.clock)
        monkeypatch.setattr(JUDGED, self.judge)
        real = publication_path_b.push

        def push(*args: Any) -> Any:
            self.pushes += 1
            return real(*args)

        monkeypatch.setattr(publication_path_b, "push", push)

    def delay(self, owner: object, name: str, by: timedelta, when: Callable[..., bool]) -> None:
        """``owner.name`` takes ``by`` on the engine clock whenever ``when`` holds for its call."""
        real = getattr(owner, name)

        def slow(*args: Any, **kwargs: Any) -> Any:
            if when(*args, **kwargs):
                self.clock.now += by
            return real(*args, **kwargs)

        self.patch.setattr(owner, name, slow)

    def slow_record(self, by: timedelta) -> None:
        """The recheck record's durable write (``create_once``: write, fsync, link) is slow."""
        self.delay(
            publication_attempts, "create_once", by, lambda folder, *_: Path(folder).name == FOLDER
        )


def always(*_: Any, **__: Any) -> bool:
    return True


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    return World(monkeypatch)


def offered(rig: Rig) -> Rig:
    """An AR7 offer without a runner report: only the verdict bounds the read here."""
    offer = ProtectionOffer(SignedEvidence(b"{}", b"x"), None, None)
    return dataclasses.replace(rig, inputs=rig.inputs._replace(protection=offer))


@pytest.fixture
def rig_a(tmp_path: Path) -> Rig:
    return offered(make_rig(tmp_path / "a", "A"))


@pytest.fixture
def rig_b(tmp_path: Path) -> Rig:
    return offered(make_rig(tmp_path / "b", "B"))


def run_a(rig: Rig) -> tuple[Any, SimulatedGitHub]:
    github = SimulatedGitHub(head_oid=rig.base, identity=APP)
    return execute(rig.request(), Simulation(clock=lambda: NOW, transport=github)), github


def run_b(rig: Rig) -> Any:
    signer = KeySigner(BOT, rig.bot)
    return execute(rig.request(), Simulation(clock=lambda: NOW, remote=rig.remote, signer=signer))


def records(rig: Rig) -> list[Any]:
    return publication_attempts.records(rig.workspace, rig.transaction.transaction_id)


def expired(rig: Rig) -> None:
    """Refused for an expired read: before the send, explained, and with no latch."""
    history = records(rig)
    assert [r.state for r in history] == ["prepared_to_send", "refused"]
    assert history[-1].reasons[0] == EXPIRED, history[-1].reasons
    assert not publication_attempts.latched(rig.workspace)


# --- fresh at the boundary: the send goes ahead --------------------------------------------------


def test_a_read_still_fresh_at_the_post_publishes(rig_a: Rig, world: World) -> None:
    outcome, github = run_a(rig_a)

    assert outcome.status == "published"
    assert len(github.calls) == 1


# --- a delay after the recheck, before A6 ------------------------------------------------------


def test_a_slow_durable_record_write_expires_the_read_before_the_post(
    rig_a: Rig, world: World
) -> None:
    world.slow_record(LATE)

    outcome, github = run_a(rig_a)

    assert outcome.status == "refused"
    assert github.calls == []
    expired(rig_a)


def test_a_slow_path_a_payload_expires_the_read_before_the_post(rig_a: Rig, world: World) -> None:
    world.delay(publication_path_a, "payload_of", LATE, always)

    outcome, github = run_a(rig_a)

    assert outcome.status == "refused"
    assert github.calls == []
    expired(rig_a)


def test_a_slow_transport_preparation_expires_the_read_before_the_post(
    rig_a: Rig, world: World
) -> None:
    world.delay(publication_sandbox, "verified_transport", LATE, always)

    outcome, github = run_a(rig_a)

    assert outcome.status == "refused"
    assert github.calls == []
    expired(rig_a)


# --- the clock boundary at expiry --------------------------------------------------------------


@pytest.mark.parametrize(
    ("past", "status", "posts"),
    [
        (timedelta(0), "published", 1),  # ``now == valid_until`` is still fresh, as when judged
        (timedelta(microseconds=1), "refused", 0),
    ],
)
def test_the_boundary_is_the_verdicts_valid_until(
    rig_a: Rig, world: World, past: timedelta, status: str, posts: int
) -> None:
    """Moved, in the last step before A6, to exactly ``valid_until``, then 1 µs past."""
    to_the_end = WINDOW - AGE + past
    world.delay(publication_path_a, "payload_of", to_the_end, always)

    outcome, github = run_a(rig_a)

    assert outcome.status == status
    assert len(github.calls) == posts


# --- path B: the same guard before B9 ------------------------------------------------------------


@pytest.mark.parametrize("slow", ["record", "remote"])
def test_a_read_expired_before_b9_never_pushes(rig_b: Rig, world: World, slow: str) -> None:
    if slow == "record":
        world.slow_record(LATE)
    else:
        world.delay(publication_sandbox, "verified_remote", LATE, always)

    outcome = run_b(rig_b)

    assert outcome.status == "refused"
    assert world.pushes == 0
    assert git(rig_b.bare, "rev-parse", "main") == rig_b.base
    expired(rig_b)


def test_path_b_still_fresh_at_b9_pushes_once(rig_b: Rig, world: World) -> None:
    outcome = run_b(rig_b)

    assert outcome.status == "published"
    assert world.pushes == 1


# --- what is recorded, and what comes next -------------------------------------------------------


def test_the_expiry_is_explained_and_the_recheck_record_is_kept(rig_a: Rig, world: World) -> None:
    world.slow_record(LATE)

    outcome, _ = run_a(rig_a)

    assert outcome.attempt is not None
    reasons = records(rig_a)[-1].reasons
    assert reasons[0] == EXPIRED
    assert any("valid_until" in r for r in reasons), reasons
    kept = rig_a.workspace / FOLDER / f"{outcome.attempt.attempt_id}.json"
    text = kept.read_text().replace(" ", "")
    assert '"status":"passed"' in text  # the recheck passed when it was made; the record says so


def test_an_expired_read_is_not_retried_blindly(rig_a: Rig, world: World) -> None:
    """The next ``execute`` is a new attempt, read and judged again; only then does it send."""
    world.slow_record(LATE)
    first, github = run_a(rig_a)
    rechecks = world.judge.calls

    world.patch.setattr(publication_attempts, "create_once", _create_once)
    second = execute(rig_a.request(), Simulation(clock=lambda: NOW, transport=github))

    assert (first.status, second.status) == ("refused", "published")
    assert world.judge.calls == rechecks + 2  # authorized and rechecked anew
    assert len(github.calls) == 1
    states = [r.state for r in records(rig_a)]
    assert states == ["prepared_to_send", "refused", "prepared_to_send", "published"]
    assert not publication_attempts.latched(rig_a.workspace)


_create_once = publication_attempts.create_once
