"""The policy signature subprocess uses exact evidence and fails closed."""

import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from lovspor import ssh_signature
from lovspor.ssh_signature import TIMEOUT_SECONDS, SshVerification, ssh_verify
from tests.unit.forarbeider_authorization_support import SIGNED_AT


def test_ssh_verify_passes_exact_bytes_and_removes_temporary_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    check = SshVerification(b"signers\r\n", b"revoked\n", "owner", "policy", SIGNED_AT)
    paths: list[Path] = []

    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        signers, signature, revoked = (
            Path(argv[argv.index(flag) + 1]) for flag in ("-f", "-s", "-r")
        )
        paths.extend((signers, signature, revoked))
        assert signers.read_bytes() == check.allowed_signers
        assert revoked.read_bytes() == check.revoked_keys
        assert signature.read_bytes() == b"signature\r\n"
        assert argv == [
            "/usr/bin/ssh-keygen",
            "-Y",
            "verify",
            "-f",
            str(signers),
            "-I",
            "owner",
            "-n",
            "policy",
            "-s",
            str(signature),
            "-r",
            str(revoked),
            "-O",
            "verify-time=20261114100000Z",
        ]
        assert kwargs == {
            "input": b"message\x00\r\n",
            "capture_output": True,
            "timeout": TIMEOUT_SECONDS,
            "check": False,
            "env": {},
        }
        return subprocess.CompletedProcess(argv, 0, stdout=b"verified\n")

    monkeypatch.setattr(subprocess, "run", run)
    assert ssh_verify(check, b"message\x00\r\n", b"signature\r\n") == "verified\n"
    assert paths
    assert all(not path.parent.exists() for path in paths)


@pytest.mark.parametrize(
    "failure", [FileNotFoundError("ssh-keygen"), subprocess.TimeoutExpired("ssh-keygen", 30)]
)
def test_ssh_verify_process_failure_is_unverifiable(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    def run(*args: Any, **kwargs: Any) -> None:
        raise failure

    monkeypatch.setattr(subprocess, "run", run)
    check = SshVerification(b"", b"", "owner", "policy", SIGNED_AT)
    assert ssh_verify(check, b"message", b"signature") is None


def test_ssh_verify_nonzero_exit_discards_success_shaped_stdout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(argv, 1, stdout=b'Good "policy" signature for owner')

    monkeypatch.setattr(subprocess, "run", run)
    check = SshVerification(b"", b"", "owner", "policy", SIGNED_AT)
    assert ssh_verify(check, b"message", b"signature") == ""


class TestRememberedAnswers:
    """D7: one ``ssh-keygen -Y verify`` per distinct question in a process.

    A test rig verified the same (signers, revoked, principal, namespace, time,
    message, signature) over and over: 9 797 calls for 1 601 distinct inputs in
    one test file, each a subprocess. The answer is a function of those bytes.
    """

    @pytest.fixture
    def calls(self, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
        seen: list[list[str]] = []

        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, stdout=b"verified\n")

        monkeypatch.setattr(subprocess, "run", run)
        return seen

    def test_the_same_question_runs_ssh_keygen_once(self, calls: list[list[str]]) -> None:
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)

        answers = [ssh_verify(check, b"message", b"signature") for _ in range(3)]

        assert answers == ["verified\n"] * 3
        assert len(calls) == 1

    @pytest.mark.parametrize(
        "change",
        [
            {"allowed_signers": b"other"},
            {"revoked_keys": b"other"},
            {"principal": "bot"},
            {"namespace": "limits"},
            {"verify_time": SIGNED_AT.replace(second=1)},
        ],
    )
    def test_any_different_input_is_a_new_question(
        self, calls: list[list[str]], change: dict[str, object]
    ) -> None:
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)
        ssh_verify(check, b"message", b"signature")

        ssh_verify(replace(check, **change), b"message", b"signature")  # type: ignore[arg-type]
        ssh_verify(check, b"other message", b"signature")
        ssh_verify(check, b"message", b"other signature")

        assert len(calls) == 4

    def test_a_refusal_is_remembered_like_any_answer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        seen: list[int] = []

        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
            seen.append(1)
            return subprocess.CompletedProcess(argv, 1, stdout=b"")

        monkeypatch.setattr(subprocess, "run", run)
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)

        assert [ssh_verify(check, b"m", b"x") for _ in range(2)] == ["", ""]
        assert len(seen) == 1

    def test_could_not_run_is_never_remembered(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """None is the process failing, not an answer: the next call asks again."""
        outcomes = [FileNotFoundError("ssh-keygen"), None]

        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
            failure = outcomes.pop(0)
            if failure is not None:
                raise failure
            return subprocess.CompletedProcess(argv, 0, stdout=b"verified\n")

        monkeypatch.setattr(subprocess, "run", run)
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)

        assert ssh_verify(check, b"m", b"x") is None
        assert ssh_verify(check, b"m", b"x") == "verified\n"

    def test_the_memory_is_bounded(
        self, calls: list[list[str]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(ssh_signature, "REMEMBERED", 2)
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)
        for message in (b"1", b"2", b"3"):
            ssh_verify(check, message, b"x")

        ssh_verify(check, b"1", b"x")

        assert len(calls) == 4

    def test_clearing_forgets_every_answer(self, calls: list[list[str]]) -> None:
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)
        ssh_verify(check, b"m", b"x")

        ssh_signature.clear_verify_cache()
        ssh_verify(check, b"m", b"x")

        assert len(calls) == 2


class TestRememberedAnswersKeepTheTrustedProgramRule:
    """D7 under AR7c-13 (#1171): remembering an answer never widens trust."""

    @pytest.fixture
    def calls(self, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
        seen: list[list[str]] = []

        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, stdout=b"verified\n")

        monkeypatch.setattr(subprocess, "run", run)
        monkeypatch.setattr(ssh_signature, "trusted_executable", lambda *_: True)
        return seen

    def test_a_remembered_answer_is_unverifiable_once_the_program_is_no_longer_trusted(
        self, calls: list[list[str]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)
        assert ssh_verify(check, b"m", b"x") == "verified\n"

        monkeypatch.setattr(ssh_signature, "trusted_executable", lambda *_: False)

        assert ssh_verify(check, b"m", b"x") is None
        assert len(calls) == 1

    def test_an_untrusted_program_leaves_nothing_remembered(
        self, calls: list[list[str]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)
        monkeypatch.setattr(ssh_signature, "trusted_executable", lambda *_: False)
        assert ssh_verify(check, b"m", b"x") is None

        monkeypatch.setattr(ssh_signature, "trusted_executable", lambda *_: True)

        assert ssh_verify(check, b"m", b"x") == "verified\n"
        assert len(calls) == 1

    def test_the_trusted_program_is_the_one_that_answers(self, calls: list[list[str]]) -> None:
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)

        ssh_verify(check, b"m", b"x")

        assert calls[0][0] == str(ssh_signature.TRUSTED_SSH_KEYGEN)

    def test_bytes_like_inputs_are_remembered_by_their_bytes(self, calls: list[list[str]]) -> None:
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)

        ssh_verify(check, bytearray(b"m"), bytearray(b"x"))  # type: ignore[arg-type]
        ssh_verify(check, b"m", b"x")

        assert len(calls) == 1

    def test_a_cache_hit_updates_the_eviction_order(
        self, calls: list[list[str]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(ssh_signature, "REMEMBERED", 2)
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)

        for message in (b"1", b"2", b"1", b"3", b"1"):
            assert ssh_verify(check, message, b"x") == "verified\n"
        assert len(calls) == 3

        assert ssh_verify(check, b"2", b"x") == "verified\n"
        assert len(calls) == 4


class TestRememberedAnswersKeyOnWhatSshKeygenSees:
    """Security review of D7: the key is the bytes and the rendered UTC time ssh-keygen gets."""

    @pytest.fixture
    def calls(self, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
        seen: list[list[str]] = []

        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, stdout=b"verified\n")

        monkeypatch.setattr(subprocess, "run", run)
        monkeypatch.setattr(ssh_signature, "trusted_executable", lambda *_: True)
        return seen

    def test_two_instants_a_dst_fold_compares_equal_are_two_questions(
        self, calls: list[list[str]]
    ) -> None:
        oslo = ZoneInfo("Europe/Oslo")
        first = datetime(2026, 10, 25, 2, 30, tzinfo=oslo, fold=0)  # 00:30Z
        second = datetime(2026, 10, 25, 2, 30, tzinfo=oslo, fold=1)  # 01:30Z
        assert first == second and first.astimezone(UTC) != second.astimezone(UTC)

        for moment in (first, second):
            ssh_verify(SshVerification(b"s", b"r", "owner", "policy", moment), b"m", b"x")

        assert len(calls) == 2
        times = [argv[argv.index("-O") + 1] for argv in calls]
        assert times == ["verify-time=20261025003000Z", "verify-time=20261025013000Z"]

    def test_one_instant_in_two_zones_is_one_question(self, calls: list[list[str]]) -> None:
        utc = datetime(2026, 11, 14, 10, 0, tzinfo=UTC)
        oslo = utc.astimezone(ZoneInfo("Europe/Oslo"))

        for moment in (utc, oslo):
            ssh_verify(SshVerification(b"s", b"r", "owner", "policy", moment), b"m", b"x")

        assert len(calls) == 1

    @pytest.mark.parametrize(
        "failure", [subprocess.TimeoutExpired("ssh-keygen", 30), PermissionError("ssh-keygen")]
    )
    def test_no_could_not_run_answer_is_remembered(
        self, monkeypatch: pytest.MonkeyPatch, failure: Exception
    ) -> None:
        outcomes: list[Exception | None] = [failure, None]

        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
            outcome = outcomes.pop(0)
            if outcome is not None:
                raise outcome
            return subprocess.CompletedProcess(argv, 0, stdout=b"verified\n")

        monkeypatch.setattr(subprocess, "run", run)
        monkeypatch.setattr(ssh_signature, "trusted_executable", lambda *_: True)
        check = SshVerification(b"s", b"r", "owner", "policy", SIGNED_AT)

        assert ssh_verify(check, b"m", b"x") is None
        assert ssh_verify(check, b"m", b"x") == "verified\n"
