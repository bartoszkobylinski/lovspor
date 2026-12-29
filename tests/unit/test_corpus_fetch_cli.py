"""The ``fetch-corpus`` command started alone, without the rest of the program.

Real git against a local origin: git's own ``url.<base>.insteadOf`` stands the
origin in for the published address, so the command runs with nothing replaced
inside it and no network.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from lovspor.corpus_fetch import LOVVERK_REPO_URL
from tests.unit.corpus_publication_support import Publisher, new_publisher
from tests.unit.publication_seal_support import git, requires_ssh_keygen

pytestmark = requires_ssh_keygen

_ALONE = (sys.executable, "-m", "lovspor.corpus_fetch_cli")


@pytest.fixture
def origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Publisher:
    """A corpus repository that answers for the published address."""
    publisher = new_publisher(tmp_path, monkeypatch)
    publisher.publish("first")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.file://{publisher.origin}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", LOVVERK_REPO_URL)
    return publisher


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*_ALONE, *args], env=dict(os.environ), capture_output=True, text=True, check=False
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


def test_a_missing_signers_file_fails_at_once_not_at_the_next_publication(
    origin: Publisher, tmp_path: Path
) -> None:
    dest = tmp_path / "lovverk"
    assert _run("--dest", str(dest)).returncode == 0

    unchanged = _run("--dest", str(dest), "--allowed-signers", str(tmp_path / "gone"))

    assert unchanged.returncode == 2
    assert unchanged.stdout == ""


def test_the_command_started_alone_never_loads_the_server() -> None:
    """The point of the separate module: the MCP server's and the site's imports
    cost ten times the refresh of an unchanged clone."""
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
