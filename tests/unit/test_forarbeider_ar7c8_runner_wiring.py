"""AR7c-8: ``execute`` makes the runner's report for the attempt it runs (#1071, #738).

Before AR7c-8, nothing on the publication path called AR7c-7's producer. An
attempt's ``ProtectionOffer`` held only what its caller put there, so an
honest path-A runner could not answer the engine's challenge, and
``ar7_repository_settings`` could not pass.

These tests run the whole path offline, through :func:`execute` with the
runner's credentials in its ``Simulation``:

    attempt (execute's own _step) -> produce_report -> ProtectionOffer
    -> authorize (ar7_repository_settings) -> AR7c-6 recheck and freshness
    -> the simulated A6 post

The engine reads the AR7c-3 fixture GitHub over TLS, and the runner App reads
the same fixture with its own JWT and token. Execution rig and AR7 world
share one engine build (``forarbeider_runner_wiring_support``). Keys are
throwaway and the pins are set by ``monkeypatch`` in this test only: nothing
here reaches ``api.github.com`` or establishes production trust. ``judged``
is wrapped only to observe what the engine judged, or to change GitHub or the
offer at a named checkpoint; the engine's judgement itself is never replaced,
and no test asks for the ``pre_mutation_recheck_passes`` double.
"""

import copy
from collections.abc import Callable, Iterator
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import (
    github_runner_identity,
    policy_trust,
    publication_attempts,
    publication_path_a,
    publication_repository_settings,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_runner_identity import SignedRunnerReport, runner_challenge
from lovspor.forarbeider.github_runner_identity_models import (
    RunnerIdentityReport,
    installation_repositories_path,
)
from lovspor.forarbeider.github_runner_report import load_runner_credentials, produce_report
from lovspor.forarbeider.publication_execute import (
    Production,
    attempt_id_of,
    execute,
    next_attempt_id,
)
from lovspor.forarbeider.version_models import canonical_text
from tests.unit.forarbeider_authorization_support import new_key, signer_line
from tests.unit.forarbeider_execution_support import KeySigner
from tests.unit.forarbeider_github_api_fixture import Pki, make_pki
from tests.unit.forarbeider_github_protection_support import TAGS, ruleset
from tests.unit.forarbeider_github_runner_support import RUNNER, approval
from tests.unit.forarbeider_runner_report_support import AppKey, make_app_key
from tests.unit.forarbeider_runner_wiring_support import Stage, make_stage

AUTHORIZATION, RECHECK = 1, 2


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> Pki:
    return make_pki(tmp_path_factory.mktemp("pki"))


@pytest.fixture(scope="module")
def runner_key(tmp_path_factory: pytest.TempPathFactory) -> AppKey:
    return make_app_key(tmp_path_factory.mktemp("runner-app"), "runner-app")


@pytest.fixture
def stage(
    tmp_path: Path, pki: Pki, runner_key: AppKey, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Stage]:
    built = make_stage(tmp_path, pki, runner_key, monkeypatch)
    yield built
    built.close()


@pytest.fixture
def stage_b(
    tmp_path: Path, pki: Pki, runner_key: AppKey, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Stage]:
    built = make_stage(tmp_path, pki, runner_key, monkeypatch, path="B")
    yield built
    built.close()


class Checkpoints:
    """The engine's judgement at authorization (1) and AR7c-6's recheck (2), observed.

    ``at`` runs before the engine's own judgement at one checkpoint and may
    change GitHub or return another offer or claim; the judgement is real.
    """

    def __init__(self, patch: pytest.MonkeyPatch) -> None:
        self.judged: list[tuple[str, RunnerIdentityReport | None]] = []
        self.hooks: dict[int, Callable[[Any, Any], tuple[Any, Any]]] = {}
        real = publication_repository_settings.judged

        def spy(offer: Any, claim: Any) -> Any:
            hook = self.hooks.get(len(self.judged) + 1)
            if hook is not None:
                offer, claim = hook(offer, claim)
            report = offer.runner_report if offer is not None else None
            parsed = None
            if report is not None and report.data != b"{}":
                parsed = RunnerIdentityReport.model_validate_json(report.data)
            self.judged.append((claim.attempt_id, parsed))
            return real(offer, claim)

        patch.setattr(publication_repository_settings, "judged", spy)

    def at(self, checkpoint: int, hook: Callable[[Any, Any], tuple[Any, Any]]) -> None:
        self.hooks[checkpoint] = hook


@pytest.fixture
def checkpoints(monkeypatch: pytest.MonkeyPatch) -> Checkpoints:
    return Checkpoints(monkeypatch)


def records(stage: Stage) -> list[Any]:
    return publication_attempts.records(stage.rig.workspace, stage.rig.transaction.transaction_id)


def states(stage: Stage) -> list[str]:
    return [r.state for r in records(stage)]


def mints(stage: Stage) -> int:
    return len([r for r in stage.side.requests if r[0] == "POST"])


def refused_before_authorization(stage: Stage, text: str, **changes: Any) -> None:
    """Raised before authorization: no attempt record, no post."""
    with pytest.raises(ForarbeiderRefusedError) as caught:
        stage.execute(**changes)
    assert text in caught.value.detail, caught.value.detail
    assert states(stage) == []
    assert stage.github.calls == []


def refused_at_recheck(stage: Stage, first: str, text: str = "") -> None:
    outcome = stage.execute()
    assert outcome.status == "refused", outcome
    assert stage.github.calls == []
    assert states(stage) == ["prepared_to_send", "refused"]
    reasons = records(stage)[-1].reasons
    assert reasons[0] == first, reasons
    assert any(text in r for r in reasons), reasons
    assert not publication_attempts.latched(stage.rig.workspace)


def drop_tag_deletion(stage: Stage) -> Callable[[Any, Any], tuple[Any, Any]]:
    def change(offer: Any, claim: Any) -> tuple[Any, Any]:
        tag = ruleset(stage.world.api.config, TAGS)
        tag["rules"] = [r for r in tag["rules"] if r["type"] != "deletion"]
        tag["updated_at"] = "2026-11-29T12:00:10.000+00:00"
        return offer, claim

    return change


# --- the positive path A -------------------------------------------------------------------------


def test_execute_produces_the_report_for_its_own_attempt_and_publishes(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    request = stage.request()
    attempt = next_attempt_id(request)

    outcome = execute(request, stage.environment())

    assert outcome.status == "published", outcome
    assert len(stage.github.calls) == 1
    assert states(stage) == ["prepared_to_send", "published"]
    assert outcome.evidence is not None
    check = next(c for c in outcome.evidence.checks if c.name == "ar7_repository_settings")
    assert check.status == "passed", check.reasons
    assert [a for a, _ in checkpoints.judged] == [attempt, attempt]
    first, second = (report for _, report in checkpoints.judged)
    assert first is not None and first == second  # one report, judged at both checkpoints
    assert first.nonce == runner_challenge(attempt, stage.rig.transaction.transaction_id)
    assert first.runner == RUNNER


def test_the_attempt_is_executes_own_and_the_runner_reads_once(stage: Stage) -> None:
    request = stage.request()
    tid = stage.rig.transaction.transaction_id
    sequence, _ = publication_attempts.head(stage.rig.workspace, tid)

    outcome = execute(request, stage.environment())

    assert outcome.attempt is not None
    assert outcome.attempt.attempt_id == attempt_id_of(tid, sequence)  # derived, not chosen
    assert mints(stage) == 1


def test_a_report_the_caller_offered_is_replaced_by_the_runners_own(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    outcome = execute(stage.request(offered=SignedRunnerReport(b"{}", b"")), stage.environment())

    assert outcome.status == "published"
    assert [report is not None for _, report in checkpoints.judged] == [True, True]


# --- a report the caller supplies never stands in for the producer -------------------------------


def genuine_for_next_attempt(stage: Stage, request: Any) -> SignedRunnerReport:
    """An authentic report, signed by the runner's own key, answering this exact attempt."""
    tid = stage.rig.transaction.transaction_id
    return produce_report(next_attempt_id(request), tid, stage.credentials())


def test_a_genuine_caller_report_without_runner_credentials_never_sends(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    """``execute`` without the runner's credentials makes no report, so none is judged.

    The caller's report is authentic and answers this attempt's challenge, and
    the engine would accept it. It is still not the execution path's own, so
    it is discarded: the observer's evidence and anchor stay, the recheck
    refuses, and nothing is posted.
    """
    request = stage.request()
    supplied = genuine_for_next_attempt(stage, request)
    reads = len(stage.side.requests)
    offer = request.inputs.protection._replace(runner_report=supplied)
    held = request._replace(inputs=request.inputs._replace(protection=offer))

    outcome = execute(held, stage.environment(runner=None))

    assert outcome.status == "refused", outcome
    assert stage.github.calls == []
    assert states(stage) == ["prepared_to_send", "refused"]
    assert records(stage)[-1].reasons[0] == "pre_mutation_recheck_refused"
    assert [report for _, report in checkpoints.judged] == [None, None]
    assert len(stage.side.requests) == reads  # execute read nothing as the runner
    assert not publication_attempts.latched(stage.rig.workspace)


def test_a_genuine_caller_report_with_runner_credentials_is_replaced(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    request = stage.request()
    supplied = genuine_for_next_attempt(stage, request)
    offer = request.inputs.protection._replace(runner_report=supplied)
    held = request._replace(inputs=request.inputs._replace(protection=offer))
    stage.world.clock.now += timedelta(seconds=1)  # the producer's own report reads later

    outcome = execute(held, stage.environment())

    assert outcome.status == "published", outcome
    assert len(stage.github.calls) == 1
    caller = RunnerIdentityReport.model_validate_json(supplied.data)
    judged = [report for _, report in checkpoints.judged]
    assert judged[0] is not None and judged[0] == judged[1]
    assert judged[0] != caller  # the producer's own report, not the caller's
    assert judged[0].nonce == caller.nonce  # the same attempt, the same challenge
    assert mints(stage) == 2  # one for the caller's report, one by execute


def test_without_an_offer_execute_invents_no_evidence(stage: Stage) -> None:
    request = stage.request()
    bare = request._replace(inputs=request.inputs._replace(protection=None))

    outcome = execute(bare, stage.environment())

    assert outcome.status == "refused", outcome
    assert stage.github.calls == []
    assert stage.side.requests == []
    reasons = records(stage)[-1].reasons
    assert reasons[0] == "pre_mutation_recheck_refused"
    assert any("repository_settings_unverified_ar7_pending" in r for r in reasons), reasons


# --- refused at the recheck, then a new attempt -------------------------------------------------


def test_after_a_refused_recheck_the_next_attempt_gets_its_own_report(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    held = copy.deepcopy(ruleset(stage.world.api.config, TAGS))
    checkpoints.at(RECHECK, drop_tag_deletion(stage))

    def restore(offer: Any, claim: Any) -> tuple[Any, Any]:
        ruleset(stage.world.api.config, TAGS).update(copy.deepcopy(held))
        return offer, claim

    checkpoints.at(RECHECK + 1, restore)
    first = stage.execute()
    second = stage.execute()

    assert (first.status, second.status) == ("refused", "published"), records(stage)[-1]
    assert states(stage) == ["prepared_to_send", "refused", "prepared_to_send", "published"]
    assert len(stage.github.calls) == 1
    assert first.attempt is not None and second.attempt is not None
    assert first.attempt.attempt_id != second.attempt.attempt_id
    nonces = [r.nonce for _, r in checkpoints.judged if r is not None]
    assert len(set(nonces)) == 2  # a new challenge, a new report
    assert mints(stage) == 2
    assert not publication_attempts.latched(stage.rig.workspace)


# --- refused before authorization: nothing recorded, nothing sent ---------------------------------


def test_an_absent_runner_app_key_is_refused(stage: Stage, tmp_path: Path) -> None:
    signer = KeySigner("runner", stage.world.rig.runner_keys["runner"])

    with pytest.raises(ForarbeiderRefusedError) as caught:
        load_runner_credentials(str(tmp_path / "absent.pem"), signer)

    assert "runner_report_credentials" in caught.value.detail


def test_a_runner_key_others_can_read_is_refused(stage: Stage, tmp_path: Path) -> None:
    loose = tmp_path / "loose.pem"
    loose.write_bytes(stage.key.file.read_bytes())
    loose.chmod(0o644)
    signer = KeySigner("runner", stage.world.rig.runner_keys["runner"])

    with pytest.raises(ForarbeiderRefusedError) as caught:
        load_runner_credentials(str(loose), signer)

    assert "not a private regular file" in caught.value.detail


def test_another_apps_key_is_refused_before_authorization(stage: Stage, pki: Pki) -> None:
    foreign = stage.credentials(key=AppKey(pki.app_key_file, None))

    refused_before_authorization(stage, "runner_report_unread", runner=foreign)


@pytest.mark.parametrize("signing", ["foreign", "unbound"])
def test_a_signing_key_not_bound_to_the_runner_is_refused_before_authorization(
    stage: Stage, signing: str
) -> None:
    credentials = stage.credentials(signing=signing)

    refused_before_authorization(stage, "not bound to the runner App", runner=credentials)


def test_a_revoked_signing_key_is_refused_before_authorization(
    tmp_path: Path, pki: Pki, runner_key: AppKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = make_stage(tmp_path, pki, runner_key, monkeypatch, revoke=("runner",))
    try:
        refused_before_authorization(built, "signer_key_revoked")
    finally:
        built.close()


def test_a_signing_key_shared_with_the_bot_is_refused_before_authorization(
    tmp_path: Path, pki: Pki, runner_key: AppKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = new_key(tmp_path / "shared-key", "shared")
    both = f"{policy_trust.RUNNER_IDENTITY_NAMESPACE},{policy_trust.PUBLICATION_NAMESPACE}"

    def line(_: Any) -> list[str]:
        return [signer_line(f"runner-app-{RUNNER.app_id}.shared", shared, both)]

    built = make_stage(tmp_path, pki, runner_key, monkeypatch, extra=line)
    built.world.rig.runner_keys["shared"] = shared
    try:
        credentials = built.credentials(signing="shared")
        refused_before_authorization(built, "holds other namespaces", runner=credentials)
    finally:
        built.close()


def test_without_an_owner_approval_nothing_is_read_or_recorded(stage: Stage) -> None:
    stage.patch.setattr(github_runner_identity, "ENGINE_RUNNER_APPROVAL_SHA256", None)

    refused_before_authorization(stage, "runner_approval_absent")
    assert stage.side.requests == []


def test_an_expired_owner_approval_is_refused_before_authorization(stage: Stage) -> None:
    now = stage.world.clock.now
    lapsed = approval(approved_at=now - timedelta(days=31), valid_until=now - timedelta(days=1))
    data = canonical_text(lapsed).encode()
    (stage.world.rig.tmp / "root" / github_runner_identity.APPROVAL_FILE).write_bytes(data)
    digest = sha256(data).hexdigest()
    stage.patch.setattr(github_runner_identity, "ENGINE_RUNNER_APPROVAL_SHA256", digest)

    refused_before_authorization(stage, "the owner approval is not current")


def test_without_the_engine_pinned_trust_root_execute_refuses(stage: Stage) -> None:
    request = stage.request()  # the observer's evidence is anchored while the root is pinned
    stage.patch.setattr(policy_trust, "ENGINE_TRUST_ROOT_SHA256", "0" * 64)

    with pytest.raises(ForarbeiderRefusedError) as caught:
        execute(request, stage.environment())

    assert "trust root not engine-pinned" in caught.value.detail, caught.value.detail
    assert states(stage) == []
    assert stage.github.calls == []
    assert stage.side.requests == []


def test_a_github_page_the_runner_could_not_read_refuses_before_authorization(
    stage: Stage,
) -> None:
    stage.world.api.next_page.add(installation_repositories_path())

    refused_before_authorization(stage, "a next page exists")


def test_a_suspended_installation_refuses_before_authorization(stage: Stage) -> None:
    stage.side.github.installation["suspended_at"] = "2026-11-29T11:00:00Z"

    refused_before_authorization(stage, "installation_suspended_at")


# --- after prepared_to_send, before A6 -----------------------------------------------------------


def test_a_report_altered_after_authorization_is_refused_at_the_recheck(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    def alter(offer: Any, claim: Any) -> tuple[Any, Any]:
        report = offer.runner_report
        data = report.data.replace(b'"metadata": "read"', b'"metadata": "write"', 1)
        assert data != report.data
        return offer._replace(runner_report=report._replace(data=data)), claim

    checkpoints.at(RECHECK, alter)

    refused_at_recheck(stage, "pre_mutation_recheck_refused", "runner_identity")


def test_a_challenge_for_another_attempt_is_refused_at_the_recheck(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    checkpoints.at(RECHECK, lambda offer, claim: (offer, claim._replace(attempt_id="f" * 64)))

    refused_at_recheck(stage, "pre_mutation_recheck_refused", "challenge")


def test_protection_changed_after_authorization_refuses_without_a_post(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    checkpoints.at(RECHECK, drop_tag_deletion(stage))

    refused_at_recheck(stage, "pre_mutation_recheck_refused", "send_recheck")


def test_github_unavailable_at_the_recheck_refuses_without_a_post(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    def outage(offer: Any, claim: Any) -> tuple[Any, Any]:
        stage.close()
        return offer, claim

    checkpoints.at(RECHECK, outage)

    refused_at_recheck(stage, "pre_mutation_recheck_refused")


def test_the_report_expiring_before_a6_refuses_without_a_post(stage: Stage) -> None:
    real = publication_path_a.payload_of

    def slow(*args: Any, **kwargs: Any) -> Any:
        stage.world.clock.now += timedelta(seconds=121)
        return real(*args, **kwargs)

    stage.patch.setattr(publication_path_a, "payload_of", slow)

    refused_at_recheck(stage, "pre_mutation_recheck_expired", "valid_until")


# --- after an ambiguous A6 -----------------------------------------------------------------------


def test_an_ambiguous_post_stays_outcome_unknown_and_nothing_retries(stage: Stage) -> None:
    stage.github.fault = "lost"  # GitHub applied the commit; the answer never arrived

    first = stage.execute()
    second = stage.execute()

    assert first.status == "outcome_unknown"
    assert second.status == "recovery_required"
    assert states(stage) == ["prepared_to_send", "outcome_unknown"]
    assert publication_attempts.latched(stage.rig.workspace)
    assert len(stage.github.calls) == 1  # sent once, never again
    assert mints(stage) == 1  # no report, and no read, for a blind retry


# --- path B, production, and no runner -----------------------------------------------------------


def test_path_b_stays_blocked_with_runner_credentials(stage_b: Stage) -> None:
    outcome = stage_b.execute()

    assert outcome.status in {"refused", "denied"}, outcome
    assert stage_b.pushes == []
    assert stage_b.side.requests == []  # path B has no runner App: nothing is read or signed


def test_production_never_produces_a_report(stage: Stage) -> None:
    outcome = execute(stage.request(), Production())

    assert outcome.status == "denied"
    assert stage.side.requests == []
    assert stage.github.calls == []
    assert outcome.evidence is not None
    assert outcome.evidence.mode == "production"


def test_without_runner_credentials_no_report_exists_and_nothing_is_sent(stage: Stage) -> None:
    outcome = stage.execute(runner=None)

    assert outcome.status == "refused", outcome
    assert stage.github.calls == []
    assert stage.side.requests == []
    assert records(stage)[-1].reasons[0] == "pre_mutation_recheck_refused"
