"""AR7c-13: the SSHSIG verifier runs the system's ``ssh-keygen``, never one on ``PATH`` (#1153).

:func:`lovspor.ssh_signature.ssh_verify` is the one OpenSSH verification behind
every forarbeider signature judgement (owner policy, bot execution, anchor
witness, protection observer, runner identity), through
:func:`~lovspor.forarbeider.policy_trust.check_signature`. It must not take its
verdict from whatever program is first on the inherited ``PATH``: a fake that
prints a success line could make an invalid signature pass.

Every judgement here goes through the real ``check_signature`` and the real
OpenSSH verifier; only the attacker's program is fake. The trust policy itself
(regular file, no symlink, trusted owner, nobody else may write the file or any
directory above it) is exercised on throwaway trees with
:func:`~lovspor.ssh_signature.trusted_executable`, since a test cannot make a
root-owned file.
"""

import os
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from lovspor import ssh_signature
from lovspor.forarbeider.policy_trust import (
    POLICY_NAMESPACE,
    RELEASE_NAMESPACE,
    SignatureCheck,
    SignedBytes,
    TrustRoot,
    check_signature,
)
from lovspor.ssh_signature import SshVerification, ssh_verify, trusted_executable
from tests.unit.forarbeider_authorization_support import (
    CHECKED_AT,
    OWNER_NAMESPACES,
    SIGNED_AT,
    Key,
    new_key,
    sign,
    signer_line,
    trust_root,
)

MESSAGE = b'{"synthetic": "policy"}'


@pytest.fixture
def owner(tmp_path: Path) -> Key:
    return new_key(tmp_path / "keys", "owner")


@pytest.fixture
def root(tmp_path: Path, owner: Key) -> TrustRoot:
    return trust_root(tmp_path / "root", [signer_line("owner", owner, OWNER_NAMESPACES)])


def judged(root: TrustRoot, message: bytes, signature: bytes) -> SignatureCheck:
    return check_signature(root, SignedBytes(message, signature), POLICY_NAMESPACE, CHECKED_AT)


def forger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fingerprint: str) -> Path:
    """An ``ssh-keygen`` first on ``PATH`` that forges OpenSSH's success line; returns its log."""
    trap, log = tmp_path / "trap", tmp_path / "forger.log"
    trap.mkdir()
    fake = trap / "ssh-keygen"
    fake.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> "{log}"\n'
        "cat > /dev/null\n"
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in -I) who="$2";; -n) ns="$2";; esac; shift\n'
        "done\n"
        f'echo "Good \\"$ns\\" signature for $who with ED25519 key {fingerprint}"\n'
        "exit 0\n",
        "ascii",
    )
    fake.chmod(0o700)
    monkeypatch.setenv("PATH", f"{trap}{os.pathsep}{os.environ.get('PATH', os.defpath)}")
    return log


def fingerprint_of(root: TrustRoot, owner: Key) -> str:
    genuine = judged(root, MESSAGE, sign(owner, MESSAGE))
    assert genuine.verified and genuine.entry is not None, genuine.reason
    return genuine.entry.fingerprint


# --- the exploit: a program first on PATH decides the verdict ----------------------------------


def test_a_forged_success_never_verifies_an_altered_message(
    root: TrustRoot, owner: Key, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signature = sign(owner, MESSAGE)
    log = forger(tmp_path, monkeypatch, fingerprint_of(root, owner))

    check = judged(root, MESSAGE + b" altered", signature)

    assert (check.verified, check.reason) == (False, "signature_invalid")
    assert not log.exists(), log.read_text()


def test_the_fake_on_path_never_runs_for_a_valid_signature(
    root: TrustRoot, owner: Key, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signature = sign(owner, MESSAGE)
    log = forger(tmp_path, monkeypatch, fingerprint_of(root, owner))

    check = judged(root, MESSAGE, signature)

    assert (check.verified, check.reason) == (True, "signature_verified")
    assert not log.exists(), log.read_text()


def test_no_trusted_executable_is_unverifiable_and_never_falls_back_to_path(
    root: TrustRoot, owner: Key, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signature = sign(owner, MESSAGE)
    log = forger(tmp_path, monkeypatch, fingerprint_of(root, owner))
    monkeypatch.setattr(ssh_signature, "TRUSTED_SSH_KEYGEN", tmp_path / "absent" / "ssh-keygen")

    check = judged(root, MESSAGE, signature)

    assert (check.verified, check.reason) == (False, "signature_unverifiable")
    assert not log.exists()


def test_a_symlink_to_the_real_ssh_keygen_is_not_trusted(
    root: TrustRoot, owner: Key, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signature = sign(owner, MESSAGE)
    link = tmp_path / "bin" / "ssh-keygen"
    link.parent.mkdir()
    link.symlink_to(ssh_signature.TRUSTED_SSH_KEYGEN)
    monkeypatch.setattr(ssh_signature, "TRUSTED_SSH_KEYGEN", link)

    check = judged(root, MESSAGE, signature)

    assert (check.verified, check.reason) == (False, "signature_unverifiable")


def test_the_verifier_runs_the_absolute_system_program_with_no_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        seen.update(argv=argv, **kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout=b"ok\n")

    monkeypatch.setenv("SSH_AUTH_SOCK", "/nonexistent/agent.sock")
    monkeypatch.setattr(subprocess, "run", run)
    check = SshVerification(b"", b"", "owner", POLICY_NAMESPACE, SIGNED_AT)

    assert ssh_verify(check, MESSAGE, b"signature") == "ok\n"
    assert seen["argv"][:3] == ["/usr/bin/ssh-keygen", "-Y", "verify"]
    assert seen["env"] == {}


# --- the trust policy, condition by condition --------------------------------------------------


def tree(tmp_path: Path) -> tuple[Path, tuple[Path, ...]]:
    """A private ``base/bin/ssh-keygen`` and the directories above it that are checked."""
    base = tmp_path / "base"
    executable = base / "bin" / "ssh-keygen"
    executable.parent.mkdir(parents=True)
    base.chmod(0o755)
    executable.parent.chmod(0o755)
    executable.write_text("#!/bin/sh\nexit 0\n", "ascii")
    executable.chmod(0o755)
    return executable, (base, base / "bin")


def test_the_system_ssh_keygen_is_trusted_on_this_host() -> None:
    executable = ssh_signature.TRUSTED_SSH_KEYGEN
    above = tuple(reversed(executable.parents))

    assert trusted_executable(executable, above, owner=0)


def test_a_well_formed_tree_of_the_trusted_owner_is_trusted(tmp_path: Path) -> None:
    executable, above = tree(tmp_path)

    assert trusted_executable(executable, above, owner=os.geteuid())


def test_another_owner_is_not_trusted(tmp_path: Path) -> None:
    executable, above = tree(tmp_path)

    assert not trusted_executable(executable, above, owner=os.geteuid() + 1)


@pytest.mark.parametrize("depth", [0, 1])
def test_a_directory_owned_by_someone_else_is_not_trusted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, depth: int
) -> None:
    executable, above = tree(tmp_path)
    original_lstat = Path.lstat

    def lstat(path: Path) -> Any:
        status = original_lstat(path)
        if path == above[depth]:
            return SimpleNamespace(st_mode=status.st_mode, st_uid=os.geteuid() + 1)
        return status

    monkeypatch.setattr(Path, "lstat", lstat)
    assert not trusted_executable(executable, above, owner=os.geteuid())


def test_untrusted_ancestor_prevents_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    program = ssh_signature.TRUSTED_SSH_KEYGEN
    original_lstat = Path.lstat

    def lstat(path: Path) -> Any:
        if path == program.parent:
            raise OSError("cannot inspect ancestor")
        return original_lstat(path)

    def run(*args: object, **kwargs: object) -> None:
        pytest.fail("an untrusted verifier must not run")

    monkeypatch.setattr(Path, "lstat", lstat)
    monkeypatch.setattr(subprocess, "run", run)
    check = SshVerification(b"", b"", "owner", POLICY_NAMESPACE, SIGNED_AT)

    assert ssh_verify(check, MESSAGE, b"signature") is None


def test_a_missing_executable_is_not_trusted(tmp_path: Path) -> None:
    executable, above = tree(tmp_path)
    executable.unlink()

    assert not trusted_executable(executable, above, owner=os.geteuid())


def test_a_symlinked_executable_is_not_trusted(tmp_path: Path) -> None:
    executable, above = tree(tmp_path)
    real = executable.with_name("real")
    executable.replace(real)
    executable.symlink_to(real)

    assert not trusted_executable(executable, above, owner=os.geteuid())


@pytest.mark.parametrize("mode", [0o775, 0o757, 0o777])
def test_a_writable_executable_is_not_trusted(tmp_path: Path, mode: int) -> None:
    executable, above = tree(tmp_path)
    executable.chmod(mode)

    assert not trusted_executable(executable, above, owner=os.geteuid())


def test_a_non_executable_file_is_not_trusted(tmp_path: Path) -> None:
    executable, above = tree(tmp_path)
    executable.chmod(0o644)

    assert not trusted_executable(executable, above, owner=os.geteuid())


def test_a_directory_is_not_an_executable(tmp_path: Path) -> None:
    executable, above = tree(tmp_path)
    executable.unlink()
    executable.mkdir(mode=0o755)

    assert not trusted_executable(executable, above, owner=os.geteuid())


@pytest.mark.parametrize("depth", [0, 1])
@pytest.mark.parametrize("mode", [0o775, 0o757, 0o1777])
def test_a_writable_directory_above_is_not_trusted(tmp_path: Path, depth: int, mode: int) -> None:
    executable, above = tree(tmp_path)
    above[depth].chmod(mode)

    try:
        assert not trusted_executable(executable, above, owner=os.geteuid())
    finally:
        above[depth].chmod(0o755)


def test_a_symlinked_directory_above_is_not_trusted(tmp_path: Path) -> None:
    executable, above = tree(tmp_path)
    moved = tmp_path / "elsewhere"
    above[1].replace(moved)
    above[1].symlink_to(moved)

    assert not trusted_executable(executable, above, owner=os.geteuid())


def test_a_file_where_a_directory_belongs_is_not_trusted(tmp_path: Path) -> None:
    executable, above = tree(tmp_path)
    plain = tmp_path / "plain"
    plain.write_text("", "ascii")

    assert not trusted_executable(executable, (*above, plain), owner=os.geteuid())


# --- failures fail closed through check_signature ----------------------------------------------


@pytest.mark.parametrize(
    "failure", [OSError("exec format error"), subprocess.TimeoutExpired("ssh-keygen", 30)]
)
def test_an_execution_failure_or_timeout_is_unverifiable(
    root: TrustRoot, owner: Key, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    signature = sign(owner, MESSAGE)

    def run(*_: object, **__: object) -> None:
        raise failure

    monkeypatch.setattr(subprocess, "run", run)

    check = judged(root, MESSAGE, signature)

    assert (check.verified, check.reason) == (False, "signature_unverifiable")


def test_a_real_timeout_is_unverifiable(
    root: TrustRoot, owner: Key, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The trusted program itself overruns: the timeout still fails closed."""
    signature = sign(owner, MESSAGE)
    monkeypatch.setattr(ssh_signature, "TIMEOUT_SECONDS", 0.000_001)

    check = judged(root, MESSAGE, signature)

    assert (check.verified, check.reason) == (False, "signature_unverifiable")


# --- the verification semantics are unchanged --------------------------------------------------


def test_a_valid_signature_is_verified(root: TrustRoot, owner: Key) -> None:
    check = judged(root, MESSAGE, sign(owner, MESSAGE))

    assert (check.verified, check.reason) == (True, "signature_verified")
    assert check.entry is not None and check.entry.principal == "owner"


def test_an_altered_message_is_invalid(root: TrustRoot, owner: Key) -> None:
    check = judged(root, MESSAGE + b" ", sign(owner, MESSAGE))

    assert (check.verified, check.reason) == (False, "signature_invalid")


def test_a_signature_in_another_namespace_is_refused(root: TrustRoot, owner: Key) -> None:
    check = judged(root, MESSAGE, sign(owner, MESSAGE, RELEASE_NAMESPACE))

    assert (check.verified, check.reason) == (False, "signature_namespace_mismatch")


def test_a_namespace_the_key_is_not_listed_for_is_refused(root: TrustRoot, owner: Key) -> None:
    signed = SignedBytes(MESSAGE, sign(owner, MESSAGE, RELEASE_NAMESPACE))

    check = check_signature(root, signed, RELEASE_NAMESPACE, CHECKED_AT)

    assert (check.verified, check.reason) == (False, "signer_role_not_permitted")


def test_a_stranger_key_is_refused(root: TrustRoot, tmp_path: Path) -> None:
    stranger = new_key(tmp_path / "keys", "stranger")

    check = judged(root, MESSAGE, sign(stranger, MESSAGE))

    assert (check.verified, check.reason) == (False, "signer_not_in_trust_root")


def test_a_revoked_key_is_refused(owner: Key, tmp_path: Path) -> None:
    revoked = trust_root(
        tmp_path / "revoked-root", [signer_line("owner", owner, OWNER_NAMESPACES)], (owner,)
    )

    check = judged(revoked, MESSAGE, sign(owner, MESSAGE))

    assert (check.verified, check.reason) == (False, "signer_key_revoked")


@pytest.mark.parametrize(
    "signature",
    [
        b"",
        b"not a signature",
        b"-----BEGIN SSH SIGNATURE-----\nAAAA\n-----END SSH SIGNATURE-----\n",
    ],
)
def test_a_malformed_signature_is_refused(root: TrustRoot, signature: bytes) -> None:
    check = judged(root, MESSAGE, signature)

    assert (check.verified, check.reason) == (False, "signature_malformed")


def test_openssh_itself_refuses_another_principal_and_a_revoked_key(
    root: TrustRoot, owner: Key
) -> None:
    """Below check_signature: the trusted program still applies -I and -r itself."""
    signature = sign(owner, MESSAGE)
    good = SshVerification(root.signers, b"", "owner", POLICY_NAMESPACE, SIGNED_AT)
    other = SshVerification(root.signers, b"", "someone-else", POLICY_NAMESPACE, SIGNED_AT)
    revoked = SshVerification(
        root.signers, f"{owner.public}\n".encode(), "owner", POLICY_NAMESPACE, SIGNED_AT
    )

    assert (ssh_verify(good, MESSAGE, signature) or "").startswith('Good "')
    assert ssh_verify(other, MESSAGE, signature) == ""
    assert ssh_verify(revoked, MESSAGE, signature) == ""


def test_trusted_executable_reads_no_symlink_target(tmp_path: Path) -> None:
    """lstat, not stat: a symlink is judged as itself, whatever it points to."""
    executable, above = tree(tmp_path)
    link = executable.with_name("link")
    link.symlink_to(executable)

    assert stat.S_ISLNK(link.lstat().st_mode)
    assert not trusted_executable(link, above, owner=os.geteuid())
