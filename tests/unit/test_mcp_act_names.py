"""A citation by a name that a new act took over before it started (#1397).

``forvaltningsloven`` is the slug of the act of 2025, which waits for the King, and
``forvaltningsloven-fvl`` that of the act of 1967, which applies until then. The titles,
the ids and the words about the start are the real ones; the sections are made up.
"""

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from lovspor import mcp, mcp_local
from lovspor.mcp import CorpusReader
from tests.unit.commencement_support import ABOUT, tell
from tests.unit.test_mcp import _FakeEmbedder, _record, _seed_corpus, _write_embedding_file
from tests.unit.test_mcp_act_commencement import _answer, _commit, _init_repository

CHRISTMAS_EVE = date(2026, 12, 24)
ACTS = {
    "nl-19670210-000": (
        "forvaltningsloven-fvl",
        "Lov om behandlingsmåten i forvaltningssaker (forvaltningsloven)",
        "1970-01-01",
    ),
    "nl-20250620-081": (
        "forvaltningsloven",
        "Lov om saksbehandlingen i offentlig forvaltning (forvaltningsloven)",
        "Kongen bestemmer",
    ),
    "nl-19810408-007": ("barnelova-bl", "Lov om barn og foreldre (barnelova)", "1982-01-01"),
    "nl-20250620-040": ("barnelova", "Lov om barn og foreldre (barnelova)", "Kongen fastset"),
    "nl-19880513-026": (
        "inkassoloven-inkl",
        "Lov om inkassovirksomhet og annen inndriving av forfalte pengekrav (inkassoloven)",
        "1989-10-01",
    ),
    "nl-20260522-019": (
        "inkassoloven",
        "Lov om inkassovirksomhet og inndriving av forfalte pengekrav (inkassoloven)",
        "Kongen bestemmer",
    ),
    "nl-20120120-006": (
        "endringslov-til-straffeloven-mv",
        "Lov om endringer i straffeloven, straffeprosessloven, straffegjennomføringsloven, "
        "konfliktrådsloven m.fl. (barn og straff)",
        "Kongen bestemmer, 2012-01-20, 2014-07-01, 2015-10-30",
    ),
    "nl-20260612-028": (
        "endringslov-til-straffeloven",
        "Lov om endringer i straffeloven (selvstendig inndragning m.m.)",
        "2027-01-01",
    ),
    "nl-19950112-006": (
        "lov-om-medisinsk-utstyr-medutstl",
        "Lov om medisinsk utstyr",
        "1995-01-12",
    ),
    "nl-20200507-037": (
        "lov-om-medisinsk-utstyr",
        "Lov om medisinsk utstyr",
        "2020-05-07, 2021-05-26",
    ),
}
WORDS = {slug: words for slug, _, words in ACTS.values()}
SECTIONS = {
    "forvaltningsloven-fvl": ("§ 1. Virkeområde", "§ 13. Taushetsplikt", "§ 13 b. Unntak"),
    "forvaltningsloven": ("§ 1. Formål", "§ 13. Habilitet", "§ 90. Klage"),
}
"""The new act has another § 13, no § 13 b, and a § 90 that the old one has not."""
TAKEN_NAMES = ("forvaltningsloven", "barnelova", "inkassoloven")
START_IN_1970 = {
    "about": ABOUT,
    "source_text": "1970-01-01",
    "commencement_status": "in_effect",
    "status_reason": None,
    "dates": ["1970-01-01"],
    "evaluation_date": "2026-12-24",
}
NEW_ACT = {
    "slug": "forvaltningsloven",
    "doc_id": "nl-20250620-081",
    "cite_as": "forvaltningsloven av 2025",
    "commencement_status": "not_in_effect",
    "commencement_about": "act_as_a_whole",
}
OLD_ACT = {
    "slug": "forvaltningsloven-fvl",
    "doc_id": "nl-19670210-000",
    "cite_as": "forvaltningsloven-fvl",
    "commencement_status": "in_effect",
    "commencement_about": "act_as_a_whole",
}


@pytest.fixture
def corpus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(mcp_local, "evaluation_date_today", lambda: CHRISTMAS_EVE)
    root = tmp_path / "corpus"
    records = {i: _record(slug=slug, title=title) for i, (slug, title, _) in ACTS.items()}
    bodies = {
        slug: "".join(f"## {heading}\n\nTekst.\n\n" for heading in SECTIONS.get(slug, ("§ 1",)))
        for slug, _, _ in ACTS.values()
    }
    _seed_corpus(root, records, body_for=bodies)
    tell(root, WORDS)
    return root


def _validate(root: Path, citation: str, **more: Any) -> dict[str, Any]:
    verdict: dict[str, Any] = _answer(root, "validate_citation", citation=citation, **more)
    return verdict


def test_a_bare_name_means_the_act_that_has_started_and_names_the_other(corpus: Path) -> None:
    assert _validate(corpus, "forvaltningsloven § 13 b") == {
        "valid": True,
        "slug": "forvaltningsloven-fvl",
        "section_id": "13 b",
        "heading": "§ 13 b. Unntak",
        "reason": None,
        "act_commencement": START_IN_1970,
        "act_with_same_name": NEW_ACT,
    }


@pytest.mark.parametrize(
    ("citation", "valid", "heading"),
    [
        ("Forvaltningsloven § 13", True, "§ 13. Taushetsplikt"),
        ("§ 13 i forvaltningsloven", True, "§ 13. Taushetsplikt"),
        ("§ 13 b i forvaltningsloven", True, "§ 13 b. Unntak"),
        ("forvaltningsloven", True, None),
        ("forvaltningsloven § 90", False, None),
    ],
)
def test_every_form_of_a_citation_is_read_in_that_act(
    corpus: Path, citation: str, valid: bool, heading: str | None
) -> None:
    """Also when only the new act has the section: its words must not pass for the old one's."""
    verdict = _validate(corpus, citation)

    assert (verdict["valid"], verdict["heading"]) == (valid, heading)
    assert verdict["slug"] == "forvaltningsloven-fvl"
    assert verdict["act_with_same_name"] == NEW_ACT


def test_exactly_the_three_taken_names_move(corpus: Path) -> None:
    read_as = {slug: _validate(corpus, f"{slug} § 1") for slug in WORDS}

    moved = {name: verdict["slug"] for name, verdict in read_as.items() if verdict["slug"] != name}
    assert moved == {
        "forvaltningsloven": "forvaltningsloven-fvl",
        "barnelova": "barnelova-bl",
        "inkassoloven": "inkassoloven-inkl",
    }
    assert {name for name in read_as if "act_with_same_name" in read_as[name]} == set(TAKEN_NAMES)


@pytest.mark.parametrize(
    "act",
    [
        "lov 20. juni 2025 nr. 81 (forvaltningsloven)",
        "den nye forvaltningsloven",
        "Lov om saksbehandlingen i offentlig forvaltning (forvaltningsloven)",
    ],
)
def test_a_citation_that_means_the_new_act_is_read_there_and_names_the_old_one(
    corpus: Path, act: str
) -> None:
    verdict = _validate(corpus, f"{act} § 90")

    assert (verdict["valid"], verdict["slug"]) == (True, "forvaltningsloven")
    assert verdict["act_commencement"]["commencement_status"] == "not_in_effect"
    assert verdict["act_with_same_name"] == OLD_ACT


@pytest.mark.parametrize("name", TAKEN_NAMES)
def test_each_act_of_a_shared_name_is_found_by_what_the_other_one_says_of_it(
    corpus: Path, name: str
) -> None:
    started = _validate(corpus, f"{name} § 1")
    waiting = _validate(corpus, f"{started['act_with_same_name']['cite_as']} § 1")
    again = _validate(corpus, f"{waiting['act_with_same_name']['cite_as']} § 1")

    assert (started["slug"], waiting["slug"]) == (f"{name}-{started['slug'].split('-')[1]}", name)
    assert again["slug"] == started["slug"]


def _hints(root: Path, monkeypatch: pytest.MonkeyPatch, *section_ids: str) -> dict[str, str]:
    """How ``semantic_search`` cites hits in both acts of the one name."""
    monkeypatch.setattr(mcp, "_build_embedder", lambda: _FakeEmbedder([1.0, 0.0, 0.0]))
    for slug, section_id in zip(
        ("forvaltningsloven", "forvaltningsloven-fvl"), section_ids, strict=True
    ):
        _write_embedding_file(root, "lover", slug, [(section_id, [127, 0, 0])])
    hits = _answer(root, "semantic_search", query="habilitet")["results"]
    return {hit["slug"]: hit["citation_hint"] for hit in hits}


def test_a_search_hit_is_cited_so_that_its_own_act_is_checked(
    corpus: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bare name would lead the citation of the new act to § 13 of the old one."""
    hints = _hints(corpus, monkeypatch, "13", "13")

    assert hints == {
        "forvaltningsloven": "§ 13 forvaltningsloven av 2025",
        "forvaltningsloven-fvl": "§ 13 forvaltningsloven-fvl",
    }
    assert {slug: _validate(corpus, hint)["slug"] for slug, hint in hints.items()} == {
        slug: slug for slug in hints
    }


def test_a_hit_outside_a_section_names_the_new_act_with_its_year_too(
    corpus: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _hints(corpus, monkeypatch, "#generelle-regler", "#generelle-regler") == {
        "forvaltningsloven": "forvaltningsloven av 2025 > generelle-regler",
        "forvaltningsloven-fvl": "forvaltningsloven-fvl > generelle-regler",
    }


def test_a_hit_in_the_new_act_is_cited_by_the_bare_name_from_the_day_it_starts(
    corpus: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tell(corpus, {**WORDS, "forvaltningsloven": "2026-12-25"})
    before = _hints(corpus, monkeypatch, "13", "13")
    monkeypatch.setattr(mcp_local, "evaluation_date_today", lambda: date(2026, 12, 25))

    assert before["forvaltningsloven"] == "§ 13 forvaltningsloven av 2025"
    assert _hints(corpus, monkeypatch, "13", "13")["forvaltningsloven"] == "§ 13 forvaltningsloven"


def test_a_citation_with_the_slug_of_the_old_act_is_read_there_and_names_no_other(
    corpus: Path,
) -> None:
    verdict = _validate(corpus, "forvaltningsloven av 2025 avløser forvaltningsloven-fvl § 13 b")

    assert (verdict["valid"], verdict["slug"]) == (True, "forvaltningsloven-fvl")
    assert "act_with_same_name" not in verdict


def test_the_name_goes_to_the_new_act_on_the_day_it_starts(corpus: Path) -> None:
    tell(corpus, {**WORDS, "forvaltningsloven": "2026-12-24"})

    verdict = _validate(corpus, "forvaltningsloven § 90")

    assert (verdict["valid"], verdict["slug"]) == (True, "forvaltningsloven")
    assert "act_with_same_name" not in verdict


def test_a_slug_is_an_address_and_never_leads_to_another_act(corpus: Path) -> None:
    section = _answer(corpus, "get_section", slug="forvaltningsloven", section_id="13")
    quote = _answer(
        corpus, "verify_quote", slug="forvaltningsloven", section_id="13", quote="Tekst."
    )

    for answer in (section, quote):
        assert answer["slug"] == "forvaltningsloven"
        assert answer["act_commencement"]["commencement_status"] == "not_in_effect"
        assert "act_with_same_name" not in answer
    assert section["heading"] == "§ 13. Habilitet"
    assert "Kongen bestemmer" in _answer(corpus, "get_law", slug="forvaltningsloven")


def test_a_cross_reference_keeps_the_slug_the_text_itself_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``cross_references`` is not read as a citation (docs/mcp.md): the bare name in a
    section's own prose resolves to the literal act it is a slug of, not to whichever act
    a reader citing it would mean."""
    monkeypatch.setattr(mcp_local, "evaluation_date_today", lambda: CHRISTMAS_EVE)
    root = tmp_path / "corpus"
    records = {
        doc_id: _record(slug=slug, title=title)
        for doc_id, (slug, title, _) in ACTS.items()
        if doc_id in ("nl-19670210-000", "nl-20250620-081")
    }
    bodies = {
        "forvaltningsloven-fvl": "## § 1. Virkeområde\n\nSe forvaltningsloven § 13.\n\n",
        "forvaltningsloven": "## § 13. Habilitet\n\nTekst.\n\n",
    }
    _seed_corpus(root, records, body_for=bodies)
    tell(root, {"forvaltningsloven-fvl": "1970-01-01", "forvaltningsloven": "Kongen bestemmer"})

    section = _answer(root, "get_section", slug="forvaltningsloven-fvl", section_id="1")

    assert section["cross_references"] == [
        {
            "text": "§ 13",
            "target_slug": "forvaltningsloven",
            "target_section_id": "13",
            "valid": True,
            "reason": None,
        },
    ]


def test_a_manifest_without_the_words_is_answered_as_before(corpus: Path) -> None:
    tell(corpus, {})

    for citation in ("forvaltningsloven § 13 b", "forvaltningsloven § 90", "barnelova"):
        assert _validate(corpus, citation) == CorpusReader(corpus).validate_citation(citation)


def test_a_recorded_state_reads_the_name_as_it_did_then(corpus: Path) -> None:
    """Which act has started is an evaluation, and a recorded state is not evaluated."""
    _init_repository(corpus)
    _commit(corpus, "2026-12-01T12:00:00Z")

    verdict = _validate(corpus, "forvaltningsloven § 13 b", recorded_at="2026-12-02")

    assert (verdict["valid"], verdict["slug"]) == (False, "forvaltningsloven")
    assert verdict["act_commencement"] == {
        "about": ABOUT,
        "source_text": "Kongen bestemmer",
        "dates": [],
    }
    assert "act_with_same_name" not in verdict
