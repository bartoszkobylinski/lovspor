"""AR7c-12: the runner's concrete runner-identity signer (#1071, #738).

AR7c-7 and AR7c-8 produce and verify the attempt-bound
:class:`~lovspor.forarbeider.github_runner_identity.SignedRunnerReport`, but
only through the abstract ``Signer``: every signature so far came from the
test-only ``KeySigner``. :func:`~lovspor.forarbeider.github_runner_signer.load_runner_signer`
is the concrete one a runner host uses: its own OpenSSH Ed25519 key file,
the armored SSHSIG the engine verifies with ``ssh-keygen -Y verify`` (byte for
byte what ``ssh-keygen -Y sign`` writes), the runner-identity namespace only.
It signs in-process from the bytes it checked: no executable, no pathname
reopened (review findings F1, F2).

The chain under test is the real one, offline:

    attempt_id + transaction_id -> produce_report -> RunnerKeySigner
    -> SignedRunnerReport -> the engine's check_signature / approved_report
    -> execute (authorization, AR7c-6 recheck, one simulated A6 post)

The GitHub side is the AR7c-3 local TLS fixture; keys are throwaway and the
pins are set by ``monkeypatch`` (``forarbeider_runner_wiring_support``). No
signature verifier or authorization verdict is replaced.
"""

import base64
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import github_runner_signer, policy_trust
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_runner_identity import (
    RunnerRead,
    SignedRunnerReport,
    approved_report,
    load_runner_approval,
    runner_challenge,
)
from lovspor.forarbeider.github_runner_report import (
    RunnerCredentials,
    load_runner_credentials,
    produce_report,
)
from lovspor.forarbeider.github_runner_signer import RunnerKeySigner, load_runner_signer
from lovspor.forarbeider.policy_trust import (
    PUBLICATION_NAMESPACE,
    RELEASE_NAMESPACE,
    RUNNER_IDENTITY_NAMESPACE,
    SignedBytes,
    check_signature,
)
from lovspor.forarbeider.publication_execute import Production, execute, next_attempt_id
from tests.unit.forarbeider_authorization_support import Key, new_key, signer_line
from tests.unit.forarbeider_execution_support import KeySigner
from tests.unit.forarbeider_github_api_fixture import Pki, make_pki
from tests.unit.forarbeider_github_runner_support import RUNNER
from tests.unit.forarbeider_runner_report_support import AppKey, make_app_key
from tests.unit.forarbeider_runner_wiring_support import Stage, make_stage
from tests.unit.test_forarbeider_ar7c8_runner_wiring import (
    RECHECK,
    Checkpoints,
    refused_at_recheck,
    refused_before_authorization,
    states,
)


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


@pytest.fixture
def checkpoints(monkeypatch: pytest.MonkeyPatch) -> Checkpoints:
    return Checkpoints(monkeypatch)


def key_of(stage: Stage, signing: str = "runner") -> Key:
    return stage.world.rig.runner_keys[signing]


def concrete(stage: Stage, signing: str = "runner") -> RunnerCredentials:
    """The runner's credentials as a runner host loads them: both from its own files."""
    signer = load_runner_signer(str(key_of(stage, signing).path))
    return load_runner_credentials(str(stage.key.file), signer)


def produced(stage: Stage, credentials: RunnerCredentials | None = None) -> tuple[Any, str]:
    request = stage.request()
    attempt = next_attempt_id(request)
    tid = stage.rig.transaction.transaction_id
    return produce_report(attempt, tid, credentials or concrete(stage)), attempt


def verdict(stage: Stage, report: SignedRunnerReport) -> policy_trust.SignatureCheck:
    signed = SignedBytes(report.data, report.signature)
    return check_signature(stage.rig.root, signed, RUNNER_IDENTITY_NAMESPACE, stage.world.clock.now)


def refusal(action: Any) -> str:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        action()
    return raised.value.detail


def private_body(key: Key) -> str:
    """A line of the private key's base64 body: it must never appear in a refusal."""
    return key.path.read_text("ascii").splitlines()[2]


# --- compatibility: the engine's own format, byte for byte ---------------------------------------


def test_the_signature_is_exactly_what_ssh_keygen_makes_for_the_engine(stage: Stage) -> None:
    payload = b'{"synthetic": "runner report"}'
    key = key_of(stage)

    found = load_runner_signer(str(key.path)).sign(payload, RUNNER_IDENTITY_NAMESPACE)

    assert found == KeySigner("runner", key).sign(payload, RUNNER_IDENTITY_NAMESPACE)
    claimed = policy_trust.envelope(found)
    assert claimed is not None and claimed.namespace == RUNNER_IDENTITY_NAMESPACE
    signed = SignedBytes(payload, found)
    check = check_signature(
        stage.rig.root, signed, RUNNER_IDENTITY_NAMESPACE, stage.world.clock.now
    )
    assert check.verified, check.reason
    assert check.entry is not None and check.entry.principal == f"runner-app-{RUNNER.app_id}"


def test_produce_report_with_the_concrete_signer_passes_the_engines_judgement(
    stage: Stage,
) -> None:
    report, attempt = produced(stage)

    assert verdict(stage, report).verified
    read = RunnerRead(
        report,
        load_runner_approval(),
        challenge=runner_challenge(attempt, stage.rig.transaction.transaction_id),
    )
    assert approved_report(stage.rig.root, read, stage.world.clock.now).status == "pass"


# --- the positive path through execute -----------------------------------------------------------


def test_execute_publishes_with_the_concrete_signer(stage: Stage, checkpoints: Checkpoints) -> None:
    request = stage.request()
    attempt = next_attempt_id(request)

    outcome = execute(request, stage.environment(runner=concrete(stage)))

    assert outcome.status == "published", outcome
    assert len(stage.github.calls) == 1
    assert states(stage) == ["prepared_to_send", "published"]
    assert outcome.evidence is not None
    check = next(c for c in outcome.evidence.checks if c.name == "ar7_repository_settings")
    assert check.status == "passed", check.reasons
    assert [a for a, _ in checkpoints.judged] == [attempt, attempt]  # authorization, recheck
    first, second = (report for _, report in checkpoints.judged)
    assert first is not None and first == second  # one report for the attempt
    assert first.nonce == runner_challenge(attempt, stage.rig.transaction.transaction_id)
    assert len([r for r in stage.side.requests if r[0] == "POST"]) == 1  # one token, one report


def test_a_second_execute_never_posts_again(stage: Stage) -> None:
    environment = stage.environment(runner=concrete(stage))
    assert execute(stage.request(), environment).status == "published"

    again = execute(stage.request(), environment)

    assert again.status != "published"
    assert len(stage.github.calls) == 1


def test_a_report_altered_after_authorization_is_refused_at_the_recheck(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    def alter(offer: Any, claim: Any) -> tuple[Any, Any]:
        report = offer.runner_report
        data = report.data.replace(b'"metadata": "read"', b'"metadata": "write"', 1)
        assert data != report.data
        return offer._replace(runner_report=report._replace(data=data)), claim

    checkpoints.at(RECHECK, alter)
    stage.patch.setattr(Stage, "credentials", lambda self, **_: concrete(self))

    refused_at_recheck(stage, "pre_mutation_recheck_refused", "runner_identity")


def test_a_challenge_for_another_attempt_is_refused_at_the_recheck(
    stage: Stage, checkpoints: Checkpoints
) -> None:
    checkpoints.at(RECHECK, lambda offer, claim: (offer, claim._replace(attempt_id="f" * 64)))
    stage.patch.setattr(Stage, "credentials", lambda self, **_: concrete(self))

    refused_at_recheck(stage, "pre_mutation_recheck_refused", "challenge")


def test_path_b_stays_blocked_with_the_concrete_signer(stage_b: Stage) -> None:
    outcome = stage_b.execute(runner=concrete(stage_b))

    assert outcome.status in {"refused", "denied"}, outcome
    assert stage_b.pushes == []
    assert stage_b.side.requests == []


def test_production_stays_denied(stage: Stage) -> None:
    concrete(stage)  # loadable, and still nothing production can use

    outcome = execute(stage.request(), Production())

    assert outcome.status == "denied"
    assert stage.side.requests == []
    assert stage.github.calls == []


# --- the engine rejects what the concrete signer cannot make right -------------------------------


@pytest.mark.parametrize("signing", ["foreign", "unbound"])
def test_a_key_not_bound_to_the_runner_app_is_refused(stage: Stage, signing: str) -> None:
    refused_before_authorization(
        stage, "not bound to the runner App", runner=concrete(stage, signing)
    )


def test_a_wrong_key_is_refused(stage: Stage, tmp_path: Path) -> None:
    stranger = new_key(tmp_path / "stranger", "stranger")
    signer = load_runner_signer(str(stranger.path))
    credentials = load_runner_credentials(str(stage.key.file), signer)

    refused_before_authorization(stage, "signer_not_in_trust_root", runner=credentials)


def test_a_revoked_key_is_refused(
    tmp_path: Path, pki: Pki, runner_key: AppKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = make_stage(tmp_path, pki, runner_key, monkeypatch, revoke=("runner",))
    try:
        refused_before_authorization(built, "signer_key_revoked", runner=concrete(built))
    finally:
        built.close()


def test_a_key_shared_with_the_publication_namespace_is_refused(
    tmp_path: Path, pki: Pki, runner_key: AppKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = new_key(tmp_path / "shared-key", "shared")
    both = f"{RUNNER_IDENTITY_NAMESPACE},{PUBLICATION_NAMESPACE}"

    def line(_: Any) -> list[str]:
        return [signer_line(f"runner-app-{RUNNER.app_id}.shared", shared, both)]

    built = make_stage(tmp_path, pki, runner_key, monkeypatch, extra=line)
    built.world.rig.runner_keys["shared"] = shared
    try:
        credentials = concrete(built, "shared")
        refused_before_authorization(built, "holds other namespaces", runner=credentials)
    finally:
        built.close()


def test_the_bot_key_signs_nothing_the_engine_takes_as_the_runners(stage: Stage) -> None:
    signer = load_runner_signer(str(stage.rig.bot.path))
    credentials = load_runner_credentials(str(stage.key.file), signer)

    refused_before_authorization(stage, "signer_role_not_permitted", runner=credentials)


def test_a_changed_payload_does_not_verify(stage: Stage) -> None:
    report, _ = produced(stage)

    changed = report._replace(data=report.data.replace(b"read", b"write", 1))

    assert verdict(stage, changed).reason == "signature_invalid"


def test_a_report_for_another_challenge_is_not_this_attempts(stage: Stage) -> None:
    report, _ = produced(stage)

    read = RunnerRead(
        report, load_runner_approval(), challenge=runner_challenge("a" * 64, "b" * 64)
    )

    assert approved_report(stage.rig.root, read, stage.world.clock.now).status != "pass"


def test_a_malformed_signature_does_not_verify(stage: Stage) -> None:
    report, _ = produced(stage)

    broken = report._replace(signature=report.signature[:-40] + b"\n")

    assert verdict(stage, broken).reason == "signature_malformed"


def test_a_signature_in_another_namespace_does_not_verify(stage: Stage) -> None:
    report, _ = produced(stage)
    other = KeySigner("runner", key_of(stage)).sign(report.data, RELEASE_NAMESPACE)

    found = verdict(stage, report._replace(signature=other))

    assert found.reason == "signature_namespace_mismatch"


# --- the signer itself: one namespace, the runner's own key file ---------------------------------


@pytest.mark.parametrize("namespace", [RELEASE_NAMESPACE, PUBLICATION_NAMESPACE, ""])
def test_the_signer_signs_in_no_other_namespace(stage: Stage, namespace: str) -> None:
    signer = load_runner_signer(str(key_of(stage).path))

    detail = refusal(lambda: signer.sign(b"payload", namespace))

    assert detail == "runner_signer: not the runner-identity namespace"


def test_the_signer_is_only_made_from_a_key_file() -> None:
    assert not hasattr(RunnerKeySigner, "from_bytes")
    with pytest.raises(TypeError):
        RunnerKeySigner()  # type: ignore[call-arg]


def test_a_missing_key_file_is_refused(tmp_path: Path) -> None:
    detail = refusal(lambda: load_runner_signer(str(tmp_path / "absent")))

    assert detail == "runner_signer: key file not readable"


def test_a_symlinked_key_file_is_refused(stage: Stage, tmp_path: Path) -> None:
    link = tmp_path / "link"
    link.symlink_to(key_of(stage).path)

    detail = refusal(lambda: load_runner_signer(str(link)))

    assert detail == "runner_signer: key file is not a private regular file"


def test_a_directory_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "folder"
    folder.mkdir(mode=0o700)

    detail = refusal(lambda: load_runner_signer(str(folder)))

    assert detail == "runner_signer: key file is not a private regular file"


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644, 0o660])
def test_a_key_file_others_can_read_is_refused(stage: Stage, tmp_path: Path, mode: int) -> None:
    key = new_key(tmp_path / "loose", "loose")
    key.path.chmod(mode)

    detail = refusal(lambda: load_runner_signer(str(key.path)))

    assert detail == "runner_signer: key file is not a private regular file"
    assert private_body(key) not in detail


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_an_unreadable_key_file_is_refused(tmp_path: Path) -> None:
    key = new_key(tmp_path / "unreadable", "unreadable")
    key.path.chmod(0o000)
    try:
        detail = refusal(lambda: load_runner_signer(str(key.path)))
    finally:
        key.path.chmod(0o600)

    assert detail == "runner_signer: key file not readable"


def test_an_app_pem_key_is_not_a_runner_signing_key(stage: Stage) -> None:
    detail = refusal(lambda: load_runner_signer(str(stage.key.file)))

    assert detail == "runner_signer: not an unencrypted OpenSSH Ed25519 private key"
    assert "PRIVATE KEY" not in detail


def test_a_public_key_file_is_refused(stage: Stage, tmp_path: Path) -> None:
    public = tmp_path / "runner.pub"
    public.write_text(key_of(stage).public + "\n", "ascii")
    public.chmod(0o600)

    detail = refusal(lambda: load_runner_signer(str(public)))

    assert detail == "runner_signer: not an unencrypted OpenSSH Ed25519 private key"


def test_a_passphrase_protected_key_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "locked"
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "synthetic-passphrase", "-f", str(path)],
        capture_output=True,
        check=True,
        stdin=subprocess.DEVNULL,
    )

    detail = refusal(lambda: load_runner_signer(str(path)))

    assert detail == "runner_signer: not an unencrypted OpenSSH Ed25519 private key"


def test_a_non_ed25519_key_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "ecdsa"
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ecdsa", "-N", "", "-f", str(path)],
        capture_output=True,
        check=True,
        stdin=subprocess.DEVNULL,
    )

    detail = refusal(lambda: load_runner_signer(str(path)))

    assert detail == "runner_signer: not an unencrypted OpenSSH Ed25519 private key"


def test_an_oversized_key_file_is_refused(stage: Stage, tmp_path: Path) -> None:
    path = tmp_path / "big"
    path.write_bytes(key_of(stage).path.read_bytes() + b"\n" * 20_000)
    path.chmod(0o600)

    detail = refusal(lambda: load_runner_signer(str(path)))

    assert detail == "runner_signer: not an unencrypted OpenSSH Ed25519 private key"


def test_a_key_file_replaced_after_loading_is_refused(stage: Stage, tmp_path: Path) -> None:
    key = new_key(tmp_path / "swap", "swap")
    signer = load_runner_signer(str(key.path))
    other = new_key(tmp_path / "other", "other")
    other.path.replace(key.path)

    detail = refusal(lambda: signer.sign(b"payload", RUNNER_IDENTITY_NAMESPACE))

    assert detail == "runner_signer: key file changed since it was loaded"
    assert private_body(key) not in detail


def test_the_signer_never_shows_its_key(stage: Stage) -> None:
    key = key_of(stage)
    signer = load_runner_signer(str(key.path))

    shown = f"{signer!r} {signer!s} {vars(signer) if hasattr(signer, '__dict__') else ''}"

    assert private_body(key) not in shown
    assert "PRIVATE KEY" not in shown


def test_no_agent_signs_for_the_runner(stage: Stage, monkeypatch: pytest.MonkeyPatch) -> None:
    """An agent socket in the environment is never used: the key file signs, or nothing does."""
    monkeypatch.setenv("SSH_AUTH_SOCK", "/nonexistent/agent.sock")
    payload = b"payload"

    found = load_runner_signer(str(key_of(stage).path)).sign(payload, RUNNER_IDENTITY_NAMESPACE)

    assert found == KeySigner("runner", key_of(stage)).sign(payload, RUNNER_IDENTITY_NAMESPACE)


def test_a_key_file_whose_secret_is_not_its_named_key_is_refused(
    stage: Stage, tmp_path: Path
) -> None:
    """The header names one key and the private section holds another: never a signer."""
    held, other = key_of(stage), key_of(stage, "foreign")
    lines = held.path.read_text("ascii").strip().splitlines()
    blob = base64.b64decode("".join(lines[1:-1]))
    named = github_runner_signer._public_blob(held.path.read_bytes())
    foreign = github_runner_signer._public_blob(other.path.read_bytes())
    assert named is not None and foreign is not None
    body = base64.b64encode(blob.replace(named, foreign, 1)).decode("ascii")
    path = tmp_path / "mixed"
    path.write_text("\n".join([lines[0], body, lines[-1], ""]), "ascii")
    path.chmod(0o600)

    detail = refusal(lambda: load_runner_signer(str(path)))

    assert detail == "runner_signer: not an unencrypted OpenSSH Ed25519 private key"
    assert private_body(held) not in detail


@pytest.mark.parametrize("signing", ["runner", "rotated", "foreign", "unbound"])
@pytest.mark.parametrize("payload", [b"", b"\x00\xff" * 3, b"r" * 70_000])
def test_every_key_and_payload_signs_exactly_as_ssh_keygen(
    stage: Stage, signing: str, payload: bytes
) -> None:
    key = key_of(stage, signing)

    found = load_runner_signer(str(key.path)).sign(payload, RUNNER_IDENTITY_NAMESPACE)

    assert found == KeySigner(signing, key).sign(payload, RUNNER_IDENTITY_NAMESPACE)


# --- review findings: no executable chosen by PATH (F1), no key reopened by name (F2) ------------


def test_a_substituted_ssh_keygen_on_path_never_runs_nor_sees_the_key(
    stage: Stage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1: an ``ssh-keygen`` first on ``PATH`` never runs and never learns where the key is."""
    trap, ran = tmp_path / "trap", tmp_path / "ran"
    trap.mkdir()
    fake = trap / "ssh-keygen"
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{ran}"\nexit 1\n', "ascii")
    fake.chmod(0o700)
    key = key_of(stage)
    expected = KeySigner("runner", key).sign(b"payload", RUNNER_IDENTITY_NAMESPACE)
    monkeypatch.setenv("PATH", f"{trap}{os.pathsep}{os.environ.get('PATH', os.defpath)}")

    found = load_runner_signer(str(key.path)).sign(b"payload", RUNNER_IDENTITY_NAMESPACE)

    assert not ran.exists(), ran.read_text() if ran.exists() else ""
    assert found == expected


def test_no_process_is_started_to_sign(stage: Stage, monkeypatch: pytest.MonkeyPatch) -> None:
    """F1: signing starts no process at all, so no executable is ever chosen."""
    signer = load_runner_signer(str(key_of(stage).path))

    def refuse_process(*_: object, **__: object) -> None:
        raise AssertionError("the signer started a process")

    monkeypatch.setattr(subprocess, "Popen", refuse_process)
    found = signer.sign(b"payload", RUNNER_IDENTITY_NAMESPACE)

    claimed = policy_trust.envelope(found)
    assert claimed is not None and claimed.namespace == RUNNER_IDENTITY_NAMESPACE


def test_a_key_swapped_after_the_last_check_never_signs(
    stage: Stage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F2: the file is replaced right after its final check; the checked key still signs."""
    key = new_key(tmp_path / "held", "held")
    other = new_key(tmp_path / "swap", "swap")
    held = KeySigner("held", key).sign(b"payload", RUNNER_IDENTITY_NAMESPACE)
    swapped = KeySigner("swap", other).sign(b"payload", RUNNER_IDENTITY_NAMESPACE)
    signer = load_runner_signer(str(key.path))
    checked = github_runner_signer._read

    def then_swap(location: str) -> Any:
        found = checked(location)
        other.path.replace(key.path)
        return found

    monkeypatch.setattr(github_runner_signer, "_read", then_swap)
    found = signer.sign(b"payload", RUNNER_IDENTITY_NAMESPACE)

    assert found == held
    assert found != swapped
    monkeypatch.setattr(github_runner_signer, "_read", checked)
    detail = refusal(lambda: signer.sign(b"payload", RUNNER_IDENTITY_NAMESPACE))
    assert detail == "runner_signer: key file changed since it was loaded"
