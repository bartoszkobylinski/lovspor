"""Shared pytest fixtures."""

import os
from pathlib import Path

import pytest

from lovspor.exclusive_workload import ENV_LOCK_PATH
from lovspor.ssh_signature import clear_verify_cache
from tests.quiet_git import TEMPLATE_VARIABLE, build_template
from tests.scope_order import pytest_collection_modifyitems

__all__ = ["pytest_collection_modifyitems"]

# Repo-targeting variables git exports to hook subprocesses. Anything spawned
# with these inherited operates on the EXPORTING repo, not on the cwd repo.
_GIT_REPO_ENV_VARS = (
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
)


@pytest.fixture(autouse=True)
def _hermetic_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Strip repo-targeting ``GIT_*`` vars inherited from a parent git process.

    When the suite runs inside a pre-commit hook of a linked worktree, git
    exports an absolute ``GIT_DIR``/``GIT_INDEX_FILE``; every test-spawned
    ``git init``/``git commit`` in a tmpdir then silently targets the real
    repo's index — failing the test AND staging destructive changes in the
    developer's worktree. In a primary checkout the leak is masked only by
    accident: the exported ``GIT_INDEX_FILE`` is the relative ``.git/index``,
    which happens to resolve inside the tmpdir's own ``.git``.
    """
    for name in _GIT_REPO_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _hermetic_mutation_lane_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Strip the nightly mutation lane's ``MUTMUT_PR_*`` inputs (#1221).

    mutmut's stats pass runs this suite inside the nightly step, whose
    environment sets them for scripts/mutmut-pr.sh. Inherited by a test's own
    run of that script, the re-measure file added the claimed functions to its
    run arguments, failed the stats pass and ended the night as tool_failure.
    A test that needs one sets it itself.
    """
    for name in [name for name in os.environ if name.startswith("MUTMUT_PR_")]:
        monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def _hermetic_exclusive_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the host-level workload lock at the test's own tmpdir.

    The default lives under the developer's ``~/.local/state``; a suite
    sharing it with a live benchmark or sweep would either refuse (a test
    failing for a reason outside the test) or, worse, hold the real lock
    against the real workload for the length of a test.
    """
    monkeypatch.setenv(ENV_LOCK_PATH, str(tmp_path / "exclusive-workload.lock"))


@pytest.fixture(autouse=True)
def _fresh_signature_answers() -> None:
    """Each test starts with no remembered ``ssh-keygen -Y verify`` answer (D7).

    A test that stands in for the OpenSSH process (unavailable, refusing) must
    meet that stand-in, not an answer another test's real keys left behind.
    """
    clear_verify_cache()


@pytest.fixture(scope="session")
def _quiet_git_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_template(tmp_path_factory.mktemp("git-template"))


@pytest.fixture(autouse=True)
def _quiet_git_maintenance(_quiet_git_template: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every repository a test creates turns off background ``git maintenance`` (#1155).

    See tests/quiet_git.py: the setting lives in each new repository's own config,
    copied from this template, so it holds for Git run by the code under test too.
    """
    monkeypatch.setenv(TEMPLATE_VARIABLE, str(_quiet_git_template))
