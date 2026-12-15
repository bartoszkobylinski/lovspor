"""An ordinary publication fails closed without the probe credential (#1262).

Run outside the unit, ``publish-release.sh --ref`` had no
``CREDENTIALS_DIRECTORY``: the build succeeded, ~40 minutes later, with three
hosted facts ``unobserved, probe_credential_missing``, and the release went live
(droplet, 2026-12-10). The wrapper now refuses before it reads what is live or
builds anything; a degraded release needs ``--allow-degraded``, the owner's
decision spelled out on the command line, never inherited from the environment.

The wrapper's own functions and dispatcher run under bash with every worker
replaced by a recorder, so nothing builds, reloads or touches a droplet.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "digitalocean" / "publish-release.sh"


def _code() -> str:
    text = _SCRIPT.read_text(encoding="utf-8")
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def _function(code: str, name: str) -> str:
    start = code.index(f"{name}() {{")
    end = code.index("\n}\n", start)
    return code[start : end + 2]


def _dispatcher(code: str) -> str:
    match = re.search(r'^case "\$\{1:-\}" in\n.*?^esac$', code, re.DOTALL | re.MULTILINE)
    assert match is not None
    return match.group(0)


_RECORDERS = """
log() { printf 'log: %s\\n' "$*"; }
die() { printf 'die: %s\\n' "$*" >&2; exit 1; }
install() { :; }
control() {
	printf 'control %s\\n' "$*" >&2
	[ "$1" != observed ] || [ -z "${DEGRADED_BUILD:-}" ] || return "$DEGRADED_BUILD"
	[ "$1" != live ] || echo LIVE
}
build_as_build_user() { printf 'build %s\\n' "$*" >&2; echo "${BUILD_ID:-BUILT}"; }
"""


def _run(
    tmp_path: Path, *argv: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    code = _code()
    assignment = re.search(r"^DEGRADED_AUTHORIZED=no$", code, re.MULTILINE)
    assert assignment is not None, "the wrapper no longer resets the authorization"
    corpus = tmp_path / "corpus"
    (corpus / ".git").mkdir(parents=True, exist_ok=True)
    script = "\n".join(
        (
            "set -euo pipefail",
            _RECORDERS,
            "LOVSPOR=/bin/sh",
            f"CORPUS={corpus}",
            "LOVSPOR_RELEASES_ROOT=/nonexistent",
            "BUILD_USER=lovspor",
            assignment.group(0),
            _function(code, "require_probe_credential"),
            _function(code, "require_observed"),
            _function(code, "publish"),
            _function(code, "migrate"),
            _dispatcher(code),
        )
    )
    return subprocess.run(
        ["bash", "-c", script, "publish-release.sh", *argv],
        check=False,
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"], **(env or {})},
    )


def _credentials(tmp_path: Path, token: str = "lsp_test\n") -> dict[str, str]:  # noqa: S107 — a fixture, not a secret
    directory = tmp_path / "credentials"
    directory.mkdir()
    (directory / "site-probe").write_text(token, encoding="utf-8")
    return {"CREDENTIALS_DIRECTORY": str(directory)}


class TestRefusedBeforeTheBuild:
    @pytest.mark.parametrize("argv", [(), ("--ref", "abc1234")], ids=["head", "ref"])
    def test_no_credentials_directory_refuses_and_touches_nothing(
        self, tmp_path: Path, argv: tuple[str, ...]
    ) -> None:
        result = _run(tmp_path, *argv)

        assert result.returncode == 1
        assert "no probe credential" in result.stderr
        assert "refusing before the build" in result.stderr
        assert "control " not in result.stderr and "build " not in result.stderr

    def test_a_directory_without_the_credential_file_refuses(self, tmp_path: Path) -> None:
        empty = tmp_path / "credentials"
        empty.mkdir()

        result = _run(tmp_path, "--ref", "abc1234", env={"CREDENTIALS_DIRECTORY": str(empty)})

        assert result.returncode == 1 and "no probe credential" in result.stderr
        assert "control " not in result.stderr

    def test_an_empty_credential_file_refuses(self, tmp_path: Path) -> None:
        result = _run(tmp_path, env=_credentials(tmp_path, token=""))

        assert result.returncode == 1 and "no probe credential" in result.stderr

    def test_the_refusal_names_the_supported_ways_forward(self, tmp_path: Path) -> None:
        result = _run(tmp_path)

        assert "systemctl start lovspor-publish" in result.stderr
        assert "sudo env CREDENTIALS_DIRECTORY=/etc/lovspor/credentials" in result.stderr
        assert "--allow-degraded only on the owner's decision" in result.stderr

    def test_an_inherited_authorization_is_not_an_authorization(self, tmp_path: Path) -> None:
        result = _run(tmp_path, env={"DEGRADED_AUTHORIZED": "owner"})

        assert result.returncode == 1 and "no probe credential" in result.stderr
        assert "control " not in result.stderr


class TestProceeds:
    def test_with_the_credential_the_publication_runs_in_the_adr_order(
        self, tmp_path: Path
    ) -> None:
        result = _run(tmp_path, "--ref", "abc1234", env=_credentials(tmp_path))

        assert result.returncode == 0, result.stderr
        calls = re.findall(r"^control (\w+)", result.stderr, re.MULTILINE)
        assert calls == ["live", "observed", "commit", "prune", "live"]
        assert "control observed BUILT" in result.stderr
        assert "build abc1234 LIVE" in result.stderr
        assert "WARNING" not in result.stdout

    @pytest.mark.parametrize(
        ("argv", "ref"),
        [(("--allow-degraded",), "HEAD"), (("--allow-degraded", "--ref", "abc1234"), "abc1234")],
        ids=["head", "ref"],
    )
    def test_the_owners_explicit_decision_publishes_degraded_with_a_warning(
        self, tmp_path: Path, argv: tuple[str, ...], ref: str
    ) -> None:
        result = _run(tmp_path, *argv)

        assert result.returncode == 0, result.stderr
        assert "WARNING: no probe credential; --allow-degraded" in result.stdout
        assert f"build {ref} LIVE" in result.stderr

    def test_allow_degraded_with_a_credential_publishes_without_the_warning(
        self, tmp_path: Path
    ) -> None:
        result = _run(tmp_path, "--allow-degraded", env=_credentials(tmp_path))

        assert result.returncode == 0, result.stderr
        assert "WARNING" not in result.stdout


class TestTheDispatcher:
    @pytest.mark.parametrize(
        "argv",
        [
            ("--allow-degraded", "--rollback"),
            ("--allow-degraded", "--prune"),
            ("--allow-degraded", "--migrate", "--now"),
            ("--allow-degraded", "--migrate", "--ref"),
            ("--allow-degraded", "--ref"),
        ],
    )
    def test_allow_degraded_applies_to_a_publication_and_nothing_else(
        self, tmp_path: Path, argv: tuple[str, ...]
    ) -> None:
        result = _run(tmp_path, *argv)

        assert result.returncode == 1
        assert "control " not in result.stderr and "build " not in result.stderr

    def test_the_rollback_and_prune_need_no_credential(self, tmp_path: Path) -> None:
        """They build nothing, so nothing is observed; refusing them would block recovery."""
        assert _run(tmp_path, "--rollback").stderr == "control rollback\ncontrol prune\n"
        assert _run(tmp_path, "--prune").stderr == "control prune\n"

    def test_the_usage_line_names_the_degraded_entry_point(self) -> None:
        text = _SCRIPT.read_text(encoding="utf-8")
        header = text[: text.index("set -euo pipefail")]

        assert "publish-release.sh --allow-degraded [--ref <sha>]" in header
        assert "publish-release.sh --allow-degraded --migrate [--ref <sha>]" in header
        assert "--allow-degraded [--migrate] [--ref <commit>]" in _dispatcher(_code())


class TestADegradedBuild:
    """A credential that was present but expired or rejected, or an unreachable host:
    the build succeeds and only the release's own facts show it is degraded."""

    def test_is_not_committed_and_the_live_release_stays(self, tmp_path: Path) -> None:
        env = {**_credentials(tmp_path), "DEGRADED_BUILD": "1"}

        result = _run(tmp_path, "--ref", "abc1234", env=env)

        assert result.returncode == 1
        assert "release BUILT is degraded" in result.stderr
        assert "not committed, the live release is unchanged" in result.stderr
        calls = re.findall(r"^control (\w+)", result.stderr, re.MULTILINE)
        assert calls == ["live", "observed"]

    def test_goes_live_only_on_the_owners_explicit_decision(self, tmp_path: Path) -> None:
        env = {**_credentials(tmp_path), "DEGRADED_BUILD": "1"}

        result = _run(tmp_path, "--allow-degraded", "--ref", "abc1234", env=env)

        assert result.returncode == 0, result.stderr
        assert "WARNING: release BUILT is degraded; --allow-degraded" in result.stdout
        calls = re.findall(r"^control (\w+)", result.stderr, re.MULTILINE)
        assert calls == ["live", "observed", "commit", "prune", "live"]

    def test_an_inherited_authorization_does_not_commit_it(self, tmp_path: Path) -> None:
        env = {**_credentials(tmp_path), "DEGRADED_BUILD": "1", "DEGRADED_AUTHORIZED": "owner"}

        result = _run(tmp_path, env=env)

        assert result.returncode == 1
        assert "control commit" not in result.stderr

    def test_a_check_that_did_not_run_is_never_taken_for_degraded(self, tmp_path: Path) -> None:
        """Exit 1 is the command's verdict; a crash or a usage error stops the run,
        --allow-degraded or not."""
        env = {**_credentials(tmp_path), "DEGRADED_BUILD": "2"}

        result = _run(tmp_path, "--allow-degraded", env=env)

        assert result.returncode == 1
        assert "release observed exited 2" in result.stderr
        assert "control commit" not in result.stderr

    def test_the_live_release_built_again_is_not_judged(self, tmp_path: Path) -> None:
        """The build hands back the live id: the commit is a no-op, nothing is published."""
        env = {**_credentials(tmp_path), "DEGRADED_BUILD": "1", "BUILD_ID": "LIVE"}

        result = _run(tmp_path, env=env)

        assert result.returncode == 0, result.stderr
        calls = re.findall(r"^control (\w+)", result.stderr, re.MULTILINE)
        assert calls == ["live", "commit", "prune", "live"]


class TestTheMigration:
    """The first envelope passes the same two gates (#1262 finalization)."""

    def test_without_the_credential_it_is_refused_before_the_build(self, tmp_path: Path) -> None:
        result = _run(tmp_path, "--migrate")

        assert result.returncode == 1 and "no probe credential" in result.stderr
        assert "build " not in result.stderr and "control " not in result.stderr

    def test_with_the_credential_it_builds_checks_and_cuts_over(self, tmp_path: Path) -> None:
        result = _run(tmp_path, "--migrate", "--ref", "abc1234", env=_credentials(tmp_path))

        assert result.returncode == 0, result.stderr
        assert "build abc1234 none" in result.stderr
        calls = re.findall(r"^control (\w+)", result.stderr, re.MULTILINE)
        assert calls == ["observed", "migrate"]
        assert "WARNING" not in result.stdout

    def test_a_degraded_first_envelope_is_not_cut_over(self, tmp_path: Path) -> None:
        env = {**_credentials(tmp_path), "DEGRADED_BUILD": "1"}

        result = _run(tmp_path, "--migrate", env=env)

        assert result.returncode == 1
        assert "release BUILT is degraded" in result.stderr
        assert "control migrate" not in result.stderr

    @pytest.mark.parametrize(
        ("argv", "ref"),
        [
            (("--allow-degraded", "--migrate"), "HEAD"),
            (("--allow-degraded", "--migrate", "--ref", "abc1234"), "abc1234"),
        ],
        ids=["head", "ref"],
    )
    def test_the_owners_explicit_decision_migrates_degraded_with_a_warning(
        self, tmp_path: Path, argv: tuple[str, ...], ref: str
    ) -> None:
        result = _run(tmp_path, *argv, env={"DEGRADED_BUILD": "1"})

        assert result.returncode == 0, result.stderr
        assert "WARNING: no probe credential; --allow-degraded" in result.stdout
        assert "WARNING: release BUILT is degraded; --allow-degraded" in result.stdout
        assert f"build {ref} none" in result.stderr
        assert "control migrate BUILT" in result.stderr

    def test_an_inherited_authorization_does_not_migrate(self, tmp_path: Path) -> None:
        result = _run(tmp_path, "--migrate", env={"DEGRADED_AUTHORIZED": "owner"})

        assert result.returncode == 1
        assert "control migrate" not in result.stderr
