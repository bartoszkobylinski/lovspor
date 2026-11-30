"""The parse-diff audit lists exactly the operations whose reading changed."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from lovspor.legaltime.archive import ArchiveIndex, MemberRecord

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts/legal_time_parse_diff.py"
BARNEVERN = "lov/2021-06-18-97"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("legal_time_parse_diff", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _dump(operations: dict[str, dict], sha: str = "a" * 64) -> dict:
    member = {"sha256": "m", "acts": [BARNEVERN], "operations": operations}
    return {"archive": "x.tar.bz2", "archive_sha256": sha, "members": {"lti/x.xml": member}}


def test_diff_lists_changed_vanished_and_new_operations_only() -> None:
    same, old, new = {"kind": "repeal_section"}, {"kind": "unsupported"}, {"kind": "renumber"}
    before = _dump({"x#1": same, "x#2": old, "x#3": old})
    after = _dump({"x#1": same, "x#2": new, "x#4": new})
    report = _script().diff(before, after)
    assert report["members"] == 1
    assert report["operations_before"] == 3
    assert [(c["op"], c["before"], c["after"]) for c in report["changes"]] == [
        ("x#2", old, new),
        ("x#3", old, None),
        ("x#4", None, new),
    ]
    assert report["changed"] == 3
    assert report["changes"][0]["acts"] == [BARNEVERN]


def test_diff_refuses_dumps_of_different_archives_or_members() -> None:
    script = _script()
    with pytest.raises(SystemExit, match="different archives"):
        script.diff(_dump({}), _dump({}, "b" * 64))
    other = _dump({})
    other["members"] = {}
    with pytest.raises(SystemExit, match="different members"):
        script.diff(_dump({}), other)


def _member(name: str, refid: str, changes: tuple[str, ...]) -> MemberRecord:
    return MemberRecord(
        name=name, sha256="s", refid=refid, title="t", date_in_force="",
        published_at=None, changes_to_documents=changes,
    )  # fmt: skip


def test_amended_selects_laws_naming_an_audited_act_never_the_act_itself() -> None:
    index = ArchiveIndex(
        archive="x", sha256="s", index_version="1", skipped=(),
        members=(
            _member("a.xml", "lov/2024-06-25-53", (BARNEVERN, "lov/1999-01-01-1")),
            _member("b.xml", "forskrift/2024-06-25-1212", (BARNEVERN,)),
            _member("c.xml", BARNEVERN, (BARNEVERN,)),
            _member("d.xml", "lov/2024-01-01-1", ("lov/1999-01-01-1",)),
        ),
    )  # fmt: skip
    assert _script()._amended(index) == {"a.xml": [BARNEVERN]}


def test_main_without_a_known_command_prints_usage() -> None:
    assert _script().main([]) == 2
