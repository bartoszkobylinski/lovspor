"""AR7c-6: what the pre-mutation recheck refuses, judged by the real engine (#1046, #738).

The engine's read goes over TLS to the AR7c-3 fixture GitHub; the runner's
report is AR7c-4A's recorded-shape fixture; owner, observer, witness and runner
signatures are ``ssh-keygen`` signatures over the trust root the engine pins.
The pins are set by ``monkeypatch`` in this test world only: nothing here
establishes production trust, and the shipped engine has none.

Each case first passes the authorization-time check, then changes GitHub, the
runner or the engine, and shows that a **new** read just before the send
refuses, with nothing taken from the earlier pass. Where the send happens and
that nothing follows a refusal is ``test_forarbeider_pre_mutation_execute``'s.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import github_reader_config, github_runner_identity
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_observation_models import SIGNED_BEYOND
from lovspor.forarbeider.github_protection_models import OBSERVATION_FRESH_SECONDS
from lovspor.forarbeider.github_runner_identity_models import (
    RunnerIdentityReport,
    installation_repositories_path,
)
from lovspor.forarbeider.publication_pre_mutation import (
    EXPIRED,
    FOLDER,
    REFUSED,
    BeforeSend,
    PreMutationRecheck,
    expired_at_send,
    recheck_before_send,
)
from lovspor.forarbeider.publication_repository_settings import (
    ProtectionOffer,
    SettingsClaim,
    repository_settings,
)
from tests.unit.forarbeider_github_api_fixture import RECHECK_READER, Pki, make_pki
from tests.unit.forarbeider_github_observation_support import make_observer
from tests.unit.forarbeider_github_protection_support import (
    TAGS,
    read_only,
    ruleset,
    safe_config,
)
from tests.unit.forarbeider_github_runner_support import RUNNER, RunnerGitHub
from tests.unit.test_forarbeider_ar7_repository_settings import (
    ATTEMPT,
    TRANSACTION,
    claim,
    offer,
    report,
    settings,
)
from tests.unit.test_forarbeider_github_trusted_recheck import World

AUTHORIZATION = sha256(b"authorization-evidence").hexdigest()
AT = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
MINTS = ("POST", f"/app/installations/{RECHECK_READER.installation_id}/access_tokens")


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> Pki:
    return make_pki(tmp_path_factory.mktemp("pki"))


@pytest.fixture
def world(tmp_path: Path, pki: Pki, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    built = World(make_observer(tmp_path / "observer"), pki, monkeypatch)
    yield built
    for server in built.servers:
        server.close()


def before(
    workspace: Path, held: ProtectionOffer | None, chosen: SettingsClaim | None = None
) -> BeforeSend:
    workspace.mkdir(mode=0o700, exist_ok=True)
    return BeforeSend(held, chosen or claim(), workspace, AUTHORIZATION, AT)


def authorized(held: ProtectionOffer) -> None:
    """The authorization-time check, as AR7c-5 makes it: it passes first, every time."""
    check = repository_settings(held, claim())
    assert check.status == "passed", check.reasons


def rechecked(held: BeforeSend) -> tuple[str, ...]:
    """Why the recheck refuses; empty when it passed (its bound is the freshness tests')."""
    return recheck_before_send(held).refused


def kept(workspace: Path) -> PreMutationRecheck:
    return PreMutationRecheck.model_validate_json(
        (workspace / FOLDER / f"{ATTEMPT}.json").read_bytes()
    )


def refused(found: tuple[str, ...], status: str, text: str) -> None:
    assert found[:2] == (REFUSED, f"ar7_repository_settings:{status}"), found
    assert any(text in reason for reason in found[2:]), found


# --- the pass, and what is kept ----------------------------------------------------------------


def test_a_verified_new_read_lets_the_send_go_ahead_and_is_kept_apart(
    world: World, tmp_path: Path
) -> None:
    held = offer(world)
    authorized(held)
    mints = world.api.requests.count(MINTS)

    found = rechecked(before(tmp_path / "w", held))

    assert found == ()
    assert world.api.requests.count(MINTS) == mints + 1  # one new read of its own
    record = kept(tmp_path / "w")
    assert (record.attempt_id, record.transaction_id, record.path) == (ATTEMPT, TRANSACTION, "A")
    assert record.authorization_sha256 == AUTHORIZATION
    assert record.check.status == "passed"
    assert record.verdict is not None and record.verdict.status == "verified"
    assert record.verdict.checked_at > AT - timedelta(days=1)


def test_a_verified_pass_is_bounded_by_its_reads_and_expires_on_the_engine_clock(
    world: World, tmp_path: Path
) -> None:
    """The real engine's pass: bounded by the evidence and the runner report, never longer."""
    held = offer(world)
    gate = recheck_before_send(before(tmp_path / "w", held))
    record = kept(tmp_path / "w")
    assert gate.refused == ()
    assert record.verdict is not None and record.verdict.valid_until is not None
    assert held.runner_report is not None
    ran = RunnerIdentityReport.model_validate_json(held.runner_report.data).ended_at
    bound = min(record.verdict.valid_until, ran + timedelta(seconds=OBSERVATION_FRESH_SECONDS))
    assert (gate.checked_at, gate.valid_until) == (record.verdict.checked_at, bound)
    assert record.valid_until == bound  # kept with the record, before anything is sent

    assert expired_at_send(gate) == ()
    world.clock.now = bound - timedelta(milliseconds=500)  # the clock steps 0.5 s per read
    assert expired_at_send(gate) == ()
    found = expired_at_send(gate)
    assert found[0] == EXPIRED and bound.isoformat() in found[1]


def test_an_attempt_is_rechecked_once(world: World, tmp_path: Path) -> None:
    held = offer(world)
    assert rechecked(before(tmp_path / "w", held)) == ()

    with pytest.raises(ForarbeiderRefusedError, match="corpus_tree_mismatch"):
        rechecked(before(tmp_path / "w", held))


def test_a_refusal_is_kept_with_its_reasons(world: World, tmp_path: Path) -> None:
    found = rechecked(before(tmp_path / "w", None))

    refused(found, "unavailable", "repository_settings_unverified_ar7_pending")
    record = kept(tmp_path / "w")
    assert record.check.status == "unavailable"
    assert record.verdict is None


# --- protection changed after authorization ------------------------------------------------------


def test_a_ruleset_changed_after_authorization_refuses(world: World, tmp_path: Path) -> None:
    held = offer(world)
    authorized(held)
    tag = ruleset(world.api.config, TAGS)
    tag["rules"] = [r for r in tag["rules"] if r["type"] != "deletion"]
    tag["updated_at"] = "2026-11-29T12:00:10.000+00:00"

    found = rechecked(before(tmp_path / "w", held))

    refused(found, "unavailable", "send_recheck")


def test_a_new_write_deploy_key_after_authorization_refuses(world: World, tmp_path: Path) -> None:
    held = offer(world)
    authorized(held)
    world.api.config["keys"] = [{"id": 9, "read_only": False, "title": "added"}]

    refused(rechecked(before(tmp_path / "w", held)), "unavailable", "send_recheck")


def test_a_bypass_only_change_stays_invisible_and_named(world: World, tmp_path: Path) -> None:
    """Not closed by AR7c-6: a read-only reader is shown no bypass list (AR7c-3)."""
    held = offer(world)
    authorized(held)
    administered = safe_config()
    intruder = {"actor_id": 999_001, "actor_type": "Integration", "bypass_mode": "always"}
    ruleset(administered, TAGS)["bypass_actors"] = [intruder]
    world.api.config = read_only(administered)

    found = rechecked(before(tmp_path / "w", held))

    assert found == ()
    verdict = kept(tmp_path / "w").verdict
    assert verdict is not None
    assert "bypass_only_changes_are_invisible_to_the_read_only_send_recheck" in SIGNED_BEYOND
    assert "rules_changed_between_the_send_recheck_and_the_push" in verdict.beyond_github_api


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"permissions": {"contents": "write", "metadata": "read", "actions": "write"}}, "perm"),
        ({"id": RUNNER.installation_id + 1}, "installation is"),
        ({"account": {"login": "someone-else", "type": "Organization"}}, "installation_account"),
        ({"suspended_at": "2026-11-29T12:00:00Z"}, "installation_suspended_at"),
    ],
)
def test_a_runner_installation_changed_after_authorization_fails(
    world: World, tmp_path: Path, change: dict[str, Any], text: str
) -> None:
    authorized(offer(world))
    github = RunnerGitHub()
    github.installation |= change

    found = rechecked(before(tmp_path / "w", offer(world, report(world, github=github))))

    refused(found, "failed", text)


def test_an_incomplete_listing_before_the_send_fails(world: World, tmp_path: Path) -> None:
    github = RunnerGitHub()
    page = {
        "total_count": 2,
        "repository_selection": "selected",
        "repositories": github.repositories,
    }
    github.overrides[installation_repositories_path()] = (200, page)

    found = rechecked(before(tmp_path / "w", offer(world, report(world, github=github))))

    refused(found, "failed", "repositories")


# --- stale, altered or replayed ------------------------------------------------------------------


def test_an_engine_read_that_is_no_longer_fresh_refuses(world: World, tmp_path: Path) -> None:
    held = offer(world)
    authorized(held)
    world.clock.now += timedelta(seconds=400)

    found = rechecked(before(tmp_path / "w", held))

    assert found and found[0] == REFUSED


def test_a_runner_report_altered_after_authorization_refuses(world: World, tmp_path: Path) -> None:
    held = offer(world)
    authorized(held)
    good = held.runner_report
    assert good is not None
    altered = good._replace(data=good.data.replace(b'"metadata"', b'"metadatx"'))

    found = rechecked(before(tmp_path / "w", held._replace(runner_report=altered)))

    refused(found, "unavailable", "runner_identity")


def test_a_report_answering_another_attempt_refuses(world: World, tmp_path: Path) -> None:
    """The authorization's report replayed into the next attempt's send."""
    held = offer(world)
    authorized(held)
    later = claim(attempt_id=sha256(b"attempt-2").hexdigest())

    found = rechecked(before(tmp_path / "w", held, later))

    refused(found, "unavailable", "does not answer this attempt")


def test_a_report_with_an_arbitrary_nonce_refuses(world: World, tmp_path: Path) -> None:
    found = rechecked(before(tmp_path / "w", offer(world, report(world, nonce="a" * 64))))

    refused(found, "unavailable", "does not answer this attempt")


# --- mismatched repository or runner, path B ----------------------------------------------------


def test_settings_for_another_runner_app_refuse(world: World, tmp_path: Path) -> None:
    other = RUNNER.model_copy(update={"app_id": RUNNER.app_id + 7})

    found = rechecked(before(tmp_path / "w", offer(world), claim(settings=settings(app=other))))

    refused(found, "failed", "settings_not_the_engine_pinned_expectation")


def test_path_b_never_passes(world: World, tmp_path: Path) -> None:
    """Its publisher is not a GitHub App: never weakened to get a positive result."""
    path_b = claim(settings=settings(path="B", app=None))

    found = rechecked(before(tmp_path / "w", offer(world), path_b))

    assert found and found[0] == REFUSED
    assert kept(tmp_path / "w").path == "B"


def test_path_b_with_its_own_reader_pin_still_never_passes(world: World, tmp_path: Path) -> None:
    """Even with the reader pinned to path B, its runner identity is ``unknown``: no pass."""
    expectation = world.config.expectation
    protection = expectation.protection.model_copy(update={"path": "B", "runner": None})
    world.wire(
        world.config.model_copy(
            update={"expectation": expectation.model_copy(update={"protection": protection})}
        )
    )
    path_b = claim(settings=settings(path="B", app=None))

    found = rechecked(before(tmp_path / "w", offer(world), path_b))

    assert found and found[0] == REFUSED
    verdict = kept(tmp_path / "w").verdict
    assert verdict is None or verdict.status != "verified"


# --- trust pins, credentials, GitHub ----------------------------------------------------------


def test_no_reader_pin_refuses(world: World, tmp_path: Path) -> None:
    held = offer(world)
    authorized(held)
    world.monkeypatch.setattr(github_reader_config, "ENGINE_READER_CONFIG_SHA256", None)

    refused(rechecked(before(tmp_path / "w", held)), "unavailable", "reader_unconfigured")


def test_no_runner_approval_pin_refuses(world: World, tmp_path: Path) -> None:
    held = offer(world)
    authorized(held)
    world.monkeypatch.setattr(github_runner_identity, "ENGINE_RUNNER_APPROVAL_SHA256", None)

    refused(rechecked(before(tmp_path / "w", held)), "unavailable", "runner_approval_absent")


def test_a_missing_reader_key_refuses(world: World, tmp_path: Path) -> None:
    held = offer(world)
    authorized(held)
    missing = world.config.model_copy(update={"private_key_file": str(tmp_path / "absent.pem")})
    world.wire(missing)

    found = rechecked(before(tmp_path / "w", held))

    assert found and found[0] == REFUSED


def test_github_unavailable_before_the_send_refuses(world: World, tmp_path: Path) -> None:
    held = offer(world)
    authorized(held)
    world.servers[0].close()

    refused(rechecked(before(tmp_path / "w", held)), "unavailable", "send_recheck")
