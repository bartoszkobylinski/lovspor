"""Repositories the tests create get no background ``git maintenance`` (#1155).

``git commit``, ``fetch`` and ``receive-pack`` start ``git maintenance run --auto``.
On the hosted runners it is **detached**: Git 2.56.1 on ubuntu-latest traces
``git maintenance run --auto --quiet --detach``, and ``objects/maintenance.lock``
was still there right after 284 of 300 commits returned (run 47674943335). The Git
2.45 on the dev Mac runs it in the foreground, which is why only CI saw the race. A test that
snapshots or copies ``.git`` right after a commit then races a process it never
started: a ``maintenance.lock`` in the snapshot, ``shutil.Error`` from a lock that
vanished mid-copy, or an ``objects/`` listing that changes under an operation that
writes nothing (#1155; fast-ci on d4bc16fb, b08ea657, c927c767, 7bf1ff39, b7331cf0).

The repository's own configuration is the only place every Git call reads. Code
under test runs Git with an environment of its own (``git_read.git_environment``
passes only ``PATH``, with ``GIT_CONFIG_GLOBAL`` at ``/dev/null``), so an environment
variable or a global config would not reach it. ``git init`` and ``git clone`` copy
``config`` from the template directory into the new repository, so every repository a
test creates under ``GIT_TEMPLATE_DIR`` carries the settings below, whoever later runs
Git in it.
"""

import os
import shutil
import subprocess
from pathlib import Path

QUIET_CONFIG = "[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n[receive]\n\tautogc = false\n"
TEMPLATE_VARIABLE = "GIT_TEMPLATE_DIR"


def build_template(root: Path) -> Path:
    """Git's default template (hooks, info, description) plus :data:`QUIET_CONFIG`."""
    probe = root / "probe"
    env = {key: value for key, value in os.environ.items() if key != TEMPLATE_VARIABLE}
    subprocess.run(["git", "init", "-q", str(probe)], env=env, check=True, capture_output=True)
    template = root / "template"
    template.mkdir()
    for name in ("hooks", "info", "description"):
        source = probe / ".git" / name
        if source.is_dir():
            shutil.copytree(source, template / name)
        elif source.is_file():
            shutil.copy2(source, template / name)
    (template / "hooks").mkdir(exist_ok=True)
    (template / "info").mkdir(exist_ok=True)
    (template / "config").write_text(QUIET_CONFIG, encoding="utf-8")
    shutil.rmtree(probe)
    return template


def template_env() -> dict[str, str]:
    """The template variable, for a helper that builds Git's environment from nothing."""
    value = os.environ.get(TEMPLATE_VARIABLE)
    return {TEMPLATE_VARIABLE: value} if value else {}
