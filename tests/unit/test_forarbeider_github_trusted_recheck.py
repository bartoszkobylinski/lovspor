"""AR7c-3: the send recheck is read by the engine itself, never supplied by a caller (#1046).

Everything below is real except GitHub:

- owner, observer and witness signatures are ``ssh-keygen`` signatures;
- the observer's anchor is a witness log on a bare Git authority;
- the engine transport speaks TLS, with hostname verification, to a local
  fixture that holds a certificate for ``api.github.com`` from a test
  authority, verifies the reader App's RS256 JWT and issues tokens.

The fixture (``forarbeider_github_api_fixture``) stands in for GitHub. These
tests prove the engine's protocol and boundary, not GitHub's authentication.
"""

import inspect
import multiprocessing
import pickle
from collections.abc import Iterator
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import (
    github_reader_config,
    github_recheck,
    github_runner_identity,
    github_transport,
    policy_trust,
    witness_log_registry,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_observation import Judging, SignedEvidence, verify_signed
from lovspor.forarbeider.github_observation_models import (
    SIGNED_BEYOND,
    ProtectionEvidence,
    SignedProtectionVerdict,
)
from lovspor.forarbeider.github_reader_config import ReaderConfig
from lovspor.forarbeider.github_recheck import recheck, require_rechecked
from lovspor.forarbeider.github_runner_identity import SignedRunnerReport
from lovspor.forarbeider.version_models import canonical_text
from tests.unit.forarbeider_execution_support import KeySigner
from tests.unit.forarbeider_github_api_fixture import (
    RECHECK_READER,
    Api,
    Clock,
    Pki,
    Server,
    make_pki,
)
from tests.unit.forarbeider_github_observation_support import (
    OBSERVER,
    ObserverRig,
    make_observer,
    observation_expectation,
    publish_once,
)
from tests.unit.forarbeider_github_protection_support import (
    OBSERVED,
    REPO,
    REPO_ID,
    TAGS,
    WRITERS,
    keys_path,
    read_only,
    repo_path,
    ruleset,
    rulesets_path,
    safe_config,
)
from tests.unit.forarbeider_github_runner_support import approval, report_of, signed_report
from tests.unit.forarbeider_log_selection_support import install


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> Pki:
    return make_pki(tmp_path_factory.mktemp("pki"))


class World:
    """One engine, wired as a reviewed build would be, against one fixture GitHub."""

    def __init__(self, rig: ObserverRig, pki: Pki, monkeypatch: pytest.MonkeyPatch) -> None:
        self.rig, self.pki, self.monkeypatch = rig, pki, monkeypatch
        self.clock = Clock()
        self.api = Api(pki, self.clock)
        self.config = ReaderConfig(
            reader=RECHECK_READER,
            private_key_file=str(pki.app_key_file),
            expectation=observation_expectation(),
        )
        self.servers: list[Server] = []
        self.wire(self.config)
        self.serve("github")

    def wire(self, config: ReaderConfig, pin: bool = True) -> None:
        data = canonical_text(config).encode()
        (self.rig.tmp / "root" / github_reader_config.CONFIG_FILE).write_bytes(data)
        patch = self.monkeypatch.setattr
        patch(witness_log_registry, "_DIRECTORY", self.rig.build.directory)
        patch(witness_log_registry, "ENGINE_LOG_REGISTRY_SHA256", self.rig.build.registry_sha256)
        patch(policy_trust, "ENGINE_TRUST_ROOT_SHA256", self.rig.build.trust_root_sha256)
        patch(github_reader_config, "_DIRECTORY", self.rig.tmp / "root")
        digest = sha256(data).hexdigest() if pin else "0" * 64
        patch(github_reader_config, "ENGINE_READER_CONFIG_SHA256", digest)
        patch(github_transport, "_CA_FILE", str(self.pki.ca_file))
        patch(github_recheck, "_CLOCK", self.clock)
        approved = canonical_text(approval()).encode()
        (self.rig.tmp / "root" / github_runner_identity.APPROVAL_FILE).write_bytes(approved)
        patch(github_runner_identity, "_DIRECTORY", self.rig.tmp / "root")
        patch(github_runner_identity, "ENGINE_RUNNER_APPROVAL_SHA256", sha256(approved).hexdigest())

    def serve(self, cert: str) -> None:
        server = Server(self.api, self.config.send_expectation, cert)
        self.servers.append(server)
        self.monkeypatch.setattr(github_transport, "_ADDRESS", server.address)

    def runner_report(self) -> SignedRunnerReport:
        """The runner's signed report of itself, read just now."""
        report = report_of(end=self.clock.now)
        return signed_report(self.rig.runner_keys["runner"], report)

    def recheck(self, signed: SignedEvidence) -> SignedProtectionVerdict:
        return recheck(signed, self.rig.at(self.clock.now), self.runner_report())


@pytest.fixture
def world(tmp_path: Path, pki: Pki, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    built = World(make_observer(tmp_path), pki, monkeypatch)
    yield built
    for server in built.servers:
        server.close()


def send_of(verdict: SignedProtectionVerdict) -> tuple[str, tuple[str, ...]]:
    found = next(r for r in verdict.requirements if r.name == "send_recheck")
    return found.status, found.reasons


def refused_with(verdict: SignedProtectionVerdict, text: str) -> None:
    status, reasons = send_of(verdict)
    assert verdict.status != "verified"
    assert status in {"unknown", "fail"}
    assert any(text in reason for reason in reasons), reasons


# --- the substitution, closed --------------------------------------------------------------------


def test_an_unchanged_configuration_read_by_the_engine_verifies(world: World) -> None:
    evidence, signed = publish_once(world.rig)

    verdict = world.recheck(signed)

    assert verdict.status == "verified", [r for r in verdict.requirements if r.status != "pass"]
    assert send_of(verdict) == ("pass", ())
    assert ("POST", f"/app/installations/{RECHECK_READER.installation_id}/access_tokens") in (
        world.api.requests
    )
    gate = require_rechecked(signed, world.rig.at(world.clock.now), world.runner_report())
    assert gate.sequence == evidence.sequence


def test_a_concealed_ruleset_change_is_seen_by_the_engine_read(world: World) -> None:
    """The RED of a516a34a: GitHub changed after the capture; nobody can hand in the old view."""
    _, signed = publish_once(world.rig)
    tag = ruleset(world.api.config, TAGS)
    tag["rules"] = [r for r in tag["rules"] if r["type"] != "deletion"]
    tag["updated_at"] = "2026-11-29T12:00:10.000+00:00"

    verdict = world.recheck(signed)

    assert send_of(verdict) == ("unknown", ("rules or deploy keys changed since the capture",))
    with pytest.raises(ForarbeiderRefusedError, match="github_signed_protection_incomplete"):
        require_rechecked(signed, world.rig.at(world.clock.now))


def test_no_caller_can_supply_an_observation_clock_token_app_or_endpoint() -> None:
    # The runner's report is a signed publication input like the evidence: judged, never
    # believed. The owner's approval of the runner installation is not a parameter.
    # The challenge (AR7c-5) is the engine's own digest of the attempt it authorizes; the
    # publication path derives it, and it only narrows which report counts.
    inputs = ["signed", "anchor", "runner_report", "challenge"]
    assert list(inspect.signature(recheck).parameters) == inputs
    assert list(inspect.signature(require_rechecked).parameters) == inputs
    assert "send" not in Judging._fields
    with pytest.raises(TypeError):
        Judging(send=None)  # type: ignore[call-arg]


def test_the_evidence_alone_is_never_verified(world: World) -> None:
    evidence, signed = publish_once(world.rig)
    now = evidence.ended_at + timedelta(seconds=10)
    judging = Judging(signed, world.rig.root, observation_expectation(), world.rig.at(now), now)

    verdict = verify_signed(judging)

    assert send_of(verdict) == ("unknown", ("no send observation read by the engine's recheck",))
    assert verdict.status == "incomplete"


# --- authenticity of the transport ---------------------------------------------------------------


def test_a_certificate_for_another_host_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.serve("other-host")

    refused_with(world.recheck(signed), "SSLCertVerificationError")
    assert world.api.requests == []


def test_a_certificate_from_an_untrusted_authority_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.serve("untrusted")

    refused_with(world.recheck(signed), "SSLCertVerificationError")


def test_the_engine_without_the_test_authority_trusts_only_the_system_store(
    world: World,
) -> None:
    _, signed = publish_once(world.rig)
    world.monkeypatch.setattr(github_transport, "_CA_FILE", None)

    refused_with(world.recheck(signed), "SSLCertVerificationError")


def test_no_network_reads_nothing(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.servers[0].close()

    refused_with(world.recheck(signed), "ConnectionRefusedError")


def test_a_redirect_is_never_followed(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.api.redirect.add(rulesets_path(world.config.send_expectation))

    refused_with(world.recheck(signed), "redirected (301); never followed")
    assert ("GET", "/x") not in world.api.requests


def test_an_unread_next_page_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.api.next_page.add(keys_path(world.config.send_expectation))

    refused_with(world.recheck(signed), "a next page exists and was not read")


@pytest.mark.parametrize("shift", [timedelta(minutes=-10), timedelta(minutes=10)])
def test_a_response_not_dated_now_is_refused(world: World, shift: timedelta) -> None:
    """A replayed or cached response carries another Date than the engine's read."""
    _, signed = publish_once(world.rig)
    world.api.date_shift = shift

    refused_with(world.recheck(signed), "not now")


def test_a_response_with_two_dates_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.api.second_date = True

    refused_with(world.recheck(signed), "2 Date headers, not one")


def test_a_response_without_a_github_request_id_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.api.request_id = False

    refused_with(world.recheck(signed), "no X-GitHub-Request-Id")


def test_another_reader_app_behind_the_key_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.api.body_override["/app"] = {"id": RECHECK_READER.app_id + 1, "slug": "someone-else"}

    refused_with(world.recheck(signed), "not the configured reader")


@pytest.mark.parametrize(
    ("grant", "text"),
    [
        ({"permissions": {"administration": "write", "metadata": "read"}}, "the token grant"),
        ({"permissions": {"administration": "read", "contents": "write"}}, "the token grant"),
        ({"repository_selection": "all"}, "the token grant"),
        ({"repositories": [{"id": REPO_ID}, {"id": REPO_ID + 1}]}, "the token grant"),
    ],
)
def test_a_token_wider_than_requested_is_refused(world: World, grant: Any, text: str) -> None:
    _, signed = publish_once(world.rig)
    world.api.grant = grant

    refused_with(world.recheck(signed), text)


def test_an_app_that_changes_after_the_identity_check_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.api.app_later = OBSERVER

    status, reasons = send_of(world.recheck(signed))

    assert status == "fail"
    assert any(f"reader App {OBSERVER.app_id}" in reason for reason in reasons)


def test_the_token_is_down_scoped_below_the_installation(world: World) -> None:
    """The App is installed with more than the reader scope; the token asks for the scope only."""
    _, signed = publish_once(world.rig)

    assert world.api.installed != {"administration": "read", "metadata": "read"}
    assert world.recheck(signed).status == "verified"


def test_the_anchor_is_judged_at_the_engine_time_not_the_callers(
    tmp_path: Path, pki: Pki, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The witness key expires just after the capture; a caller's older ``at`` changes nothing."""
    window = {"witness": ("20260101000000Z", "20261129120002Z")}
    world = World(make_observer(tmp_path, windows=window), pki, monkeypatch)
    try:
        _, signed = publish_once(world.rig)
        verdict = recheck(signed, world.rig.at(OBSERVED))
    finally:
        for server in world.servers:
            server.close()

    assert send_of(verdict) == ("pass", ())
    assert next(r for r in verdict.requirements if r.name == "evidence_anchor").status != "pass"
    assert verdict.status != "verified"


def test_an_installation_github_does_not_have_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.api.installation_id = RECHECK_READER.installation_id + 1

    refused_with(world.recheck(signed), f"installation {RECHECK_READER.installation_id}: no token")


def test_another_installation_on_the_repository_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.api.body_override[f"/repos/{REPO}/installation"] = {"id": 1, "app_id": 1}

    refused_with(world.recheck(signed), f"installation on {REPO} is 1")


def test_a_key_the_app_does_not_hold_gets_no_token(world: World, tmp_path: Path) -> None:
    _, signed = publish_once(world.rig)
    other = make_pki(tmp_path / "other-pki")
    world.wire(world.config.model_copy(update={"private_key_file": str(other.app_key_file)}))

    refused_with(world.recheck(signed), "no token (401)")


def test_a_private_key_others_can_read_is_never_used(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.pki.app_key_file.chmod(0o644)
    try:
        refused_with(world.recheck(signed), "not a private regular file")
    finally:
        world.pki.app_key_file.chmod(0o600)


# --- what the read shows -------------------------------------------------------------------------


def test_another_repository_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.api.config["repo"]["id"] = REPO_ID + 1

    status, reasons = send_of(world.recheck(signed))

    assert status == "fail"
    assert any("id is" in reason for reason in reasons)


def test_a_response_altered_between_list_and_detail_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    detail = dict(ruleset(world.api.config, WRITERS)) | {"updated_at": "2026-11-29T11:59:00Z"}
    path = f"{repo_path(world.config.send_expectation)}/rulesets/{WRITERS}?includes_parents=true"
    world.api.body_override[path] = detail

    refused_with(world.recheck(signed), "the send observation is incomplete")


def test_a_new_write_deploy_key_since_the_capture_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.api.config["keys"] = [{"id": 9, "read_only": False, "title": "added"}]

    refused_with(world.recheck(signed), "rules or deploy keys changed since the capture")


def test_a_bypass_only_change_is_invisible_and_named(world: World) -> None:
    """The TOCTOU the read-only recheck cannot close: it is shown no bypass list."""
    _, signed = publish_once(world.rig)
    administered = safe_config()
    intruder = {"actor_id": 999_001, "actor_type": "Integration", "bypass_mode": "always"}
    ruleset(administered, TAGS)["bypass_actors"] = [intruder]
    world.api.config = read_only(administered)

    verdict = world.recheck(signed)

    assert verdict.status == "verified"
    assert "bypass_only_changes_are_invisible_to_the_read_only_send_recheck" in SIGNED_BEYOND
    assert "rules_changed_between_the_send_recheck_and_the_push" in verdict.beyond_github_api


def test_an_old_engine_read_does_not_stay_valid(world: World) -> None:
    _, signed = publish_once(world.rig)
    assert world.recheck(signed).status == "verified"
    world.clock.now = OBSERVED + timedelta(seconds=400)

    verdict = world.recheck(signed)

    assert verdict.status != "verified"
    assert next(r for r in verdict.requirements if r.name == "evidence_window").status == "fail"


# --- the engine's own configuration --------------------------------------------------------------


def test_the_shipped_engine_has_no_reader_and_refuses(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.monkeypatch.setattr(github_reader_config, "ENGINE_READER_CONFIG_SHA256", None)

    with pytest.raises(ForarbeiderRefusedError, match="reader_unconfigured"):
        world.recheck(signed)


def test_a_reader_configuration_the_engine_did_not_pin_is_refused(world: World) -> None:
    _, signed = publish_once(world.rig)
    world.wire(world.config, pin=False)

    with pytest.raises(ForarbeiderRefusedError, match="reader_config_not_engine_pinned"):
        world.recheck(signed)


def test_the_shipped_configuration_and_pin_are_absent() -> None:
    assert github_reader_config.ENGINE_READER_CONFIG_SHA256 is None
    assert not (policy_trust.TRUST_DIRECTORY / github_reader_config.CONFIG_FILE).exists()
    assert github_transport._ADDRESS is None
    assert github_transport._CA_FILE is None


@pytest.mark.parametrize("app", ["observer", "runner"])
def test_the_reader_is_neither_the_observer_nor_the_runner(app: str) -> None:
    expectation = observation_expectation()
    runner = expectation.protection.runner
    assert runner is not None
    reader = OBSERVER if app == "observer" else runner
    with pytest.raises(ValueError, match="never the"):
        ReaderConfig(reader=reader, private_key_file="/k.pem", expectation=expectation)


def test_the_observer_signature_and_anchor_still_decide(world: World) -> None:
    """Regression: the engine read never stands in for the evidence's own requirements."""
    _, signed = publish_once(world.rig, signer=KeySigner("other", world.rig.other))

    verdict = world.recheck(signed)

    assert send_of(verdict) == ("pass", ())
    assert verdict.status == "unsafe"
    assert recheck(signed, None).status != "verified"


# --- restart -------------------------------------------------------------------------------------


def _in_child(state: bytes) -> tuple[str, tuple[str, ...]]:
    world: dict[str, Any] = pickle.loads(state)  # noqa: S301 - the test's own bytes
    install(world["build"])
    github_reader_config._DIRECTORY = world["root"]  # type: ignore[misc]
    github_reader_config.ENGINE_READER_CONFIG_SHA256 = world["pin"]
    github_transport._ADDRESS = world["address"]
    github_transport._CA_FILE = world["ca"]
    github_recheck._CLOCK = world["clock"]
    github_runner_identity._DIRECTORY = world["root"]  # type: ignore[misc]
    github_runner_identity.ENGINE_RUNNER_APPROVAL_SHA256 = world["approval_pin"]
    signed = SignedEvidence(world["data"], world["signature"])
    verdict = recheck(signed, world["anchor"], world["runner_report"])
    return verdict.status, send_of(verdict)[1]


def test_a_fresh_interpreter_reads_again_and_refuses_a_concealed_change(world: World) -> None:
    evidence, signed = publish_once(world.rig)
    ProtectionEvidence.model_validate_json(signed.data)
    state = {
        "build": world.rig.build,
        "root": world.rig.tmp / "root",
        "pin": github_reader_config.ENGINE_READER_CONFIG_SHA256,
        "address": github_transport._ADDRESS,
        "ca": github_transport._CA_FILE,
        "clock": Clock(world.clock.now),
        "data": signed.data,
        "signature": signed.signature,
        "anchor": world.rig.at(world.clock.now),
        "approval_pin": github_runner_identity.ENGINE_RUNNER_APPROVAL_SHA256,
        "runner_report": world.runner_report(),
    }
    with multiprocessing.get_context("spawn").Pool(1) as pool:
        unchanged = pool.apply(_in_child, (pickle.dumps(state),))
        ruleset(world.api.config, TAGS)["rules"] = []
        changed = pool.apply(_in_child, (pickle.dumps(state),))

    assert unchanged == ("verified", ())
    assert changed[0] != "verified"
    assert evidence.sequence == 1
