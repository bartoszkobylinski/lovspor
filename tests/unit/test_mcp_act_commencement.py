"""What the source says about the start of an act, in every answer about an act.

The calls go through the built server, the way a client reaches it. The acts are the
invented ones of ``local_dataset_fixtures``; their manifest gets words that stand in real
headers. The day is set by hand, because an answer has to change when the day comes,
without a sync.
"""

import json
import os
import subprocess
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from lovspor import mcp, mcp_local
from lovspor.mcp import build_server
from tests.unit.commencement_support import ABOUT, tell
from tests.unit.local_dataset_fixtures import (
    LOCAL_SLUG,
    add_local_dataset,
    build_central,
    wire,
)
from tests.unit.test_mcp import _FakeEmbedder, _record, _seed_corpus, _write_embedding_file
from tests.unit.test_mcp_existing_calls import EXISTING_CALLS

NEW_YEARS_EVE = date(2026, 12, 31)
NEW_YEARS_DAY = date(2027, 1, 1)
WORDS = {
    "proveloven": "Kongen bestemmer",
    "ordensloven": "2026-07-01, 2027-01-01",
    "proveforskriften": "Budsjettåret 2026",
}
PROVELOVEN = {
    "about": ABOUT,
    "source_text": "Kongen bestemmer",
    "commencement_status": "not_in_effect",
    "status_reason": ["left_open_by_source"],
    "dates": [],
    "evaluation_date": "2026-12-31",
}
NEW_KEYS = {"act_commencement", "commencement_status", "commencement_about"}

SetDay = Callable[[date], None]


@pytest.fixture
def set_day(monkeypatch: pytest.MonkeyPatch) -> SetDay:
    def to(day: date) -> None:
        monkeypatch.setattr(mcp_local, "evaluation_date_today", lambda: day)

    to(NEW_YEARS_EVE)
    return to


@pytest.fixture
def corpus(tmp_path: Path, set_day: SetDay) -> Path:
    root = tmp_path / "corpus"
    build_central(root)
    tell(root, WORDS)
    return root


def _answer(root: Path, name: str, **arguments: Any) -> Any:
    """The structured answer; a list and a text come wrapped in ``result``."""
    answer = wire(build_server(root), name, arguments)
    assert "error" not in answer, answer
    structured = answer["structured"]
    return structured["result"] if set(structured) == {"result"} else structured


def _statuses(hits: list[dict[str, Any]]) -> dict[str, str]:
    return {hit["slug"]: hit["commencement_status"] for hit in hits}


# --- one act ---


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("get_section", {"slug": "proveloven", "section_id": "1"}),
        ("verify_quote", {"slug": "proveloven", "section_id": "1", "quote": "ordnet måte"}),
        ("verify_quote", {"slug": "proveloven", "section_id": "1", "quote": "står ikke der"}),
        ("verify_quote", {"slug": "proveloven", "section_id": "99", "quote": "ordnet måte"}),
        ("validate_citation", {"citation": "proveloven § 1"}),
        ("validate_citation", {"citation": "proveloven § 99"}),
        ("validate_citation", {"citation": "proveloven"}),
    ],
)
def test_an_answer_about_an_act_carries_the_whole_object(
    corpus: Path, name: str, arguments: dict[str, Any]
) -> None:
    assert _answer(corpus, name, **arguments)["act_commencement"] == PROVELOVEN


def test_an_act_that_has_started_says_so_as_well(corpus: Path, set_day: SetDay) -> None:
    set_day(NEW_YEARS_DAY)

    section = _answer(corpus, "get_section", slug="ordensloven", section_id="1")

    assert section["act_commencement"] == {
        "about": ABOUT,
        "source_text": "2026-07-01, 2027-01-01",
        "commencement_status": "in_effect",
        "status_reason": None,
        "dates": ["2026-07-01", "2027-01-01"],
        "evaluation_date": "2027-01-01",
    }


def test_a_source_that_says_nothing_is_told_apart_from_an_older_manifest(corpus: Path) -> None:
    tell(corpus, {"proveloven": ""})

    silent = _answer(corpus, "get_section", slug="proveloven", section_id="1")
    unknown = _answer(corpus, "get_section", slug="ordensloven", section_id="1")

    assert silent["act_commencement"] == {
        "about": ABOUT,
        "source_text": "",
        "commencement_status": "indeterminate",
        "status_reason": ["not_recorded"],
        "dates": [],
        "evaluation_date": "2026-12-31",
    }
    assert "act_commencement" not in unknown


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("validate_citation", {"citation": "§ 1"}),
        ("validate_citation", {"citation": "proveloven §§ 1-2"}),
        ("verify_quote", {"slug": "finnesikke", "section_id": "1", "quote": "ordnet måte"}),
    ],
)
def test_an_answer_that_leads_to_no_act_says_nothing_about_a_start(
    corpus: Path, name: str, arguments: dict[str, Any]
) -> None:
    assert "act_commencement" not in _answer(corpus, name, **arguments)


@pytest.mark.parametrize("section_id", ["1", "99"])
def test_an_act_named_by_its_short_name_is_the_same_act(
    tmp_path: Path, set_day: SetDay, section_id: str
) -> None:
    """Also when the quote was not found: that answer repeats the name it was asked with."""
    body = "## § 1. Formål\n\nLoven gjelder.\n"
    records = {"nl-1": _record(slug="proveloven-prl", title="Prøveloven")}
    _seed_corpus(tmp_path, records, body_for={"proveloven-prl": body})
    tell(tmp_path, {"proveloven-prl": "Kongen bestemmer"})

    verdict = _answer(
        tmp_path, "verify_quote", slug="proveloven", section_id=section_id, quote="Loven gjelder."
    )

    assert verdict["verified"] is (section_id == "1")
    assert verdict["act_commencement"] == PROVELOVEN


def test_a_slug_that_two_acts_claim_says_nothing_about_a_start(
    tmp_path: Path, set_day: SetDay
) -> None:
    lov = _record(slug="proveloven", title="Prøveloven")
    forskrift = _record(
        slug="proveloven", title="Prøveloven", source_dataset="gjeldende-sentrale-forskrifter"
    )
    _seed_corpus(tmp_path, {"nl-1": lov, "sf-1": forskrift})
    tell(tmp_path, {"proveloven": "Kongen bestemmer"})

    verdict = _answer(
        tmp_path, "verify_quote", slug="proveloven", section_id="1", quote="Loven gjelder."
    )
    hits = _answer(tmp_path, "search_laws", query="proveloven")

    assert verdict["verified"] is False
    assert "act_commencement" not in verdict
    assert [hit["commencement_status"] for hit in hits] == ["not_in_effect"] * 2


# --- a whole act ---


def test_a_whole_act_opens_with_the_words_of_the_source(corpus: Path) -> None:
    published = (corpus / "lover" / "proveloven.md").read_text(encoding="utf-8")
    title = "# Lov om prøver (prøveloven)\n"
    before, after = published.split(title)

    assert _answer(corpus, "get_law", slug="proveloven") == (
        f"{before}"
        "> **Commencement notice (evaluated 2026-12-31): the start that the source states has "
        "not been reached.** The source says («I kraft fra»): «Kongen bestemmer». Status: "
        "`not_in_effect` (`left_open_by_source`). The status is about the start of the act as a "
        "whole. It does not say whether a single provision has started, whether the act or a "
        "provision has been repealed or is valid, or whether the act applies to a case.\n\n"
        f"{title}{after}"
    )


def test_a_whole_act_is_served_as_published_from_the_day_it_starts(
    corpus: Path, set_day: SetDay
) -> None:
    published = (corpus / "lover" / "ordensloven.md").read_text(encoding="utf-8")

    assert "`partly_in_effect` (`date_ahead`)" in _answer(corpus, "get_law", slug="ordensloven")
    set_day(NEW_YEARS_DAY)
    assert _answer(corpus, "get_law", slug="ordensloven") == published


def test_the_two_notices_of_a_whole_act_stand_apart(tmp_path: Path, set_day: SetDay) -> None:
    """The new notice is not read as an amendment note, and the note keeps its own notice."""
    note = "> Endra ved lov [19 juni 2026 nr. 48](lov/2026-06-19-48) (i kraft 1 jan 2027).\n"
    body = f"# Prøveloven\n\n## § 1. Formål\n\nLoven gjelder.\n\n{note}"
    records = {"nl-1": _record(slug="proveloven", title="Prøveloven")}
    _seed_corpus(tmp_path, records, body_for={"proveloven": body})
    alone = _answer(tmp_path, "get_law", slug="proveloven")
    tell(tmp_path, {"proveloven": "Kongen bestemmer"})

    both = _answer(tmp_path, "get_law", slug="proveloven")

    before, notice, after = both.partition("> **Commencement notice")
    assert notice
    assert "**Temporal notice" in alone
    assert before + after.partition("\n\n")[2] == alone


# --- hits ---


@pytest.mark.parametrize(
    ("name", "arguments"),
    [("search_laws", {"query": "pr"}), ("search_body", {"query": "prøve"})],
)
def test_a_hit_says_it_in_one_word(corpus: Path, name: str, arguments: dict[str, Any]) -> None:
    hits = _answer(corpus, name, **arguments)

    assert _statuses(hits) == {"proveloven": "not_in_effect", "proveforskriften": "indeterminate"}
    assert all("act_commencement" not in hit for hit in hits)


def test_the_newest_changes_say_it_and_follow_the_day(corpus: Path, set_day: SetDay) -> None:
    on_new_years_eve = _statuses(_answer(corpus, "list_recent_changes"))
    set_day(NEW_YEARS_DAY)
    on_new_years_day = _statuses(_answer(corpus, "list_recent_changes"))

    assert on_new_years_eve == {
        "proveloven": "not_in_effect",
        "ordensloven": "partly_in_effect",
        "proveforskriften": "indeterminate",
    }
    assert on_new_years_day == {**on_new_years_eve, "ordensloven": "in_effect"}


def test_a_semantic_hit_says_it_too(
    tmp_path: Path, set_day: SetDay, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = "## § 1. Formål\n\nLoven gjelder.\n"
    records = {
        "nl-1": _record(slug="proveloven", title="Prøveloven"),
        "nl-2": _record(slug="ordensloven", title="Ordensloven"),
    }
    _seed_corpus(tmp_path, records, body_for={"proveloven": body, "ordensloven": body})
    for slug in ("proveloven", "ordensloven"):
        _write_embedding_file(tmp_path, "lover", slug, [("1", [10, 0, 0])])
    monkeypatch.setattr(mcp, "_build_embedder", lambda: _FakeEmbedder([1.0, 0.0, 0.0]))
    before = _answer(tmp_path, "semantic_search", query="formål")
    tell(tmp_path, {"proveloven": "Kongen bestemmer"})

    answer = _answer(tmp_path, "semantic_search", query="formål")

    assert len(answer["results"]) == 2
    assert [hit.get("commencement_status") for hit in answer["results"]] == [
        "not_in_effect" if hit["slug"] == "proveloven" else None for hit in answer["results"]
    ]
    assert _without_the_new_keys(answer) == before


# --- nothing else moves ---


def _without_the_new_keys(answer: Any) -> Any:
    if isinstance(answer, dict):
        return {k: _without_the_new_keys(v) for k, v in answer.items() if k not in NEW_KEYS}
    if isinstance(answer, list):
        return [_without_the_new_keys(item) for item in answer]
    return answer


@pytest.mark.parametrize(
    ("name", "arguments"), [call for call in EXISTING_CALLS if call[0] != "get_law"]
)
def test_the_words_add_keys_and_change_nothing_else(
    tmp_path: Path, corpus: Path, name: str, arguments: dict[str, Any]
) -> None:
    older = tmp_path / "older"
    build_central(older)

    with_words = wire(build_server(corpus), name, arguments)
    without = wire(build_server(older), name, arguments)

    assert _without_the_new_keys(with_words.get("structured")) == without.get("structured")
    assert with_words.get("error") == without.get("error")
    assert not NEW_KEYS & set(json.dumps(without).split('"'))


def test_a_local_regulation_is_answered_as_before(corpus: Path) -> None:
    """Its start is a fact of another source, and nothing about it is evaluated (ADR-0016 2)."""
    add_local_dataset(corpus)
    address = f"9999/{LOCAL_SLUG}"

    answers = [
        _answer(corpus, "get_law", slug=address),
        _answer(corpus, "get_section", slug=address, section_id="1"),
        _answer(corpus, "search_laws", query="lekeplasser", dataset="lokale-forskrifter"),
    ]

    assert not NEW_KEYS & set(json.dumps(answers).split('"'))
    assert "Commencement notice" not in answers[0]


# --- a recorded state ---


def _commit(root: Path, iso_date: str) -> None:
    stamp = {"GIT_AUTHOR_DATE": iso_date, "GIT_COMMITTER_DATE": iso_date}
    for args in (["add", "-A"], ["commit", "-q", "-m", "sync"]):
        subprocess.run(
            ["git", *args], cwd=root, check=True, capture_output=True, env={**os.environ, **stamp}
        )


def _init_repository(root: Path) -> None:
    for args in (
        ["init", "-q", "-b", "main"],
        ["config", "user.email", "test@example.com"],
        ["config", "user.name", "Test"],
        ["config", "commit.gpgsign", "false"],
    ):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def recorded(corpus: Path) -> Path:
    """The King had not decided on 1 December; two weeks later the date was set."""
    _init_repository(corpus)
    tell(corpus, {})
    _commit(corpus, "2026-11-01T12:00:00Z")
    tell(corpus, WORDS)
    _commit(corpus, "2026-12-01T12:00:00Z")
    tell(corpus, {**WORDS, "proveloven": "2026-12-15"})
    _commit(corpus, "2026-12-14T12:00:00Z")
    return corpus


RECORDED_CALLS = [
    ("get_section", {"slug": "proveloven", "section_id": "1"}),
    ("verify_quote", {"slug": "proveloven", "section_id": "1", "quote": "ordnet måte"}),
    ("validate_citation", {"citation": "proveloven § 1"}),
]


@pytest.mark.parametrize(("name", "arguments"), RECORDED_CALLS)
def test_a_recorded_state_answers_with_its_own_words_and_no_evaluation(
    recorded: Path, name: str, arguments: dict[str, Any]
) -> None:
    def at(day: str) -> Any:
        return _answer(recorded, name, **arguments, recorded_at=day).get("act_commencement")

    assert at("2026-11-02") is None
    assert at("2026-12-02") == {"about": ABOUT, "source_text": "Kongen bestemmer", "dates": []}
    assert at("2026-12-20") == {
        "about": ABOUT,
        "source_text": "2026-12-15",
        "dates": ["2026-12-15"],
    }
    live = _answer(recorded, name, **arguments)["act_commencement"]
    assert (live["commencement_status"], live["dates"]) == ("in_effect", ["2026-12-15"])


def test_the_hits_of_a_recorded_state_carry_no_status(recorded: Path) -> None:
    """A hit has room for the status alone, and a status is an evaluation."""
    answer = _answer(recorded, "search_body", query="prøve", recorded_at="2026-12-02")

    assert len(answer["results"]) == 2
    assert not NEW_KEYS & set(json.dumps(answer).split('"'))
