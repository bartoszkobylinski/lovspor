"""#1167: the crosswalk approval check runs only the system's trusted ``ssh-keygen``.

``lovspor.crosswalk.approval`` used to run ``ssh-keygen`` from the inherited
``PATH`` and take its exit code as OpenSSH's verdict. A stand-in first on
``PATH`` that printed the shipped owner's principal and exited 0 made a junk
signature an approval by ``lovspor-owner``. It now goes through
``lovspor.ssh_signature.run_trusted_ssh_keygen``, the AR7c-13 policy.

Every judgement here is the real ``verify_signature`` (or ``signed_approval``)
with the real OpenSSH verifier; only the attacker's program is fake. Keys are
throwaway ones, made before any ``PATH`` is changed.
"""

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from lovspor import ssh_signature
from lovspor.crosswalk import approval as approvals
from lovspor.crosswalk.approval import verify_signature
from lovspor.crosswalk.errors import CrosswalkError
from tests.unit.crosswalk_signing import PRINCIPAL, new_signer, sign

CANNOT = "approval signature could not be checked: ssh-keygen"
REFUSED = "approval signature refused: not by a trusted signer"
JUNK = b"-----BEGIN SSH SIGNATURE-----\nnot a signature\n-----END SSH SIGNATURE-----\n"
FORGER = (
    "#!/bin/sh\n"
    'echo "$@" >> "{log}"\n'
    'case "$2" in find-principals) echo "{principal}";; esac\n'
    "exit 0\n"
)


def forger(directory: Path, monkeypatch: pytest.MonkeyPatch, principal: str) -> Path:
    """A fake ``ssh-keygen`` first on ``PATH`` that forges success; the log it writes if run."""
    log = directory / "forger.log"
    program = directory / "bin" / "ssh-keygen"
    program.parent.mkdir(parents=True)
    program.write_text(FORGER.format(log=log, principal=principal), encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    return log


def refusal(message: bytes, signature: Path, signers: Path) -> str:
    with pytest.raises(CrosswalkError) as caught:
        verify_signature(message, signature, signers)
    return str(caught.value)


def test_a_forged_success_never_makes_a_junk_signature_the_shipped_owners(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signature = tmp_path / "approval.json.sig"
    signature.write_bytes(JUNK)
    log = forger(tmp_path, monkeypatch, "lovspor-owner")

    assert refusal(b"forged approval", signature, approvals.TRUSTED_SIGNERS) == REFUSED
    assert not log.exists()


def test_a_forged_success_never_verifies_an_altered_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signer = new_signer(tmp_path / "keys")
    message = tmp_path / "approval.json"
    message.write_bytes(b"signed approval")
    signature = sign(signer, message)
    log = forger(tmp_path, monkeypatch, PRINCIPAL)

    assert refusal(b"altered approval", signature, signer.signers) == REFUSED
    assert not log.exists()


def test_a_valid_signature_is_verified_by_the_system_program_not_the_fake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signer = new_signer(tmp_path / "keys")
    message = tmp_path / "approval.json"
    message.write_bytes(b"signed approval")
    signature = sign(signer, message)
    log = forger(tmp_path, monkeypatch, "someone-else")

    assert verify_signature(b"signed approval", signature, signer.signers).principal == PRINCIPAL
    assert not log.exists()


def test_signed_approval_with_a_fake_on_path_accepts_only_the_real_signature(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signer = new_signer(tmp_path / "keys")
    message = tmp_path / "approval.json"
    message.write_bytes(b"signed approval")
    signature = sign(signer, message)
    log = forger(tmp_path, monkeypatch, PRINCIPAL)
    approval: Any = object()

    signed = approvals.signed_approval(b"signed approval", approval, signature, signer.signers)
    assert signed.signer.principal == PRINCIPAL
    with pytest.raises(CrosswalkError, match="approval signature refused"):
        approvals.signed_approval(b"other approval", approval, signature, signer.signers)
    assert not log.exists()


def test_both_stages_run_the_absolute_system_program_with_no_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signer = new_signer(tmp_path / "keys")
    message = tmp_path / "approval.json"
    message.write_bytes(b"signed approval")
    signature = sign(signer, message)
    real_run = subprocess.run
    seen: list[tuple[list[str], dict[str, object]]] = []

    def spy(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append((argv, kwargs))
        return real_run(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy)
    verify_signature(b"signed approval", signature, signer.signers)

    assert [argv[:3] for argv, _ in seen] == [
        ["/usr/bin/ssh-keygen", "-Y", "find-principals"],
        ["/usr/bin/ssh-keygen", "-Y", "verify"],
    ]
    assert all(kwargs["env"] == {} for _, kwargs in seen)
    assert all(kwargs["timeout"] == approvals._SSH_KEYGEN_TIMEOUT for _, kwargs in seen)
    assert seen[1][1]["input"] == b"signed approval"


def test_a_missing_trusted_program_cannot_check_and_never_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signer = new_signer(tmp_path / "keys")
    message = tmp_path / "approval.json"
    message.write_bytes(b"signed approval")
    signature = sign(signer, message)
    log = forger(tmp_path, monkeypatch, PRINCIPAL)
    monkeypatch.setattr(ssh_signature, "TRUSTED_SSH_KEYGEN", tmp_path / "absent" / "ssh-keygen")

    assert refusal(b"signed approval", signature, signer.signers) == CANNOT
    assert not log.exists()


def test_a_symlink_to_the_system_program_is_not_trusted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signer = new_signer(tmp_path / "keys")
    message = tmp_path / "approval.json"
    message.write_bytes(b"signed approval")
    signature = sign(signer, message)
    link = tmp_path / "ssh-keygen"
    link.symlink_to("/usr/bin/ssh-keygen")
    monkeypatch.setattr(ssh_signature, "TRUSTED_SSH_KEYGEN", link)

    assert refusal(b"signed approval", signature, signer.signers) == CANNOT


@pytest.mark.parametrize("mode", [0o755, 0o775, 0o757, 0o777])
def test_a_program_that_is_not_roots_alone_never_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: int
) -> None:
    """A user-owned (and here also group- or world-writable) stand-in in the trusted place."""
    signature = tmp_path / "approval.json.sig"
    signature.write_bytes(JUNK)
    log = tmp_path / "planted.log"
    planted = tmp_path / "planted" / "ssh-keygen"
    planted.parent.mkdir()
    planted.write_text(FORGER.format(log=log, principal="lovspor-owner"), encoding="utf-8")
    planted.chmod(mode)
    monkeypatch.setattr(ssh_signature, "TRUSTED_SSH_KEYGEN", planted)

    assert refusal(b"forged approval", signature, approvals.TRUSTED_SIGNERS) == CANNOT
    assert not log.exists()


@pytest.mark.parametrize(
    "failure",
    [FileNotFoundError("ssh-keygen unavailable"), subprocess.TimeoutExpired("ssh-keygen", 30)],
)
def test_a_start_failure_or_timeout_cannot_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    signer = new_signer(tmp_path / "keys")
    message = tmp_path / "approval.json"
    message.write_bytes(b"signed approval")
    signature = sign(signer, message)

    def broken(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        raise failure

    monkeypatch.setattr(subprocess, "run", broken)
    with pytest.raises(CrosswalkError) as caught:
        verify_signature(b"signed approval", signature, signer.signers)
    assert str(caught.value) == CANNOT
    assert caught.value.__cause__ is failure


def test_a_real_timeout_cannot_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    signer = new_signer(tmp_path / "keys")
    message = tmp_path / "approval.json"
    message.write_bytes(b"signed approval")
    signature = sign(signer, message)
    monkeypatch.setattr(approvals, "_SSH_KEYGEN_TIMEOUT", 0.000001)

    assert refusal(b"signed approval", signature, signer.signers) == CANNOT


def test_another_namespace_is_refused(tmp_path: Path) -> None:
    signer = new_signer(tmp_path / "keys")
    message = tmp_path / "approval.json"
    message.write_bytes(b"signed approval")
    signature = sign(signer, message, namespace="lovspor-forarbeider-policy")

    assert refusal(b"signed approval", signature, signer.signers) == REFUSED


def test_a_key_not_in_the_signers_file_is_refused(tmp_path: Path) -> None:
    signer = new_signer(tmp_path / "keys")
    stranger = new_signer(tmp_path / "stranger", name="stranger")
    message = tmp_path / "approval.json"
    message.write_bytes(b"signed approval")
    signature = sign(stranger, message)

    assert refusal(b"signed approval", signature, signer.signers).startswith(
        "approval signature refused"
    )


def test_a_malformed_signature_is_refused(tmp_path: Path) -> None:
    signer = new_signer(tmp_path / "keys")
    signature = tmp_path / "approval.json.sig"
    signature.write_bytes(JUNK)

    assert refusal(b"signed approval", signature, signer.signers) == REFUSED


def test_the_system_program_is_trusted_on_this_host() -> None:
    program = ssh_signature.TRUSTED_SSH_KEYGEN
    assert ssh_signature.trusted_executable(program, tuple(reversed(program.parents)), 0)
