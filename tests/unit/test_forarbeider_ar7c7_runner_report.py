"""AR7c-7: the runner produces its own signed report, and the engine accepts it (#1071, #738).

Until AR7c-7 no code made a runner report outside the tests: AR7c-4A's
``capture_report`` was called only with a recorded-shape ``read`` function,
and the signature was a test helper's. These tests exercise
:func:`~lovspor.forarbeider.github_runner_report.produce_report` instead, end
to end and offline:

    attempt -> runner_challenge -> the runner App's own reads over TLS
    -> signed report -> engine verification -> authorization check
    -> pre-mutation recheck (AR7c-6, with its freshness bound)

The positive case never builds a report by hand. Everything runs against the
local fixture GitHub (``forarbeider_github_api_fixture`` with
``forarbeider_runner_report_support``) with throwaway keys; the pins are set
by ``monkeypatch`` in this test world only. Nothing here reaches
``api.github.com`` or establishes production trust.
"""

import inspect
from collections.abc import Iterator
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import (
    github_reader_config,
    github_runner_identity,
    github_runner_report,
    github_transport,
    policy_trust,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_protection_models import OBSERVATION_FRESH_SECONDS
from lovspor.forarbeider.github_runner_identity import (
    RunnerRead,
    SignedRunnerReport,
    approved_report,
    runner_challenge,
)
from lovspor.forarbeider.github_runner_identity_models import (
    REPORT_SCOPE,
    RunnerIdentityReport,
    app_path,
    installation_repositories_path,
    runner_reads,
)
from lovspor.forarbeider.github_runner_report import produce_report
from lovspor.forarbeider.policy_trust import (
    PUBLICATION_NAMESPACE,
    RELEASE_NAMESPACE,
    RUNNER_IDENTITY_NAMESPACE,
    SignedBytes,
    check_signature,
    load_trust_root,
)
from lovspor.forarbeider.publication_pre_mutation import (
    EXPIRED,
    BeforeSend,
    expired_at_send,
    recheck_before_send,
)
from lovspor.forarbeider.publication_repository_settings import (
    ProtectionOffer,
    SettingsClaim,
    repository_settings,
)
from tests.unit.forarbeider_authorization_support import new_key, signer_line, trust_root
from tests.unit.forarbeider_github_api_fixture import Pki, make_pki
from tests.unit.forarbeider_github_observation_support import make_observer, publish_once
from tests.unit.forarbeider_github_protection_support import REPO, TAGS, ruleset
from tests.unit.forarbeider_github_runner_support import (
    RUNNER,
    approval,
    report_of,
    signed_report,
)
from tests.unit.forarbeider_runner_report_support import (
    MINT,
    AppKey,
    RunnerSide,
    credentials,
    make_app_key,
)
from tests.unit.test_forarbeider_ar7_repository_settings import ATTEMPT, TRANSACTION, settings
from tests.unit.test_forarbeider_github_trusted_recheck import World

OTHER_ATTEMPT = sha256(b"attempt-2").hexdigest()
AUTHORIZATION = sha256(b"authorization-evidence").hexdigest()
WINDOW = timedelta(seconds=OBSERVATION_FRESH_SECONDS)


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> Pki:
    return make_pki(tmp_path_factory.mktemp("pki"))


@pytest.fixture(scope="module")
def runner_key(tmp_path_factory: pytest.TempPathFactory) -> AppKey:
    return make_app_key(tmp_path_factory.mktemp("runner-app"), "runner-app")


class Runner:
    """The engine world, and the runner App on the same fixture GitHub."""

    def __init__(self, world: World, key: AppKey) -> None:
        self.world, self.key = world, key
        self.side = RunnerSide(key, world.clock)
        world.api.other = self.side
        world.monkeypatch.setattr(github_runner_report, "_CLOCK", world.clock)

    def produce(
        self, attempt: str = ATTEMPT, signing: str = "runner", key: AppKey | None = None
    ) -> SignedRunnerReport:
        keys = self.world.rig.runner_keys
        return produce_report(attempt, TRANSACTION, credentials(key or self.key, keys[signing]))

    def offer(self, signed: SignedRunnerReport) -> ProtectionOffer:
        _, evidence = publish_once(self.world.rig)
        return ProtectionOffer(evidence, self.world.rig.at(self.world.clock.now), signed)


def build(tmp_path: Path, pki: Pki, key: AppKey, monkeypatch: Any, **observer: Any) -> Runner:
    return Runner(World(make_observer(tmp_path / "observer", **observer), pki, monkeypatch), key)


@pytest.fixture
def runner(
    tmp_path: Path, pki: Pki, runner_key: AppKey, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Runner]:
    built = build(tmp_path, pki, runner_key, monkeypatch)
    yield built
    for server in built.world.servers:
        server.close()


def claim(attempt: str = ATTEMPT, **changes: Any) -> SettingsClaim:
    return SettingsClaim(settings(**changes), attempt, TRANSACTION)


def before(workspace: Path, offer: ProtectionOffer, chosen: SettingsClaim) -> BeforeSend:
    workspace.mkdir(mode=0o700, exist_ok=True)
    return BeforeSend(offer, chosen, workspace, AUTHORIZATION, workspace_time(offer))


def workspace_time(offer: ProtectionOffer) -> Any:
    assert offer.runner_report is not None
    return RunnerIdentityReport.model_validate_json(offer.runner_report.data).ended_at


def refused(attempted: Any, text: str) -> None:
    with pytest.raises(ForarbeiderRefusedError) as caught:
        attempted()
    assert text in caught.value.detail, caught.value.detail


def has(reasons: tuple[str, ...], text: str) -> bool:
    return any(text in reason for reason in reasons)


# --- the positive path A, end to end --------------------------------------------------------------


def test_path_a_attempt_to_pre_mutation_recheck_through_the_producer(
    runner: Runner, tmp_path: Path
) -> None:
    signed = runner.produce()

    report = RunnerIdentityReport.model_validate_json(signed.data)
    assert report.nonce == runner_challenge(ATTEMPT, TRANSACTION)
    assert report.runner == RUNNER
    assert report.repository == REPO
    assert report.tokens == dict(runner_reads(RUNNER, REPO))
    assert report.grant["permissions"] == REPORT_SCOPE
    assert "token" not in report.grant
    assert [r.status for r in report.responses] == [200, 200, 200, 200]

    root = load_trust_root(github_reader_config.engine_directory())
    check = check_signature(
        root, SignedBytes(signed.data, signed.signature), RUNNER_IDENTITY_NAMESPACE, report.ended_at
    )
    assert check.verified and check.entry is not None
    assert check.entry.principal == f"runner-app-{RUNNER.app_id}"

    offer = runner.offer(signed)
    authorization = repository_settings(offer, claim())
    assert authorization.status == "passed", authorization.reasons

    gate = recheck_before_send(before(tmp_path / "w", offer, claim()))
    assert gate.refused == ()
    assert gate.valid_until is not None
    assert gate.valid_until <= report.ended_at + WINDOW
    assert expired_at_send(gate) == ()


def test_the_runner_reads_only_with_its_own_credentials(runner: Runner) -> None:
    runner.produce()

    planned = [("GET", path) for path, _ in runner_reads(RUNNER, REPO)]
    assert runner.side.requests == [("POST", MINT), *planned]
    assert runner.side.mints == [{"permissions": REPORT_SCOPE}]  # no repository list, no widening


def test_a_caller_chooses_no_endpoint_installation_principal_or_verdict() -> None:
    parameters = list(inspect.signature(produce_report).parameters)

    assert parameters == ["attempt_id", "transaction_id", "credentials"]


def test_the_report_expires_on_the_engine_clock_before_the_send(
    runner: Runner, tmp_path: Path
) -> None:
    offer = runner.offer(runner.produce())
    gate = recheck_before_send(before(tmp_path / "w", offer, claim()))
    assert gate.refused == ()

    assert gate.valid_until is not None
    runner.world.clock.now = gate.valid_until + timedelta(microseconds=1)

    assert expired_at_send(gate)[0] == EXPIRED


# --- replay and challenge -------------------------------------------------------------------------


def test_a_report_for_one_attempt_never_authorizes_another(runner: Runner) -> None:
    offer = runner.offer(runner.produce(attempt=ATTEMPT))

    check = repository_settings(offer, claim(OTHER_ATTEMPT))

    assert check.status == "unavailable"
    assert has(check.reasons, "does not answer this attempt's challenge"), check.reasons


def test_a_report_replayed_into_another_attempts_pre_mutation_recheck_refuses(
    runner: Runner, tmp_path: Path
) -> None:
    offer = runner.offer(runner.produce(attempt=ATTEMPT))

    gate = recheck_before_send(before(tmp_path / "w", offer, claim(OTHER_ATTEMPT)))

    assert gate.refused[0] == "pre_mutation_recheck_refused"
    assert has(gate.refused, "challenge")


@pytest.mark.parametrize("attempt", ["", "A" * 64, "0" * 63, "../" + "0" * 61])
def test_an_attempt_id_that_is_not_a_digest_is_refused(runner: Runner, attempt: str) -> None:
    refused(lambda: runner.produce(attempt=attempt), "runner_report_attempt_invalid")
    assert runner.side.requests == []


# --- installation, permissions and scope ----------------------------------------------------------


def test_another_installation_on_the_repository_is_refused(runner: Runner) -> None:
    runner.side.github.installation["id"] = RUNNER.installation_id + 1

    refused(runner.produce, "runner_report_refused: fail")


def test_widened_installation_permissions_are_refused(runner: Runner) -> None:
    runner.side.github.installation["permissions"] |= {"administration": "write"}

    refused(runner.produce, "installation_permissions")


def test_another_repository_in_the_installation_is_refused(runner: Runner) -> None:
    runner.side.github.repositories.append({"id": 9, "full_name": "someone/else"})

    refused(runner.produce, "repositories")


def test_a_token_wider_than_the_report_scope_is_refused(runner: Runner) -> None:
    runner.side.github.grant["permissions"] = {"contents": "write", "metadata": "read"}

    refused(runner.produce, "runner_report_unread")


def test_a_suspended_installation_is_refused(runner: Runner) -> None:
    runner.side.github.installation["suspended_at"] = "2026-11-29T11:00:00Z"

    refused(runner.produce, "installation_suspended_at")


def test_another_apps_key_is_refused_by_github(runner: Runner, tmp_path: Path, pki: Pki) -> None:
    foreign = AppKey(pki.app_key_file, None)  # the engine reader's App key, not the runner's

    refused(lambda: runner.produce(key=foreign), "runner_report_unread")


def test_a_missing_runner_app_key_is_refused(runner: Runner) -> None:
    keys = runner.world.rig.runner_keys

    def absent() -> None:
        empty = github_runner_report.RunnerCredentials(
            b"", credentials(runner.key, keys["runner"]).signer
        )
        produce_report(ATTEMPT, TRANSACTION, empty)

    refused(absent, "runner_report_credentials")
    assert runner.side.requests == []


# --- the signing key ------------------------------------------------------------------------------


def test_a_rotated_runner_key_bound_to_the_same_app_still_yields_an_accepted_report(
    runner: Runner,
) -> None:
    """Rotation is a second trust-root entry, ``runner-app-<id>.<label>``; nothing else changes."""
    signed = runner.produce(signing="rotated")

    assert repository_settings(runner.offer(signed), claim()).status == "passed"


@pytest.mark.parametrize(
    ("signing", "why"),
    [
        ("foreign", "not bound to the runner App"),
        ("unbound", "not bound to the runner App"),
        ("observer", "signature"),
    ],
)
def test_a_key_not_bound_to_the_runner_app_never_yields_a_report(
    runner: Runner, signing: str, why: str
) -> None:
    keys = runner.world.rig.runner_keys | {"observer": runner.world.rig.observer}
    runner.world.rig.runner_keys.update(keys)

    refused(lambda: runner.produce(signing=signing), why)


def test_a_revoked_runner_key_never_yields_a_report(
    tmp_path: Path, pki: Pki, runner_key: AppKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    revoked = build(tmp_path, pki, runner_key, monkeypatch, revoked=("runner",))
    try:
        refused(revoked.produce, "signature")
    finally:
        for server in revoked.world.servers:
            server.close()


def test_a_report_tampered_after_signing_is_refused_by_the_engine(runner: Runner) -> None:
    signed = runner.produce()
    tampered = SignedRunnerReport(
        signed.data.replace(b'"metadata": "read"', b'"metadata": "write"', 1), signed.signature
    )

    assert tampered.data != signed.data
    check = repository_settings(runner.offer(tampered), claim())

    assert check.status == "unavailable"
    assert has(check.reasons, "runner_identity"), check.reasons


def test_a_signature_from_another_report_is_refused_by_the_engine(runner: Runner) -> None:
    first, second = runner.produce(), runner.produce(attempt=OTHER_ATTEMPT)

    check = repository_settings(
        runner.offer(SignedRunnerReport(first.data, second.signature)), claim()
    )

    assert check.status == "unavailable"
    assert has(check.reasons, "signature"), check.reasons


# --- GitHub's answers -----------------------------------------------------------------------------


def test_a_missing_page_of_installation_repositories_is_refused(runner: Runner) -> None:
    runner.world.api.next_page.add(installation_repositories_path())

    refused(runner.produce, "a next page exists")


def test_a_stale_github_response_is_refused(runner: Runner) -> None:
    runner.world.api.date_shift = timedelta(minutes=5)

    refused(runner.produce, "not now")


def test_a_github_error_is_refused(runner: Runner) -> None:
    runner.side.github.overrides[app_path()] = (500, {"message": "Server Error"})

    refused(runner.produce, "could not read")


def test_a_malformed_github_answer_is_refused(runner: Runner) -> None:
    runner.side.github.overrides[app_path()] = (200, ["not", "an", "object"])

    refused(runner.produce, "could not read")


def test_an_unreachable_github_is_refused(runner: Runner) -> None:
    for server in runner.world.servers:
        server.close()

    refused(runner.produce, "runner_report_unread")


def test_a_report_gone_stale_before_authorization_is_refused(runner: Runner) -> None:
    signed = runner.produce()
    runner.world.clock.now += WINDOW + timedelta(seconds=1)

    check = repository_settings(runner.offer(signed), claim())

    assert check.status != "passed"
    assert has(check.reasons, "runner_identity: the runner report is not fresh"), check.reasons


# --- configuration between the checks -------------------------------------------------------------


def test_protection_changed_between_authorization_and_send_refuses(
    runner: Runner, tmp_path: Path
) -> None:
    offer = runner.offer(runner.produce())
    assert repository_settings(offer, claim()).status == "passed"
    tag = ruleset(runner.world.api.config, TAGS)
    tag["rules"] = [r for r in tag["rules"] if r["type"] != "deletion"]
    tag["updated_at"] = "2026-11-29T12:00:10.000+00:00"

    gate = recheck_before_send(before(tmp_path / "w", offer, claim()))

    assert gate.refused[0] == "pre_mutation_recheck_refused"
    assert has(gate.refused, "send_recheck"), gate.refused


def test_the_approval_withdrawn_between_checks_refuses(runner: Runner, tmp_path: Path) -> None:
    offer = runner.offer(runner.produce())
    assert repository_settings(offer, claim()).status == "passed"
    runner.world.monkeypatch.setattr(github_runner_identity, "ENGINE_RUNNER_APPROVAL_SHA256", None)

    gate = recheck_before_send(before(tmp_path / "w", offer, claim()))

    assert gate.refused[0] == "pre_mutation_recheck_refused"
    assert has(gate.refused, "runner_approval_absent"), gate.refused


# --- fail closed without owner provisioning -------------------------------------------------------


def test_without_an_owner_approval_no_report_is_produced(runner: Runner) -> None:
    runner.world.monkeypatch.setattr(github_runner_identity, "ENGINE_RUNNER_APPROVAL_SHA256", None)

    refused(runner.produce, "runner_approval_absent")
    assert runner.side.requests == []


def test_without_the_engine_pinned_trust_root_no_report_is_produced(runner: Runner) -> None:
    runner.world.monkeypatch.setattr(policy_trust, "ENGINE_TRUST_ROOT_SHA256", "0" * 64)

    refused(runner.produce, "trust root")
    assert runner.side.requests == []


def test_the_shipped_engine_produces_no_report(
    runner_key: AppKey, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No approval, no pins: refused before any read, whatever key the runner holds."""
    monkeypatch.setattr(github_transport, "_ADDRESS", ("127.0.0.1", 9))  # nothing listens
    rig = make_observer(tmp_path / "observer")

    refused(
        lambda: produce_report(
            ATTEMPT, TRANSACTION, credentials(runner_key, rig.runner_keys["runner"])
        ),
        "runner_approval_absent",
    )


# --- path B ---------------------------------------------------------------------------------------


def test_path_b_stays_blocked_with_a_genuine_runner_report(runner: Runner, tmp_path: Path) -> None:
    offer = runner.offer(runner.produce())
    path_b = claim(path="B", app=None)

    authorization = repository_settings(offer, path_b)
    gate = recheck_before_send(before(tmp_path / "w", offer, path_b))

    assert authorization.status != "passed"
    assert gate.refused[0] == "pre_mutation_recheck_refused"


# --- the runner's key is its own -----------------------------------------------------------------


@pytest.mark.parametrize("also", [PUBLICATION_NAMESPACE, RELEASE_NAMESPACE])
def test_a_runner_key_that_is_also_a_bot_key_is_never_runner_evidence(
    tmp_path: Path, also: str
) -> None:
    """``runner-app-<id>`` holds the runner-identity namespace and nothing else.

    A trust-root entry may list several bot namespaces under one key (one
    role, ``bot_execution``). A runner-identity key that also signs releases
    or publications would make the runner and the bot one identity; its
    report is refused, however genuine.
    """
    key = new_key(tmp_path / "keys", "shared")
    line = signer_line(f"runner-app-{RUNNER.app_id}", key, f"{RUNNER_IDENTITY_NAMESPACE},{also}")
    root = trust_root(tmp_path / "root", [line])
    found = report_of(nonce=runner_challenge(ATTEMPT, TRANSACTION))
    signed = signed_report(key, found)
    read = RunnerRead(signed, approval(), challenge=runner_challenge(ATTEMPT, TRANSACTION))

    judged = approved_report(root, read, found.ended_at + timedelta(seconds=1))

    assert judged.status == "unknown"
    assert any("holds other namespaces" in r for r in judged.reasons), judged.reasons
