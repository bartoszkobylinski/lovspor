"""Which heading an amendment note is served under (``lovspor.note_scope``).

A note belongs to the nearest heading above it, of any kind. The tests ask the served
answers: ``get_temporal_events``, and the notices of ``get_law`` and ``get_section``.
Headings and notes have the shapes of the corpus; the laws they are taken from are named.
"""

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from lovspor.mcp import (
    CorpusNotFoundError,
    TemporalScopeError,
    _parse_sections,
    _with_section_notice,
)
from lovspor.temporal import append_notice, derive_temporal_layer
from lovspor.temporal_events import (
    TemporalEventsRequest,
    compose_temporal_events,
    derive_served_layer,
)
from tests.unit.test_mcp_recorded_at import _commit_all, _doc, _manifest, _record, _run_git
from tests.unit.test_mcp_temporal_events import GATE_EPOCH, _record_epoch, _tool_fn

HORIZON = date(2026, 6, 1)


def _note(number: int, verb: str = "Endret") -> str:
    act = f"[1 jan 2020 nr. {number}](lov/2020-01-01-{number})"
    return f"> {verb} ved lov {act} (ikr. 1 feb 2020).\n"


def _pending(number: int) -> str:
    act = f"[1 jan 2020 nr. {number}](lov/2020-01-01-{number})"
    return f"> **Tilføyes** ved lov {act} (i kraft fra den tid Kongen bestemmer).\n"


def _under(*headings: str, note: str) -> str:
    """The headings in order, each with a line of text, and ``note`` under the last one."""
    return "# Lov om prøver\n\n" + "".join(f"{h}\n\nLovtekst.\n\n" for h in headings) + note


def _serve(body: str, **asked: object) -> dict[str, Any]:
    request = TemporalEventsRequest.model_validate({"horizon": HORIZON} | asked)
    return compose_temporal_events(derive_served_layer(body), request)


def _acts(answer: dict[str, Any]) -> list[str]:
    return [event["amending_act_ref"].removeprefix("lov/2020-01-01-") for event in answer["events"]]


# ---------- the label ----------


@pytest.mark.parametrize(
    ("section_above", "headings", "label"),
    [
        # folketrygdloven-ftrl: the repeal of chapter 16 read as the repeal of § 15-13
        (
            "### § 15-13. Forholdet til andre folketrygdytelser m.m.",
            ["### Kapittel 16. (Opphevet)"],
            "Kapittel 16. (Opphevet)",
        ),
        # skattebetalingsloven-sktbl
        (
            "### § 6-7. Tidspunktet for utskriving av forskuddsskatt",
            ["### Kapittel 6a. Terminskatt"],
            "Kapittel 6a. Terminskatt",
        ),
        # straffeprosessloven-strpl: a part heading stands between them
        (
            "### § 401",
            ["## Sjuende del. Sivile krav", "### Kap 28. Selvstendig inndragning"],
            "Kap 28. Selvstendig inndragning",
        ),
        # sjøloven-sjøl
        (
            "### § 417. Avstandsfrakt",
            ["### III. Bortfrakterens ansvar for skade på passasjerer og reisegods"],
            "III. Bortfrakterens ansvar for skade på passasjerer og reisegods",
        ),
        # menneskerettsloven-mrl: an article of the convention, not § 6 of the act
        ("## § 6.", ["### Art 25. Plenary Court"], "Art 25. Plenary Court"),
        # skattebetalingsforskriften: a section on the sixth heading level
        (
            "### § 10-10. Forfall",
            ["###### § 10-10-8. Unntak fra forfallsfristen"],
            "§ 10-10-8",
        ),
    ],
)
def test_a_note_under_another_heading_leaves_the_section_above(
    section_above: str, headings: list[str], label: str
) -> None:
    answer = _serve(_under(section_above, *headings, note=_note(7, "Opphevet")))

    assert [event["provision"] for event in answer["events"]] == [label]


def test_a_note_under_the_first_heading_does_not_belong_to_the_document() -> None:
    """endringslov-om-datalagringsdirektivet: the parts of an amending act are ``## I`` and on."""
    answer = _serve(_under("## I", note=_note(7)))

    assert [event["provision"] for event in answer["events"]] == ["I"]


def test_a_note_above_the_first_heading_belongs_to_the_document() -> None:
    """isbjørnloven: the title itself was amended."""
    answer = _serve(f"# Lov om prøver\n\n{_note(7)}\n## § 1.\n\nLovtekst.\n")

    assert [event["provision"] for event in answer["events"]] == ["(document)"]


def test_the_first_line_of_a_heading_of_two_lines_is_the_label() -> None:
    """The file keeps the second line as text (``## V``, then *Ikrafttredelse.*)."""
    body = f"## § 4.\n\nLovtekst.\n\n## V\n\nIkrafttredelse. Overgangsregler.\n\n{_note(7)}"

    assert [event["provision"] for event in _serve(body)["events"]] == ["V"]


HEADINGS = [
    ("## Kapittel 1. Innledning", "Kapittel 1. Innledning", None),
    ("## Vedlegg 1", "Vedlegg 1", None),
    ("## §§ 8-9. (Opphevet)", "§§ 8-9", None),
    ("### —", "—", None),
    ("### Vedlegg 1", "Vedlegg 1", "#vedlegg-1"),
    ("### §§ 5-7. (Opphevet)", "§§ 5-7", "#5-7-opphevet"),
    ("#### Merknad. Til ledd.[^1]", "Merknad. Til ledd.[^1]", "#merknad-til-ledd-1"),
    ("### § 5 og andre bestemmelser", "§ 5 og andre bestemmelser", "#5-og-andre-bestemmelser"),
    ("### § 8-7 a. Særskilde reglar", "§ 8-7 a", "8-7a"),
    ("## § 14.", "§ 14", "14"),
    ("### § 5", "§ 5", "5"),
    ("### § 2 Plan og bygningslovens anvendelse", "§ 2 Plan og bygningslovens anvendelse", "2"),
    # eos-kontrolloven, footnote 1 of § 21: before 28 July 2026, and before 2 August
    ("## § 21.1 Straff", "§ 21", "21.1"),
    ("## § 21.[^1] Straff", "§ 21", None),
    ("##### § 3-4 A. Regel", "§ 3-4 A", "3-4a"),
    ("###### § 10-10-8. Unntak", "§ 10-10-8", "10-10-8"),
]
"""Heading, the label of a note under it, and the id ``list_sections`` gives it."""


@pytest.mark.parametrize(("heading", "label", "section_id"), HEADINGS)
def test_every_heading_labels_the_notes_under_it(
    heading: str, label: str, section_id: str | None
) -> None:
    answer = _serve(_under("### § 1. Formål", heading, note=_note(7)))

    assert [event["provision"] for event in answer["events"]] == [label]


@pytest.mark.parametrize(("heading", "label", "section_id"), HEADINGS)
def test_the_id_in_the_list_of_sections_finds_the_notes_under_a_heading(
    heading: str, label: str, section_id: str | None
) -> None:
    body = _under("### § 1. Formål", heading, note=_note(7))
    ids = [section["section_id"] for section in _parse_sections(body)]

    found = [each for each in ids if _serve(body, section_id=each)["events"]]

    assert found == ([] if section_id is None else [section_id])


def test_a_statement_in_a_heading_belongs_to_that_heading() -> None:
    body = _under("### § 4-8. Vedtak", "### § 4-9. (Ikke satt i kraft)", note="")

    (marker,) = _serve(body, section_id="4-9")["never_in_force"]

    assert marker["provision"] == "§ 4-9"


def test_problems_and_markers_are_labelled_like_events() -> None:
    """menneskerettsloven-mrl: the note of an article names no Norwegian act."""
    protocol = "> Amended by Protocol No. 14 of 13 May 2004.\n\n"
    body = _under("## § 6.", "### Art 25. Plenary Court", note=protocol)
    answer = _serve(body + "Artikkelen er ikke satt i kraft.\n")

    assert answer["events"] == []
    assert [(problem["kind"], problem["provision"]) for problem in answer["problems"]] == [
        ("unrecognised_note", "Art 25. Plenary Court"),
        ("no_amending_act", "Art 25. Plenary Court"),
    ]
    assert [m["provision"] for m in answer["never_in_force"]] == ["Art 25. Plenary Court"]


# ---------- the answer for one heading ----------

REPEALED_CHAPTER = (
    _under("## Del V. Ytelser", "### § 15-13. Forholdet til andre ytelser", note=_note(1))
    + f"\n### Kapittel 16. (Opphevet)\n\n{_note(2, 'Opphevet')}"
)


def test_the_repeal_of_a_chapter_is_not_a_repeal_of_the_section_before_it() -> None:
    section = _serve(REPEALED_CHAPTER, section_id="15-13")
    chapter = _serve(REPEALED_CHAPTER, section_id="#kapittel-16-opphevet")

    assert [(event["kind"], event["valid_from"]) for event in section["events"]] == [
        ("amended", "2020-02-01")
    ]
    assert _acts(section) == ["1"]
    assert [event["kind"] for event in chapter["events"]] == ["repealed"]


def test_an_answer_for_one_heading_says_how_much_stands_under_no_section() -> None:
    """One note can name two acts, and then it is two events."""
    body = (
        f"# Lov om prøver\n\n{_note(1)}\n## Kapittel 1. Innledning\n\n{_note(2)}\n"
        f"### § 1-1. Formål\n\nLovtekst.\n\n{_note(3)}\n### Vedlegg 1\n\n"
        f"Vedlegget er ikke satt i kraft.\n\n{_note(4)}\n"
        "> Endret ved lover [1 jan 2020 nr. 5](lov/2020-01-01-5), "
        "[1 jan 2020 nr. 6](lov/2020-01-01-6) (ikr. 1 feb 2020).\n"
    )
    section = _serve(body, section_id="1-1")
    annex = _serve(body, section_id="#vedlegg-1")

    assert _acts(section) == ["3"]
    assert section["never_in_force"] == []
    assert section["under_no_section"] == {"events": 5, "never_in_force": 1}
    assert _acts(annex) == ["4", "5", "6"]
    assert annex["under_no_section"] == section["under_no_section"]


@pytest.mark.parametrize(("heading", "label", "section_id"), HEADINGS)
def test_only_a_section_of_its_own_is_not_counted_as_outside(
    heading: str, label: str, section_id: str | None
) -> None:
    answer = _serve(_under("### § 1. Formål", heading, note=_note(7)), section_id="1")

    one_section = section_id is not None and not section_id.startswith("#")
    assert answer["under_no_section"] == {"events": 0 if one_section else 1, "never_in_force": 0}


def test_an_answer_for_the_whole_act_holds_everything_and_needs_no_count() -> None:
    answer = _serve(REPEALED_CHAPTER, valid_at=date(2026, 5, 1))

    assert _acts(answer) == ["1", "2"]
    assert "under_no_section" not in answer


def test_headings_with_the_same_words_are_kept_apart() -> None:
    """Only the deeper of two headings ``Vedlegg 1`` has an id in the list of sections."""
    body = _under("## Vedlegg 1", note=_note(1)) + f"\n### Vedlegg 1\n\n{_note(2)}"

    assert _acts(_serve(body, section_id="#vedlegg-1")) == ["2"]


def test_an_id_the_act_uses_twice_answers_for_both_headings() -> None:
    body = (
        _under("### Overgangsregler", note=_note(1))
        + f"\n### § 1. Formål\n\n{_note(2)}\n### Overgangsregler\n\n{_note(3)}"
    )

    assert _acts(_serve(body, section_id="#overgangsregler")) == ["1", "3"]


def test_every_answer_names_the_rule_behind_its_labels() -> None:
    whole = _serve(REPEALED_CHAPTER)
    narrowed = _serve(REPEALED_CHAPTER, section_id="15-13")

    assert whole["provision_rule"] == "nearest_heading"
    assert narrowed["provision_rule"] == "nearest_heading"


# ---------- repeated events, and what the parser keeps ----------


def test_one_act_under_two_headings_is_no_repeated_event() -> None:
    body = _under("### § 1. Formål", note=_note(7)) + f"\n### Vedlegg 1\n\n{_note(7)}"

    assert _serve(body)["problems"] == []


def test_one_act_twice_under_one_heading_is_a_repeated_event() -> None:
    body = _under("### § 1. Formål", "### Vedlegg 1", note=f"{_note(7)}\n{_note(7)}")

    (problem,) = _serve(body)["problems"]

    assert (problem["kind"], problem["provision"]) == ("duplicate_event", "Vedlegg 1")


def test_duplicate_detection_uses_served_labels_across_parser_sections() -> None:
    body = (
        _under("### § 1. Formål", "### Vedlegg 1", note=_note(7))
        + f"\n### § 2. Virkeområde\n\nLovtekst.\n\n### Vedlegg 1\n\n{_note(7)}"
    )

    parsed = derive_temporal_layer(body)
    answer = _serve(body, section_id="#vedlegg-1")

    assert [event.provision for event in parsed.events] == ["§ 1", "§ 2"]
    assert not [problem for problem in parsed.problems if problem.kind == "duplicate_event"]
    assert _acts(answer) == ["7", "7"]
    assert [(problem["kind"], problem["provision"]) for problem in answer["problems"]] == [
        ("duplicate_event", "Vedlegg 1")
    ]


def test_the_parser_keeps_its_labels_and_loses_no_event_to_the_answer() -> None:
    """An attestation counts what the parser finds, so the answer may change labels only."""
    parsed = derive_temporal_layer(REPEALED_CHAPTER)
    served = derive_served_layer(REPEALED_CHAPTER)

    assert [event.provision for event in parsed.events] == ["§ 15-13", "§ 15-13"]
    assert [event.model_copy(update={"provision": ""}) for event in parsed.events] == [
        event.model_copy(update={"provision": ""}) for event in served.events
    ]


# ---------- the notices ----------


@pytest.mark.parametrize(
    ("headings", "label"),
    [
        (["### § 6-7. Tidspunktet", "### Kapittel 6a. Terminskatt"], "Kapittel 6a. Terminskatt"),
        (["## I"], "I"),
        (["### § 6-7. Tidspunktet"], "§ 6-7"),
    ],
)
def test_the_notice_of_a_whole_law_names_the_heading_of_the_note(
    headings: list[str], label: str
) -> None:
    text = append_notice(_under(*headings, note=_pending(84)), HORIZON)

    assert f"\n- {label}: announced inserted by 1 jan 2020 nr. 84 " in text


def test_the_notice_of_a_whole_law_names_the_heading_of_a_marker() -> None:
    marker = "Kapitlet er ikke satt i kraft.\n"
    text = append_notice(_under("### § 4-9. Slutt", "### Kapittel 5. Tilsyn", note=marker), HORIZON)

    assert f"\n- Kapittel 5. Tilsyn: never brought into force — «{marker.strip()}»" in text


@pytest.mark.parametrize(
    ("heading", "label"),
    [
        ("### Kapittel 6a. Terminskatt", "Kapittel 6a. Terminskatt"),
        ("### §§ 5-7. (Opphevet)", "§§ 5-7"),
        ("### § 8-7 a. Særskilde reglar", "§ 8-7a"),
    ],
)
def test_the_notice_of_one_section_names_a_block_by_its_heading(heading: str, label: str) -> None:
    (section,) = _parse_sections(f"{heading}\n\n{_pending(84)}")

    notice = _with_section_notice(dict(section), HORIZON)["temporal_notice"]

    assert [event["provision"] for event in notice["events"]] == [label]


# ---------- the tools, on a corpus with two states ----------


def _write(repo: Path, chapter: str, note: str) -> None:
    text = (
        f"## Del I. Regler\n\n### § 1-1. Formål\n\nLovtekst.\n\n### {chapter}\n\n"
        f"Lovtekst.\n\n{note}"
    )
    regulation = _record("testforskriften", "hash-f") | {
        "doc_type": "forskrift",
        "source_dataset": "gjeldende-sentrale-forskrifter",
        "markdown_path": "forskrifter/testforskriften.md",
    }
    records = {"doc-a": _record("testloven", f"hash-{chapter}"), "doc-b": regulation}
    (repo / "lover" / "testloven.md").write_text(_doc("Testloven", text))
    (repo / "forskrifter" / "testforskriften.md").write_text(_doc("Testforskriften", text))
    (repo / "manifest.json").write_text(_manifest(records))


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    """1 May: chapter 2 is repealed. 10 May: a new chapter 2 is announced."""
    repo = tmp_path / "corpus"
    (repo / "lover").mkdir(parents=True)
    (repo / "forskrifter").mkdir()
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test")
    _run_git(repo, "config", "commit.gpgsign", "false")
    _write(repo, "Kapittel 2. (Opphevet)", _note(2, "Opphevet"))
    _commit_all(repo, "sync 1", "2026-05-01T12:00:00Z")
    _write(repo, "Kapittel 2. Tilsyn", _pending(3))
    head = _commit_all(repo, "sync 2", "2026-05-10T12:00:00Z")
    _record_epoch(repo, head, GATE_EPOCH)
    return repo


def test_a_block_id_is_accepted_and_echoed(corpus: Path) -> None:
    events = _tool_fn(corpus)

    answer = events(slug="testloven", section_id="#kapittel-2-tilsyn", valid_at="2026-05-09")

    assert answer["section_id"] == "#kapittel-2-tilsyn"
    assert [e["provision"] for e in answer["events"]] == ["Kapittel 2. Tilsyn"]
    assert [e["commencement_status"] for e in answer["events"]] == ["not_in_effect"]
    assert events(slug="testloven", section_id="1-1")["events"] == []


def test_a_dated_answer_goes_by_the_headings_of_its_own_state(corpus: Path) -> None:
    events = _tool_fn(corpus)
    old = "#kapittel-2-opphevet"

    answer = events(slug="testloven", section_id=old, recorded_at="2026-05-05")

    assert [(e["provision"], e["kind"]) for e in answer["events"]] == [
        ("Kapittel 2. (Opphevet)", "repealed")
    ]
    assert answer["provision_rule"] == "nearest_heading"
    with pytest.raises(CorpusNotFoundError, match="section '#kapittel-2-opphevet' not found"):
        events(slug="testloven", section_id=old)


def test_a_regulation_is_refused_here_and_its_notice_goes_by_the_same_rule(corpus: Path) -> None:
    with pytest.raises(TemporalScopeError):
        _tool_fn(corpus)(slug="testforskriften", section_id="#kapittel-2-tilsyn")

    text = _tool_fn(corpus, "get_law")(slug="testforskriften")

    assert "\n- Kapittel 2. Tilsyn: announced inserted by 1 jan 2020 nr. 3 " in text


def test_the_notice_of_a_served_block_names_its_heading(corpus: Path) -> None:
    answer = _tool_fn(corpus, "get_section")(slug="testloven", section_id="#kapittel-2-tilsyn")

    events = answer["temporal_notice"]["events"]

    assert [event["provision"] for event in events] == ["Kapittel 2. Tilsyn"]
