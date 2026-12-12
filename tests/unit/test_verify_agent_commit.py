"""scripts/ci/verify_agent_commit.sh: the push job's check of the round's commit (#1254).

The job that ran the agent's tests hands its commit over as a git bundle, and
code that ran in that job could have replaced it. The push job accepts the
bundle only when it carries exactly the declared commit, one commit on the
round's base, under the pinned identity and message, within the lane's scope,
with no symlink or submodule. Each refusal is exercised here on a real
repository; nothing is mocked.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "ci"
_VERIFY = _SCRIPTS / "verify_agent_commit.sh"
_SCOPE = _SCRIPTS / "assert_codex_scope.sh"
_IDENTITY = "codex-ci"
_MESSAGE = "test: add independent coverage for PR #7 [agent:codex-tests]"
_ENV = {"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": "/nonexistent"}


def _git(repo: Path, *args: str, identity: str = "owner") -> str:
    config = [
        "-c",
        f"user.name={identity}",
        "-c",
        f"user.email={identity}@users.noreply.github.com",
        "-c",
        "commit.gpgsign=false",
    ]
    done = subprocess.run(
        ["git", *config, *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


class _Round:
    """A base commit in `src`, a clean clone of it in `subject`."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.src = tmp_path / "src"
        self.src.mkdir()
        _git(self.src, "init", "-q", "-b", "feat/x")
        (self.src / "tests" / "unit").mkdir(parents=True)
        (self.src / "tests" / "unit" / "test_a.py").write_text("x = 1\n", encoding="utf-8")
        _git(self.src, "add", "-A")
        _git(self.src, "commit", "-q", "-m", "base")
        self.base = _git(self.src, "rev-parse", "HEAD")
        self.subject = tmp_path / "subject"
        subprocess.run(["git", "clone", "-q", str(self.src), str(self.subject)], check=True)
        self.bundle = tmp_path / "agent-commit.bundle"

    def write(self, path: str, text: str = "y = 2\n") -> None:
        target = self.src / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, identity: str = _IDENTITY, message: str = _MESSAGE) -> str:
        _git(self.src, "add", "-A")
        _git(self.src, "commit", "-q", "-m", message, identity=identity)
        return _git(self.src, "rev-parse", "HEAD")

    def hand_over(self, *revs: str) -> None:
        _git(self.src, "branch", "-f", "agent-commit", "HEAD")
        spec = revs or (f"{self.base}..agent-commit",)
        _git(self.src, "bundle", "create", "-q", str(self.bundle), *spec)

    def verify(
        self, commit: str, lane: str = "tests", **override: str
    ) -> subprocess.CompletedProcess[str]:
        args = {
            "bundle": str(self.bundle),
            "base": self.base,
            "commit": commit,
            "lane": lane,
            "identity": _IDENTITY,
            "message": _MESSAGE,
        } | override
        return subprocess.run(
            [str(_VERIFY), *args.values()],
            cwd=self.subject,
            env=_ENV,
            capture_output=True,
            text=True,
            check=False,
        )


@pytest.fixture
def round_(tmp_path: Path) -> _Round:
    return _Round(tmp_path)


def test_a_round_within_its_scope_is_verified(round_: _Round) -> None:
    round_.write("tests/unit/test_b.py")
    commit = round_.commit()
    round_.hand_over()

    done = round_.verify(commit)

    assert done.returncode == 0, done.stderr
    assert f"verified {commit}" in done.stdout
    assert _git(round_.subject, "rev-parse", "HEAD") == round_.base, "nothing is checked out"


def test_the_usage_is_exact(round_: _Round) -> None:
    done = subprocess.run(
        [str(_VERIFY), "a"], env=_ENV, capture_output=True, text=True, check=False
    )
    assert done.returncode == 2


@pytest.mark.parametrize(
    ("override", "says"),
    [
        ({"base": "main"}, "is not a full commit id"),
        ({"identity": "codex"}, "is not <author>-ci"),
        ({"identity": "codex-ci; rm -rf"}, "is not <author>-ci"),
    ],
)
def test_malformed_pins_are_refused(round_: _Round, override: dict[str, str], says: str) -> None:
    round_.write("tests/unit/test_b.py")
    commit = round_.commit()
    round_.hand_over()

    done = round_.verify(commit, **override)

    assert done.returncode == 1
    assert says in done.stderr


def test_a_missing_bundle_is_refused(round_: _Round) -> None:
    done = round_.verify("c" * 40)
    assert done.returncode == 1
    assert "there is no bundle" in done.stderr


def test_a_bundle_carrying_another_commit_is_refused(round_: _Round) -> None:
    round_.write("tests/unit/test_b.py")
    declared = round_.commit()
    round_.write("tests/unit/test_c.py")
    round_.commit()
    round_.hand_over()

    done = round_.verify(declared)

    assert done.returncode == 1
    assert "not exactly" in done.stderr


def test_two_commits_are_refused(round_: _Round) -> None:
    round_.write("tests/unit/test_b.py")
    round_.commit()
    round_.write("tests/unit/test_c.py")
    commit = round_.commit()
    round_.hand_over()

    done = round_.verify(commit)

    assert done.returncode == 1
    assert "exactly one parent" in done.stderr


def test_a_commit_on_another_base_is_refused(round_: _Round) -> None:
    round_.write("tests/unit/test_b.py")
    commit = round_.commit()
    round_.hand_over()
    _git(round_.subject, "commit", "-q", "--allow-empty", "-m", "elsewhere")
    elsewhere = _git(round_.subject, "rev-parse", "HEAD")

    done = round_.verify(commit, base=elsewhere)

    assert done.returncode == 1
    assert "does not apply" in done.stderr or "exactly one parent" in done.stderr


@pytest.mark.parametrize(
    ("identity", "message", "says"),
    [
        ("mallory-ci", _MESSAGE, "the author is"),
        (_IDENTITY, "test: something else", "not the pinned marker"),
    ],
)
def test_the_identity_and_the_message_are_pinned(
    round_: _Round, identity: str, message: str, says: str
) -> None:
    round_.write("tests/unit/test_b.py")
    commit = round_.commit(identity=identity, message=message)
    round_.hand_over()

    done = round_.verify(commit)

    assert done.returncode == 1
    assert says in done.stderr


def test_a_file_outside_the_scope_is_refused(round_: _Round) -> None:
    round_.write("scripts/ci/push_with_retry.sh", "#!/bin/sh\n")
    commit = round_.commit()
    round_.hand_over()

    done = round_.verify(commit)

    assert done.returncode == 1
    assert "SCOPE VIOLATION" in done.stderr


def test_the_remediation_lane_keeps_its_narrower_scope(round_: _Round) -> None:
    round_.write("tests/fixtures/x.json", "{}\n")
    commit = round_.commit()
    round_.hand_over()

    assert round_.verify(commit, lane="tests").returncode == 0
    assert round_.verify(commit, lane="remediation").returncode == 1


def test_a_protected_contract_is_refused(round_: _Round) -> None:
    round_.write("tests/fixtures/add_only/sync-boundary.json", "{}\n")
    commit = round_.commit()
    round_.hand_over()

    done = round_.verify(commit)

    assert done.returncode == 1
    assert "protected preservation contracts" in done.stderr


def test_a_deleted_test_is_refused(round_: _Round) -> None:
    (round_.src / "tests" / "unit" / "test_a.py").unlink()
    round_.write("tests/unit/test_b.py")
    commit = round_.commit()
    round_.hand_over()

    done = round_.verify(commit)

    assert done.returncode == 1
    assert "removed test files" in done.stderr


def test_a_symlink_is_refused(round_: _Round) -> None:
    (round_.src / "tests" / "unit" / "test_link.py").symlink_to("/etc/hosts")
    commit = round_.commit()
    round_.hand_over()

    done = round_.verify(commit)

    assert done.returncode == 1
    assert "symlink or a submodule" in done.stderr
    assert "tests/unit/test_link.py" in done.stderr


class TestTheScopeGuardReadsACommit:
    """assert_codex_scope.sh <base> <lane> <commit>: only BASE..commit counts,
    so the push job can guard a commit it never checks out."""

    def _guard(self, round_: _Round, commit: str) -> subprocess.CompletedProcess[str]:
        _git(round_.subject, "fetch", "-q", str(round_.src), "feat/x")
        return subprocess.run(
            [str(_SCOPE), round_.base, "tests", commit],
            cwd=round_.subject,
            env=_ENV,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_an_allowed_commit_passes_with_a_clean_tree(self, round_: _Round) -> None:
        round_.write("tests/unit/test_b.py")
        commit = round_.commit()

        done = self._guard(round_, commit)

        assert done.returncode == 0, done.stderr
        assert "1 changed file(s)" in done.stdout

    def test_the_working_tree_is_not_read(self, round_: _Round) -> None:
        round_.write("tests/unit/test_b.py")
        commit = round_.commit()
        (round_.subject / "stray.txt").write_text("x\n", encoding="utf-8")

        assert self._guard(round_, commit).returncode == 0

    def test_a_rewritten_test_is_reported_from_the_commit(self, round_: _Round) -> None:
        round_.write("tests/unit/test_a.py", "x = 2\n")
        commit = round_.commit()

        done = self._guard(round_, commit)

        assert done.returncode == 0, done.stderr
        assert "REWRITTEN TESTS" in done.stdout
        assert "tests/unit/test_a.py" in done.stdout
