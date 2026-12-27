"""Repositories the tests create start no background ``git maintenance`` (#1155)."""

import os
import subprocess
from pathlib import Path

import pytest

from tests.quiet_git import TEMPLATE_VARIABLE, template_env


def _git(
    cwd: Path, *argv: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
        cwd=cwd, env=env, capture_output=True, text=True, check=True,
    )  # fmt: skip


def _stripped_env() -> dict[str, str]:
    """What code under test hands Git: PATH and its own settings, nothing inherited."""
    return {"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def _spawns_maintenance(repo: Path, env: dict[str, str]) -> bool:
    traced = _git(repo, "commit", "-q", "--allow-empty", "-m", "x", env={**env, "GIT_TRACE": "1"})
    return "maintenance run --auto" in traced.stderr


def test_the_autouse_template_is_in_the_environment() -> None:
    assert Path(os.environ[TEMPLATE_VARIABLE], "config").is_file()
    assert Path(os.environ[TEMPLATE_VARIABLE], "hooks").is_dir()


@pytest.mark.parametrize("bare", [False, True])
def test_a_new_repository_carries_the_quiet_settings(tmp_path: Path, bare: bool) -> None:
    _git(tmp_path, "init", "-q", *(["--bare"] if bare else []), "repo")
    repo = tmp_path / "repo"

    def local(key: str) -> str:
        return _git(repo, "config", "--local", "--get", key).stdout.strip()

    assert local("maintenance.auto") == "false"
    assert local("gc.auto") == "0"
    assert local("receive.autogc") == "false"


def test_a_commit_by_code_with_its_own_environment_starts_no_maintenance(tmp_path: Path) -> None:
    """The repository's own config reaches Git run with nothing but PATH, as the
    production helpers run it; the environment variable alone would not."""
    _git(tmp_path, "init", "-q", "repo")

    assert not _spawns_maintenance(tmp_path / "repo", _stripped_env())


def test_without_the_template_a_commit_does_start_maintenance(tmp_path: Path) -> None:
    """The control: what every test repository did before #1155."""
    env = {k: v for k, v in os.environ.items() if k != TEMPLATE_VARIABLE}
    _git(tmp_path, "init", "-q", "repo", env=env)

    assert _spawns_maintenance(tmp_path / "repo", _stripped_env())


def test_a_clone_carries_the_quiet_settings(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q", "--bare", "origin")
    _git(tmp_path, "clone", "-q", str(tmp_path / "origin"), "work")

    assert (
        _git(tmp_path / "work", "config", "--local", "--get", "maintenance.auto").stdout.strip()
        == "false"
    )


def test_a_helper_that_builds_its_environment_from_nothing_can_carry_the_template() -> None:
    assert template_env() == {TEMPLATE_VARIABLE: os.environ[TEMPLATE_VARIABLE]}
