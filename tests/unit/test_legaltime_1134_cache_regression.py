"""Title decisions must follow the pinned archive even when an index cache exists."""

import json
from pathlib import Path

from lovspor.legaltime.archive import INDEX_VERSION, collect
from tests.unit.test_legaltime_1134_amended_act_titles import (
    STRL,
    THREE,
    VOLD,
    _archive,
    _members,
    _retitling,
)

AMENDER = "lti/2017/nl-20170621-091.xml"
INTRO = "I lov 20. april 2001 nr. 13 om erstatning fra staten gjøres følgende endringer:"


def test_archive_change_invalidates_cached_retitle_flags(tmp_path: Path) -> None:
    path = tmp_path / "lovtidend.tar.bz2"
    _archive(path, _members(*THREE))
    first = collect(STRL, [path])
    assert {t.act: t.name for t in first.titles} == THREE

    _archive(path, {**_members(*THREE), AMENDER: _retitling(INTRO)})
    second = collect(STRL, [path])
    record = next(t for t in second.titles if t.act == VOLD)
    assert record.name is None
    assert record.refusal == f"a pinned amender changes the act's title: {AMENDER}"
    assert second.archives[0].sha256 != first.archives[0].sha256
    assert collect(STRL, [path]).titles == second.titles


def test_cached_index_without_retitle_flags_is_rebuilt(tmp_path: Path) -> None:
    path = _archive(
        tmp_path / "lovtidend.tar.bz2", {**_members(*THREE), AMENDER: _retitling(INTRO)}
    )
    expected = collect(STRL, [path])
    cache = tmp_path / f"{path.name}.{INDEX_VERSION}.json"
    data = json.loads(cache.read_text(encoding="utf-8"))
    for member in data["members"]:
        member.pop("retitles")
    cache.write_text(json.dumps(data), encoding="utf-8")

    rebuilt = collect(STRL, [path])
    assert rebuilt.titles == expected.titles
    record = next(t for t in rebuilt.titles if t.act == VOLD)
    assert record.refusal == f"a pinned amender changes the act's title: {AMENDER}"
    flags = {m["name"]: m["retitles"] for m in json.loads(cache.read_text())["members"]}
    assert flags[AMENDER] is True
