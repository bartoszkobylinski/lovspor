"""``ssh-keygen -Y verify`` for the forarbeider policy trust root (#738, FC7b).

The forarbeider package starts no process (``tests/unit/test_forarbeider_boundary.py``),
so the one OpenSSH call its signature checks need lives here, as narrow as it
can be:

- one fixed argument vector, ``ssh-keygen -Y verify``, with the signers file,
  the revocation list (``-r``), the principal, the namespace and an explicit
  ``verify-time``; no other subcommand can be run;
- the signers, revocation list and signature are written to a private
  temporary directory from the exact bytes the caller verified, so no path a
  caller names is read;
- list arguments only, no shell, a timeout;
- **the system's own program, never one on ``PATH``** (AR7c-13, #1153). It runs
  exactly :data:`TRUSTED_SSH_KEYGEN`, ``/usr/bin/ssh-keygen`` (macOS and
  Linux), and only if :func:`trusted_executable` holds: a regular executable
  file, not a symlink, owned by root, and neither it nor any directory above
  it is a symlink, someone else's, or writable by group or others. There is
  no search and no fallback: an untrusted or missing program is "cannot run"
  (``None``), which the caller reads as unverifiable. The program gets an
  empty environment, so no variable (``PATH``, an agent socket, a locale)
  steers it. A Homebrew or user-installed ``ssh-keygen`` is never used.

A definite answer (stdout, or ``""`` for a refusal) is remembered for the life
of the process (D7), keyed by every byte the verification reads: signers,
revocation list, principal, namespace, verify time, message and signature.
The policy checks asked the same question again and again (9 797 runs for
1 601 distinct questions in one test file). Remembering never widens trust:

- only an answer the trusted program gave is stored; "cannot run" (None),
  including an untrusted program, is never stored;
- a remembered answer is returned only while :func:`trusted_executable` still
  holds for :data:`TRUSTED_SSH_KEYGEN`, checked on every call as before, so a
  program that stops being trusted makes every question unverifiable again;
- a new revocation list, verify time, principal or namespace is a new question;
  the time is keyed as the UTC ``verify-time`` ssh-keygen receives, so a DST
  ``fold`` cannot make two instants one question;
- at most :data:`REMEMBERED` answers are kept, oldest out first.

It answers with OpenSSH's own stdout; judging it is the caller's job.
:mod:`lovspor.forarbeider.policy_trust` uses :func:`ssh_verify`. The crosswalk
approval check (:mod:`lovspor.crosswalk.approval`, #1167) runs its own
``ssh-keygen -Y`` subcommands through :func:`run_trusted_ssh_keygen`, so both
start exactly the same program under exactly the same policy.
"""

import os
import stat
import subprocess
import tempfile
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

TIMEOUT_SECONDS = 30
REMEMBERED = 1024
#: The only ``ssh-keygen`` the verifier runs: the operating system's, root's alone.
TRUSTED_SSH_KEYGEN: Final = Path("/usr/bin/ssh-keygen")
_ROOT: Final = 0
_OTHERS_WRITE: Final = stat.S_IWGRP | stat.S_IWOTH
_ANY_EXECUTE: Final = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH


@dataclass(frozen=True)
class SshVerification:
    """What ``ssh-keygen -Y verify`` checks a signature against."""

    allowed_signers: bytes
    revoked_keys: bytes
    principal: str
    namespace: str
    verify_time: datetime


#: Exactly what ``ssh-keygen -Y verify`` is given: signers, revocation list, principal,
#: namespace, the rendered UTC ``verify-time``, message, signature. The rendered time,
#: not the datetime: two instants an aware datetime compares equal (a DST ``fold``) are
#: two questions, and two equal instants in different zones are one.
_Question = tuple[bytes, bytes, str, str, str, bytes, bytes]
_answers: OrderedDict[_Question, str] = OrderedDict()
_lock = threading.Lock()


def clear_verify_cache() -> None:
    """Forget every remembered answer."""
    with _lock:
        _answers.clear()


def ssh_verify(check: SshVerification, message: bytes, signature: bytes) -> str | None:
    """stdout of a successful verification, ``""`` if refused, None if it cannot run."""
    if not _program_trusted():
        return None
    question = _question(check, bytes(message), bytes(signature))
    with _lock:
        if question in _answers:
            _answers.move_to_end(question)
            return _answers[question]
    answer = _ssh_verify_once(check, question[5], question[6])
    if answer is not None:
        with _lock:
            _answers[question] = answer
            while len(_answers) > REMEMBERED:
                _answers.popitem(last=False)
    return answer


def _verify_time(check: SshVerification) -> str:
    return f"{check.verify_time.astimezone(UTC):%Y%m%d%H%M%SZ}"


def _question(check: SshVerification, message: bytes, signature: bytes) -> _Question:
    parts = (bytes(check.allowed_signers), bytes(check.revoked_keys), check.principal)
    return (*parts, check.namespace, _verify_time(check), message, signature)


def _program_trusted() -> bool:
    program = TRUSTED_SSH_KEYGEN
    return trusted_executable(program, tuple(reversed(program.parents)), _ROOT)


def _ssh_verify_once(check: SshVerification, message: bytes, signature: bytes) -> str | None:
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(scratch)
        files = {"signers": check.allowed_signers, "revoked": check.revoked_keys, "sig": signature}
        for name, data in files.items():
            (directory / name).write_bytes(data)
        argv = ["-Y", "verify", "-f", str(directory / "signers")]
        argv += ["-I", check.principal, "-n", check.namespace, "-s", str(directory / "sig")]
        argv += ["-r", str(directory / "revoked"), "-O", f"verify-time={_verify_time(check)}"]
        return _run(argv, message)


def trusted_executable(executable: Path, above: tuple[Path, ...], owner: int) -> bool:
    """Whether ``executable`` may run: ``owner``'s alone, and so is every directory ``above`` it.

    Each path is ``lstat``ed, so a symlink is judged as itself and refused: the
    directories must be directories and the executable a regular file with an
    execute bit, all owned by ``owner`` and writable by neither group nor others.
    """
    if not all(_sole(directory, owner, stat.S_ISDIR) for directory in above):
        return False
    status = _sole(executable, owner, stat.S_ISREG)
    return status is not None and bool(status.st_mode & _ANY_EXECUTE)


def _sole(path: Path, owner: int, kind: Callable[[int], bool]) -> os.stat_result | None:
    """``path``'s own status if it is of ``kind``, ``owner``'s and nobody else may write it."""
    try:
        status = path.lstat()
    except OSError:
        return None
    mode = status.st_mode
    return status if kind(mode) and status.st_uid == owner and not mode & _OTHERS_WRITE else None


class UntrustedProgramError(OSError):
    """:data:`TRUSTED_SSH_KEYGEN` is missing or fails :func:`trusted_executable`; it never runs."""


def run_trusted_ssh_keygen(
    arguments: list[str], stdin: bytes, timeout: float
) -> subprocess.CompletedProcess[bytes]:
    """The trusted ``ssh-keygen`` with ``arguments``, in an empty environment.

    Raises:
        UntrustedProgramError: the program is missing or not trusted; nothing ran.
        OSError: it could not be started.
        subprocess.TimeoutExpired: it ran longer than ``timeout`` seconds.
    """
    program = TRUSTED_SSH_KEYGEN
    if not trusted_executable(program, tuple(reversed(program.parents)), _ROOT):
        raise UntrustedProgramError(f"untrusted or missing: {program}")
    return subprocess.run(  # noqa: S603 - the trusted absolute program, fixed argv, no shell
        [str(program), *arguments],
        input=stdin,
        capture_output=True,
        timeout=timeout,
        check=False,
        env={},
    )


def _run(arguments: list[str], stdin: bytes) -> str | None:
    """The trusted ``ssh-keygen`` with ``arguments``: None if it is not trusted or cannot run."""
    try:
        done = run_trusted_ssh_keygen(arguments, stdin, TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.decode(errors="replace") if done.returncode == 0 else ""
