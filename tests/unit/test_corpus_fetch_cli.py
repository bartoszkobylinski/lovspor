"""The ``fetch-corpus`` command started alone, the way the hosted server runs it.

Real git against a local origin: git's own ``url.<base>.insteadOf`` stands the
origin in for the published address, so the command runs with nothing replaced
inside it and no network.
"""

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lovspor.cli import app
from lovspor.corpus_fetch import LOVVERK_REPO_URL
from tests.unit.cli_output import said
from tests.unit.corpus_publication_support import Publisher, new_publisher
from tests.unit.publication_seal_support import git, requires_ssh_keygen

pytestmark = requires_ssh_keygen

_ALONE = (sys.executable, "-m", "lovspor.corpus_fetch_cli")
_UNIT = Path(__file__).resolve().parents[2] / "deploy/digitalocean/lovspor-fetch-corpus.service"


@pytest.fixture
def origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Publisher:
    """A corpus repository that answers for the published address."""
    publisher = new_publisher(tmp_path, monkeypatch)
    publisher.publish("first")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.file://{publisher.origin}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", LOVVERK_REPO_URL)
    return publisher


def _run(*args: str, command: tuple[str, ...] = _ALONE) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*command, *args], env=dict(os.environ), capture_output=True, text=True, check=False
    )


def test_the_command_started_alone_clones_updates_and_reports(
    origin: Publisher, tmp_path: Path
) -> None:
    dest = tmp_path / "lovverk"

    cloned = _run("--dest", str(dest), "--full-history")
    unchanged = _run("--dest", str(dest), "--full-history")
    head = origin.publish("second")
    updated = _run("--dest", str(dest), "--full-history")

    assert [run.stdout for run in (cloned, unchanged, updated)] == [
        f"Corpus {action} at {dest.resolve()}.\n" for action in ("cloned", "unchanged", "updated")
    ]
    assert git(dest, "rev-parse", "HEAD") == head


def test_the_refresh_unit_s_own_command_takes_a_sealed_revision_and_holds_an_unsealed_one(
    origin: Publisher, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unit's ``ExecStart=`` and environment, with only its two paths swapped
    for the test's: a typo in the unit fails here, not on the server."""
    text = _UNIT.read_text(encoding="utf-8")
    (line,) = re.findall(r"^ExecStart=(.*)$", text, re.M)
    python, *arguments = shlex.split(line)
    assert python == "/opt/lovspor/app/.venv/bin/python"
    assert arguments.count("/opt/lovspor/app/ops/publication-signers") == 1
    assert "Environment=LOVVERK_CORPUS_PATH=/opt/lovspor/.cache/lovverk\n" in text
    dest = tmp_path / "lovverk"
    monkeypatch.setenv("LOVVERK_CORPUS_PATH", str(dest))
    signers = str(origin.signer.signers)
    unit = (sys.executable, *(signers if "/" in part else part for part in arguments))

    first = _run(command=unit)
    head = origin.publish("second")
    sealed = _run(command=unit)
    origin.publish("third", sealed=False)
    unsealed = _run(command=unit)

    assert first.stdout == f"Corpus cloned at {dest.resolve()}.\n"
    assert sealed.stdout == f"Corpus updated at {dest.resolve()}.\n"
    assert unsealed.returncode == 1
    assert git(dest, "rev-parse", "HEAD") == head


def test_a_refusal_is_one_line_and_the_revision_stays(origin: Publisher, tmp_path: Path) -> None:
    dest = tmp_path / "lovverk"
    signers = ("--allowed-signers", str(origin.signer.signers))
    assert _run("--dest", str(dest), *signers).returncode == 0
    served = git(dest, "rev-parse", "HEAD")
    head = origin.publish("second", sealed=False)

    refused = _run("--dest", str(dest), *signers)

    assert (refused.returncode, refused.stdout) == (1, "")
    assert refused.stderr == f"error: no refs/tags/sync/* tag points at {head}\n"
    assert git(dest, "rev-parse", "HEAD") == served


def test_the_same_command_inside_the_whole_program_refuses_in_one_line_too(tmp_path: Path) -> None:
    (tmp_path / "somebody's.txt").touch()

    refused = CliRunner().invoke(app, ["fetch-corpus", "--dest", str(tmp_path)])

    reason = f"{tmp_path} exists and is not a lovverk clone; refusing to overwrite it."
    assert (refused.exit_code, refused.output) == (1, f"error: {reason}\n")


def test_a_missing_signers_file_fails_at_once_not_at_the_next_publication(
    origin: Publisher, tmp_path: Path
) -> None:
    dest = tmp_path / "lovverk"
    assert _run("--dest", str(dest)).returncode == 0

    unchanged = _run("--dest", str(dest), "--allowed-signers", str(tmp_path / "gone"))

    assert unchanged.returncode == 2
    assert unchanged.stdout == ""


def test_a_signers_directory_is_rejected_before_creating_a_clone(tmp_path: Path) -> None:
    dest = tmp_path / "lovverk"
    signers = tmp_path / "signers"
    signers.mkdir()

    result = CliRunner().invoke(
        app, ["fetch-corpus", "--dest", str(dest), "--allowed-signers", str(signers)]
    )

    assert result.exit_code == 2
    assert said("is a directory", result.output)
    assert not dest.exists()


def test_the_command_started_alone_never_loads_the_server() -> None:
    """The point of the separate module: the server runs this every hour, and
    the MCP server's and the site's imports cost ten times the check itself."""
    loaded = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, lovspor.corpus_fetch_cli; print('\\n'.join(sys.modules))",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()

    heavy = {"lovspor.cli", "lovspor.mcp", "lovspor.site.build", "mcp", "numpy", "openai", "httpx"}
    assert "lovspor.corpus_fetch" in loaded
    assert heavy.isdisjoint(loaded)
