"""AR7c-5: ``ar7_repository_settings`` from the engine's own recheck, never from a caller (#1046).

Before AR7c-5 the authorization check was hard-coded ``unavailable``, and the
AR7c-3 gate with AR7c-4A's runner identity was reached by nothing on the
publication path. These tests judge the check through the real engine:

- owner, observer, witness and runner signatures are ``ssh-keygen``
  signatures, over the trust root the engine pins;
- the engine's read goes over TLS to the AR7c-3 fixture GitHub
  (``forarbeider_github_api_fixture``), never to the real ``api.github.com``;
- the runner's report is the AR7c-4A recorded-shape fixture
  (``forarbeider_github_runner_support``).

Nothing here establishes production trust: the pins are set by
``monkeypatch`` in the test world only, and the shipped engine has none.
"""

from collections.abc import Iterator
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import github_runner_identity
from lovspor.forarbeider.github_observation import SignedEvidence
from lovspor.forarbeider.github_runner_identity import SignedRunnerReport, runner_challenge
from lovspor.forarbeider.github_runner_identity_models import installation_repositories_path
from lovspor.forarbeider.publication_execution_models import (
    WAIVABLE_IN_SIMULATION,
    AuthorizationCheck,
    PublicationSettings,
    decide,
)
from lovspor.forarbeider.publication_repository_settings import (
    PENDING_REASON,
    ProtectionOffer,
    SettingsClaim,
    repository_settings,
)
from tests.unit.forarbeider_github_api_fixture import Pki, make_pki
from tests.unit.forarbeider_github_observation_support import make_observer, publish_once
from tests.unit.forarbeider_github_protection_support import TAGS as TAG_RULESET
from tests.unit.forarbeider_github_protection_support import ruleset
from tests.unit.forarbeider_github_runner_support import (
    RUNNER,
    RunnerGitHub,
    report_of,
    signed_report,
)
from tests.unit.test_forarbeider_github_trusted_recheck import World


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> Pki:
    return make_pki(tmp_path_factory.mktemp("pki"))


@pytest.fixture
def world(tmp_path: Path, pki: Pki, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    """AR7c-3's engine world: pinned in this test only, against the fixture GitHub."""
    built = World(make_observer(tmp_path), pki, monkeypatch)
    yield built
    for server in built.servers:
        server.close()


ATTEMPT = sha256(b"attempt-1").hexdigest()
TRANSACTION = sha256(b"transaction-1").hexdigest()
CHALLENGE = runner_challenge(ATTEMPT, TRANSACTION)


def settings(**changes: Any) -> PublicationSettings:
    fields: dict[str, Any] = {"path": "A", "app": RUNNER, "bot_principal": "test-bot"}
    return PublicationSettings(**(fields | changes))


def claim(**changes: Any) -> SettingsClaim:
    fields: dict[str, Any] = {
        "settings": settings(),
        "attempt_id": ATTEMPT,
        "transaction_id": TRANSACTION,
    }
    return SettingsClaim(**(fields | changes))


def report(
    world: World,
    key: str = "runner",
    github: RunnerGitHub | None = None,
    nonce: str = CHALLENGE,
    **changes: Any,
) -> SignedRunnerReport:
    """The runner's signed report of itself, read just now, answering ``nonce``."""
    found = report_of(github, end=changes.get("end", world.clock.now), nonce=nonce)
    return signed_report(world.rig.runner_keys[key], found)


def offer(
    world: World, runner: SignedRunnerReport | None = None, **changes: Any
) -> ProtectionOffer:
    _, signed = publish_once(world.rig)
    fields: dict[str, Any] = {
        "evidence": signed,
        "anchor": world.rig.at(world.clock.now),
        "runner_report": runner if runner is not None else report(world),
    }
    return ProtectionOffer(**(fields | changes))


def judged(world: World, found: ProtectionOffer | None, **changes: Any) -> AuthorizationCheck:
    return repository_settings(found, claim(**changes))


def has(check: AuthorizationCheck, text: str) -> bool:
    return any(text in reason for reason in check.reasons)


# --- absent inputs ------------------------------------------------------------------------------


def test_no_offer_stays_unavailable_as_before() -> None:
    check = repository_settings(None, claim())

    assert check.name == "ar7_repository_settings"
    assert (check.status, check.reasons) == ("unavailable", (PENDING_REASON,))
    assert PENDING_REASON == "repository_settings_unverified_ar7_pending"


def test_the_shipped_engine_has_no_reader_and_stays_unavailable() -> None:
    """No engine pin ships: whatever is offered, nothing is read and nothing passes."""
    held = ProtectionOffer(SignedEvidence(b"{}", b"sig"), None, SignedRunnerReport(b"{}", b""))

    check = repository_settings(held, claim())

    assert check.status == "unavailable"
    assert has(check, "reader_unconfigured")


def test_no_runner_report_is_unavailable(world: World) -> None:
    check = judged(world, offer(world, runner_report=None))

    assert check.status == "unavailable"
    assert has(check, "runner_identity: no runner report")


def test_no_owner_approval_of_the_runner_installation_is_unavailable(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(github_runner_identity, "ENGINE_RUNNER_APPROVAL_SHA256", None)

    check = judged(world, offer(world))

    assert check.status == "unavailable"
    assert has(check, "runner_approval_absent")


def test_no_anchor_is_unavailable(world: World) -> None:
    check = judged(world, offer(world, anchor=None))

    assert check.status == "unavailable"
    assert has(check, "evidence_anchor")


# --- the positive path, in the test world only ---------------------------------------------------


def test_a_verified_engine_recheck_for_this_attempt_passes(world: World) -> None:
    check = judged(world, offer(world))

    assert (check.status, check.reasons) == ("passed", ())


def test_a_rotated_runner_key_bound_to_the_same_app_passes(world: World) -> None:
    check = judged(world, offer(world, report(world, key="rotated")))

    assert check.status == "passed", check.reasons


def test_a_passed_check_is_the_same_simulation_decision_as_the_old_waiver(world: World) -> None:
    """Nothing gets more permissive: a pass decides what the waiver did; production denies."""
    passed = judged(world, offer(world))
    waived = repository_settings(None, claim())
    assert "ar7_repository_settings" in WAIVABLE_IN_SIMULATION

    assert decide((passed,), "simulation")[0] == decide((waived,), "simulation")[0]
    assert decide((passed,), "production")[0] == "denied"


# --- the runner key ------------------------------------------------------------------------------


def test_a_forged_runner_signature_is_unavailable(world: World) -> None:
    good = report(world)
    # The runner's genuine signature, but over other bytes: not a signature of these.
    forged = SignedRunnerReport(good.data, report(world, nonce="b" * 64).signature)

    check = judged(world, offer(world, forged))

    assert check.status == "unavailable"
    assert has(check, "runner report signature")


def test_a_tampered_runner_report_is_unavailable(world: World) -> None:
    good = report(world)
    tampered = SignedRunnerReport(good.data.replace(b'"metadata"', b'"metadatx"'), good.signature)

    assert judged(world, offer(world, tampered)).status == "unavailable"


def test_a_key_bound_to_another_app_is_unavailable(world: World) -> None:
    check = judged(world, offer(world, report(world, key="foreign")))

    assert check.status == "unavailable"
    assert has(check, "not bound to the runner App")


def test_a_key_bound_to_no_app_is_unavailable(world: World) -> None:
    check = judged(world, offer(world, report(world, key="unbound")))

    assert check.status == "unavailable"
    assert has(check, "not bound to the runner App")


def test_a_revoked_runner_key_is_unavailable_and_its_rotation_still_passes(
    tmp_path: Path, pki: Pki, monkeypatch: pytest.MonkeyPatch
) -> None:
    revoked = World(make_observer(tmp_path, revoked=("runner",)), pki, monkeypatch)
    try:
        old = judged(revoked, offer(revoked, report(revoked)))
        new = judged(revoked, offer(revoked, report(revoked, key="rotated")))
    finally:
        for server in revoked.servers:
            server.close()

    assert old.status == "unavailable"
    assert has(old, "runner report signature")
    assert new.status == "passed", new.reasons


# --- replay: the report answers this attempt ------------------------------------------------------


def test_a_report_for_another_attempt_is_not_accepted(world: World) -> None:
    """The RED: a fresh, genuine report for attempt 1 replayed into attempt 2."""
    other = sha256(b"attempt-2").hexdigest()

    check = judged(world, offer(world), attempt_id=other)

    assert check.status == "unavailable"
    assert has(check, "does not answer this attempt")


def test_a_report_for_another_transaction_is_not_accepted(world: World) -> None:
    other = sha256(b"transaction-2").hexdigest()

    check = judged(world, offer(world), transaction_id=other)

    assert check.status == "unavailable"
    assert has(check, "does not answer this attempt")


def test_a_report_with_an_arbitrary_nonce_is_not_accepted(world: World) -> None:
    check = judged(world, offer(world, report(world, nonce="a" * 64)))

    assert check.status == "unavailable"
    assert has(check, "does not answer this attempt")


def test_the_challenge_binds_attempt_and_transaction_in_order() -> None:
    assert runner_challenge(ATTEMPT, TRANSACTION) != runner_challenge(TRANSACTION, ATTEMPT)
    assert len(CHALLENGE) == 64
    assert int(CHALLENGE, 16) >= 0


def test_a_stale_runner_report_is_unavailable(world: World) -> None:
    stale = report(world, end=world.clock.now - timedelta(minutes=5))

    check = judged(world, offer(world, stale))

    assert check.status == "unavailable"
    assert has(check, "not fresh")


def test_a_malformed_runner_report_is_unavailable(world: World) -> None:
    check = judged(world, offer(world, SignedRunnerReport(b"{}", b"")))

    assert check.status == "unavailable"
    assert has(check, "runner report malformed")


# --- what the runner shows: wrong installation, account, repository, scope ----------------------


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"id": RUNNER.installation_id + 1}, "installation is"),
        ({"account": {"login": "someone-else", "type": "Organization"}}, "installation_account"),
        ({"repository_selection": "all"}, "installation_selection"),
        ({"permissions": {"contents": "write", "metadata": "read", "actions": "write"}}, "perm"),
        ({"suspended_at": "2026-11-29T12:00:00Z"}, "installation_suspended_at"),
    ],
)
def test_a_runner_showing_another_installation_fails(
    world: World, change: dict[str, Any], text: str
) -> None:
    github = RunnerGitHub()
    github.installation |= change

    check = judged(world, offer(world, report(world, github=github)))

    assert check.status == "failed"
    assert has(check, text), check.reasons


def test_a_runner_installation_on_another_repository_too_fails(world: World) -> None:
    github = RunnerGitHub()
    github.repositories.append({"id": 9_999, "full_name": "bartoszkobylinski/elsewhere"})

    check = judged(world, offer(world, report(world, github=github)))

    assert check.status == "failed"
    assert has(check, "repositories")


def test_an_incomplete_paginated_listing_fails(world: World) -> None:
    """``total_count`` names two repositories, the page lists one: never read as complete."""
    github = RunnerGitHub()
    page = {
        "total_count": 2,
        "repository_selection": "selected",
        "repositories": github.repositories,
    }
    github.overrides[installation_repositories_path()] = (200, page)

    check = judged(world, offer(world, report(world, github=github)))

    assert check.status == "failed"
    assert has(check, "repositories")


def test_a_runner_that_could_not_read_its_installation_is_unavailable(world: World) -> None:
    """A suspended installation, or GitHub down, for the runner: nothing shown, nothing passes."""
    github = RunnerGitHub()
    github.overrides[installation_repositories_path()] = (
        403,
        {"message": "This GitHub App installation is currently suspended."},
    )

    check = judged(world, offer(world, report(world, github=github)))

    assert check.status == "unavailable"
    assert has(check, "could not read")


# --- runner, engine and settings disagree --------------------------------------------------------


def test_settings_for_another_runner_app_than_the_engine_pin_fail(world: World) -> None:
    other = RUNNER.model_copy(update={"app_id": RUNNER.app_id + 7})

    check = judged(world, offer(world), settings=settings(app=other))

    assert check.status == "failed"
    assert has(check, "settings_not_the_engine_pinned_expectation")


def test_settings_for_path_b_against_a_path_a_pin_fail(world: World) -> None:
    check = judged(world, offer(world), settings=settings(path="B", app=None))

    assert check.status == "failed"
    assert has(check, "settings_not_the_engine_pinned_expectation")


def test_a_concealed_change_the_engine_reads_is_unavailable(world: World) -> None:
    held = offer(world)
    tag = ruleset(world.api.config, TAG_RULESET)
    tag["rules"] = [r for r in tag["rules"] if r["type"] != "deletion"]
    tag["updated_at"] = "2026-11-29T12:00:10.000+00:00"

    check = judged(world, held)

    assert check.status == "unavailable"
    assert has(check, "send_recheck")


def test_github_unreachable_for_the_engine_is_unavailable(world: World) -> None:
    held = offer(world)
    world.servers[0].close()

    check = judged(world, held)

    assert check.status == "unavailable"
    assert has(check, "send_recheck")


def test_unsafe_evidence_fails_and_is_never_waived(world: World) -> None:
    """A runner that reports trouble is believed: the check fails, and a simulation denies."""
    github = RunnerGitHub()
    github.installation |= {"suspended_at": "2026-11-29T12:00:00Z"}

    check = judged(world, offer(world, report(world, github=github)))

    assert check.status == "failed"
    assert decide((check,), "simulation") == ("denied", ("ar7_repository_settings",), ())
