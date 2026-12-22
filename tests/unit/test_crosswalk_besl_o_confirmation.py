"""The second confirmation in the 2.0.0-rc build, and the offline Lagting import (ADR-0032).

Capture through the real code (HTTP mocked), import synthetic Lagting bodies
offline, build under 2.0.0-rc and check against the imported capture.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk.check import check, fully_reproduced
from lovspor.crosswalk.confirmation import attach_confirmations
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.lagting_import import import_lagting
from tests.unit.crosswalk_besl_o_support import mock_besl_o_scenario
from tests.unit.crosswalk_lagting_support import (
    agenda_url,
    dagsorden,
    item,
    lagting_dir,
    moter_url,
    scenario,
)
from tests.unit.crosswalk_rc2_support import besl_o_capture, rc2, with_lagting

FIRST, SECOND = "LOV-2002-06-07-18", "LOV-2006-05-19-16"


@pytest.mark.parametrize("count", [0, 2])
def test_attested_chain_without_exactly_one_innst_o_fails_with_typed_error(
    tmp_path: Path, count: int
) -> None:
    law = {
        "amending_lov_id": FIRST,
        "besl_o_discovery": {
            "decision": {"session_id": "2001-2002", "number": 45},
            "innst_o": [{"session_id": "2001-2002", "number": 30}] * count,
        },
        "chain": {"status": "attested", "sak_id": 23063},
    }
    with pytest.raises(CrosswalkError, match=f"{FIRST}: no single Innst. O. to confirm"):
        attach_confirmations(tmp_path, {"stortinget": []}, [law])
    assert "second_confirmation" not in law


@pytest.fixture
def base(tmp_path: Path, httpx_mock: HTTPXMock) -> Path:
    mock_besl_o_scenario(httpx_mock)
    return besl_o_capture(tmp_path)


def _records(cache: Path) -> dict[str, dict[str, Any]]:
    return {r["amending_lov_id"]: r for r in map(json.loads, rc2(cache).splitlines())}


def _outcome(record: dict[str, Any]) -> str:
    return str(record["second_confirmation"]["outcome"])


def _roles(record: dict[str, Any]) -> list[tuple[str, str]]:
    return sorted(
        (e["role"], e["upstream_id"])
        for e in record["evidence"]
        if e["role"] in ("decision_confirmation", "confirmation_session")
    )


def test_both_attested_chains_are_confirmed_twice(base: Path, tmp_path: Path) -> None:
    cache = with_lagting(tmp_path, base)
    records = _records(cache)
    assert [_outcome(records[law]) for law in (FIRST, SECOND)] == ["CONFIRMED_TWICE"] * 2
    assert _roles(records[FIRST]) == [
        ("confirmation_session", "moter/2001-2002"),
        ("decision_confirmation", "dagsorden/1002"),
    ]
    assert "reason" not in records[FIRST]["second_confirmation"]
    report = check(rc2(cache), cache=cache)
    assert report.passed, report.problems
    assert fully_reproduced(report)


def test_only_attested_besl_o_chains_have_a_second_confirmation(base: Path, tmp_path: Path) -> None:
    for record in _records(with_lagting(tmp_path, base)).values():
        has = "second_confirmation" in record
        assert has == (record["status"] == "attested")


def test_without_lagting_agendas_every_chain_is_unverifiable(base: Path) -> None:
    records = _records(base)
    assert [_outcome(records[law]) for law in (FIRST, SECOND)] == ["UNVERIFIABLE"] * 2
    assert _roles(records[FIRST]) == []
    assert "not all captured" in records[FIRST]["second_confirmation"]["reason"]


def _variant(change: dict[str, bytes | None]) -> dict[str, bytes]:
    bodies: dict[str, bytes | None] = {**scenario(), **change}
    return {url: body for url, body in bodies.items() if body is not None}


S1 = "2001-2002"
VARIANTS = {
    "an agenda missing": ({agenda_url(1002): None}, "UNVERIFIABLE"),
    "the session listing missing": ({moter_url(S1): None}, "UNVERIFIABLE"),
    "no item heads it": ({agenda_url(1002): dagsorden(1002, ("REFERAT", "", -1))}, "SINGLE_SOURCE"),
    "a jf. reference only": (
        {
            agenda_url(1002): dagsorden(
                1002, ("Besl.", f"(Besl. L. nr. 1 ({S1}), jf. Besl. O. nr. 45 ({S1}))", 23063)
            )
        },
        "SINGLE_SOURCE",
    ),
    "another sak": ({agenda_url(1002): dagsorden(1002, item(45, S1, 30, 23064))}, "CONFLICT"),
    "another Innst. O.": ({agenda_url(1002): dagsorden(1002, item(45, S1, 31, 23063))}, "CONFLICT"),
    "two Innst. O.": (
        {
            agenda_url(1002): dagsorden(
                1002,
                (
                    "Besl.",
                    f"(Besl. O. nr. 45 ({S1}), jf. Innst. O. nr. 30 ({S1}) "
                    f"og Innst. O. nr. 31 ({S1}))",
                    23063,
                ),
            )
        },
        "CONFLICT",
    ),
    "a second item with another sak": (
        {agenda_url(1002): dagsorden(1002, item(45, S1, 30, 23063), item(45, S1, 30, 99))},
        "CONFLICT",
    ),
    "a Storting meeting's agenda": (
        {
            agenda_url(1002): dagsorden(1002, ("REFERAT", "", -1)),
            agenda_url(1001): dagsorden(1001, item(45, S1, 30, 23063), ting="lagting"),
        },
        "SINGLE_SOURCE",
    ),
    "an item in another session's Lagting meeting": (
        {agenda_url(2002): dagsorden(2002, item(45, S1, 30, 23063))},
        "CONFLICT",
    ),
}


@pytest.mark.parametrize("case", sorted(VARIANTS))
def test_any_doubt_is_typed_and_never_chosen(base: Path, tmp_path: Path, case: str) -> None:
    change, outcome = VARIANTS[case]
    cache = with_lagting(tmp_path, base, _variant(change))
    records = _records(cache)
    assert _outcome(records[FIRST]) == outcome
    assert _outcome(records[SECOND]) == "CONFIRMED_TWICE"
    assert not any(role == "decision_confirmation" for role, _ in _roles(records[FIRST]))
    assert check(rc2(cache), cache=cache).passed


def test_the_import_copies_the_base_and_keeps_each_body_s_origin(
    base: Path, tmp_path: Path
) -> None:
    cache = with_lagting(tmp_path, base)
    manifest = json.loads((cache / "capture-manifest.json").read_bytes())
    imported = [e for e in manifest["stortinget"] if e["stage"] == "confirmation"]
    assert sorted(e["source_url"] for e in imported) == sorted(scenario())
    assert {e["retrieved_at"] for e in imported} == {"2026-12-21T22:14:38Z"}
    assert manifest["lagting_import"]["bodies"] == len(scenario())
    assert (base / "capture-manifest.json").read_bytes() != (
        cache / "capture-manifest.json"
    ).read_bytes()


def _lines(directory: Path) -> list[dict[str, Any]]:
    text = (directory / "capture-manifest.jsonl").read_text("utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _write(directory: Path, lines: list[dict[str, Any]]) -> None:
    text = "".join(json.dumps(line) + "\n" for line in lines)
    (directory / "capture-manifest.jsonl").write_text(text, "utf-8")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda lines: lines[0].update(sha256="0" * 64), "does not match its manifest line"),
        (lambda lines: lines[0].update(file="../x.xml"), "unsafe file"),
        (
            lambda lines: lines[0].update(url="https://data.stortinget.no/eksport/sak?sakid=1"),
            "not a Lagting",
        ),
        (lambda lines: lines.append(dict(lines[0])), "twice"),
        (lambda lines: lines[0].pop("retrieved_at"), "exactly"),
    ],
)
def test_the_import_refuses_anything_it_cannot_verify(
    base: Path, tmp_path: Path, change: Any, message: str
) -> None:
    lagting = lagting_dir(tmp_path / "lagting", scenario())
    lines = _lines(lagting)
    change(lines)
    _write(lagting, lines)
    with pytest.raises(CrosswalkError, match=message):
        import_lagting(base, lagting, tmp_path / "new")


def test_the_import_never_writes_into_a_used_directory(base: Path, tmp_path: Path) -> None:
    lagting = lagting_dir(tmp_path / "lagting", scenario())
    with pytest.raises(CrosswalkError, match="not empty"):
        import_lagting(base, lagting, base)
    twice = with_lagting(tmp_path, base)
    with pytest.raises(CrosswalkError, match="already holds Lagting"):
        import_lagting(twice, lagting, tmp_path / "again")
