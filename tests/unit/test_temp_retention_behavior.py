"""Exercise the repository's pytest temporary-directory retention policy."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_failed_temp_paths_are_retained_only_for_the_latest_session(tmp_path: Path) -> None:
    temp_root = tmp_path / "temp-root"
    temp_root.mkdir()
    test_file = tmp_path / "test_sample.py"
    test_file.write_text(
        "def test_pass(tmp_path):\n"
        "    (tmp_path / 'passed-marker').write_text('passed')\n"
        "\n"
        "def test_fail(tmp_path):\n"
        "    (tmp_path / 'failed-marker').write_text('failed')\n"
        "    assert False\n",
        encoding="utf-8",
    )
    env = os.environ | {
        "TMPDIR": str(temp_root),
        "TEMP": str(temp_root),
        "TMP": str(temp_root),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_ADDOPTS": "",
    }
    command = [sys.executable, "-m", "pytest", "-c", str(ROOT / "pyproject.toml"), str(test_file)]

    first = subprocess.run(
        command, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )
    assert first.returncode == 1, first.stdout + first.stderr
    assert not list(temp_root.rglob("passed-marker"))
    first_failed = list(temp_root.rglob("failed-marker"))
    assert len(first_failed) == 1
    assert first_failed[0].read_text(encoding="utf-8") == "failed"

    second = subprocess.run(
        command, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )
    assert second.returncode == 1, second.stdout + second.stderr
    assert not list(temp_root.rglob("passed-marker"))
    second_failed = list(temp_root.rglob("failed-marker"))
    assert len(second_failed) == 1
    assert second_failed[0] != first_failed[0]
    assert second_failed[0].read_text(encoding="utf-8") == "failed"
