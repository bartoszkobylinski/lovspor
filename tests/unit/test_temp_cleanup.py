"""Tests leave nothing behind on the machine that runs them (2026-12-06).

On the dev Mac, pytest's default retention (every test's tmp_path from the last 3
sessions) grew pytest-of-<user> to 6 GB across parallel sessions, and one test
helper made a fresh ``tempfile.mkdtemp()`` on every run and never removed it.
"""

import ast
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.structural

ROOT = Path(__file__).resolve().parents[2]
_CREATORS = {"mkdtemp", "mkstemp"}


def test_pytest_keeps_only_failed_tests_temporary_directories() -> None:
    options = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pytest_options = options["tool"]["pytest"]["ini_options"]

    assert pytest_options["tmp_path_retention_policy"] == "failed"
    assert pytest_options["tmp_path_retention_count"] <= 1


def _unplaced_temp_calls(path: Path) -> list[str]:
    """``tempfile.mkdtemp()``/``mkstemp()`` without ``dir=``: a directory no fixture removes."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr in _CREATORS and not any(k.arg == "dir" for k in node.keywords):
            found.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    return found


def test_no_test_creates_a_temporary_path_outside_its_own_tmp_path() -> None:
    """Use ``tmp_path``/``tmp_path_factory``; pytest removes those. A bare ``mkdtemp()``
    lands in the system temp directory and stays there after every run."""
    offenders = [
        hit for path in sorted((ROOT / "tests").rglob("*.py")) for hit in _unplaced_temp_calls(path)
    ]

    assert offenders == []
