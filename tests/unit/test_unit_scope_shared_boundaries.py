"""Shared basename selection across directory and helper boundaries (#1187)."""

from pathlib import Path

from tests.unit.test_quality_unit_scope import _write, us


def test_shared_name_requires_a_whole_directory_segment(tmp_path: Path) -> None:
    files = {
        "README.md": "top",
        "docs/notes/README.md": "nested",
        "tests/unit/test_partial.py": 'PATH = "notebooks/README.md"\n',
        "tests/unit/test_exact.py": 'PATH = "archive/notes/README.md"\n',
    }
    _write(tmp_path, files)

    scope = us.compute_scope(tmp_path, ["docs/notes/README.md"])

    assert scope.full is None
    assert scope.tests == ("tests/unit/test_exact.py",)


def test_shared_name_in_helper_selects_its_importers_only(tmp_path: Path) -> None:
    files = {
        "README.md": "top",
        "docs/notes/README.md": "nested",
        "tests/unit/reader_helper.py": 'PATH = "docs/notes/README.md"\n',
        "tests/unit/test_reader.py": "from tests.unit.reader_helper import PATH\n",
        "tests/unit/test_fixture.py": 'NAME = "README.md"\n',
    }
    _write(tmp_path, files)

    scope = us.compute_scope(tmp_path, ["docs/notes/README.md"])

    assert scope.full is None
    assert scope.tests == ("tests/unit/test_reader.py",)
