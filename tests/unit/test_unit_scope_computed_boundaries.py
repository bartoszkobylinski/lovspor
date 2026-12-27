"""Selection boundaries for filenames assembled by unit readers (#1188)."""

from pathlib import Path

import pytest

from tests.unit.test_quality_unit_scope import _write, us


@pytest.mark.parametrize(("count", "selected"), [(9, True), (10, False)])
def test_generic_glob_requires_directory_named_by_fewer_than_ten_modules(
    tmp_path: Path, count: int, selected: bool
) -> None:
    files = {
        f"tests/unit/test_reader_{i}.py": 'ROOT = "unusual-dir"\nPATTERN = "*.toml"\n'
        for i in range(count)
    }
    _write(tmp_path, files)

    scope = us.compute_scope(tmp_path, ["unusual-dir/entry.toml"])

    assert scope.full is None
    assert set(scope.tests) == (set(files) if selected else set())


@pytest.mark.parametrize(("stem", "selected"), [("abcde", False), ("abcdef", True)])
def test_specificity_counts_stem_literals_without_extension(
    tmp_path: Path, stem: str, selected: bool
) -> None:
    test = "tests/unit/test_reader.py"
    _write(tmp_path, {test: f'PATTERN = "{stem}*.toml"\n'})

    scope = us.compute_scope(tmp_path, [f"other/{stem}123.toml"])

    assert scope.full is None
    assert set(scope.tests) == ({test} if selected else set())


def test_computed_name_in_helper_reaches_transitive_importers_only(tmp_path: Path) -> None:
    files = {
        "tests/unit/data_helper.py": 'PREFIX = "report-2026"\nNAME = f"{PREFIX}.csv"\n',
        "tests/unit/intermediate.py": "from tests.unit.data_helper import NAME\n",
        "tests/unit/test_reader.py": "from tests.unit.intermediate import NAME\n",
        "tests/unit/test_unrelated.py": "VALUE = 1\n",
    }
    _write(tmp_path, files)

    scope = us.compute_scope(tmp_path, ["docs/report-2026.csv"])

    assert scope.full is None
    assert scope.tests == ("tests/unit/test_reader.py",)
