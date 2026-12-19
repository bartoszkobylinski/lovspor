"""A law's own clause that dates listed units of the act it amends (ADR-0020 D5/D6).

lov/2026-06-19-35 (pinned ``lti/2026/nl-20260619-035.xml``) part II:

    Loven gjelder fra den tiden Kongen bestemmer. De enkelte bestemmelsene kan settes i kraft
    til ulik tid. Endringene i barnevernsloven § 1-2, § 5-1 første ledd bokstav e, § 12-3,
    § 13-4, § 14-16 og § 14-23 trer i kraft straks. Departementet kan gi overgangsbestemmelser.
    Ny § 14-26 gjelder kontroll av vedtak som treffes etter ikrafttredelsestidspunktet.

The third sentence fitted no clause grammar, so every operation of the law was "commencement
sentence outside the grammar" and unresolved. It names its act by short title and lists units of
that act. Read as the decisions' unit scopes are read (#861, #1134): the name binds only to the
act whose own title declares it, every unit must be one an operation of the law reaches, an
operation the units only partly reach stays unresolved, and every other operation keeps the
clause's default. The markup is synthetic; the sentences are the archive's.
"""

from datetime import date

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.clause_units import dated_units
from lovspor.legaltime.commencement import Decisions, resolve_timings
from lovspor.legaltime.document import Document
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.nesting import nesting
from lovspor.legaltime.replay import ReplayState
from lovspor.legaltime.titles import ShortTitle
from tests.unit.test_legaltime_893_nested_timing import (
    _act,
    _doc,
    _future,
    _header,
    _ledd,
    _p,
    _part,
)

BV = "lov/2021-06-18-97"
LAW = "lov/2026-06-19-35"
MEMBER = "lti/2026/nl-20260619-035.xml"
OWN = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"
DEFAULT = "Loven gjelder fra den tiden Kongen bestemmer."
SPLIT = "De enkelte bestemmelsene kan settes i kraft til ulik tid."
LISTED = (
    "Endringene i barnevernsloven § 1-2, § 5-1 første ledd bokstav e, § 13-4 og § 14-16 trer i"
    " kraft straks."
)
TAIL = (
    "Departementet kan gi overgangsbestemmelser. Ny § 14-26 gjelder kontroll av vedtak som"
    " treffes etter ikrafttredelsestidspunktet."
)
NAMES = {BV: "barnevernsloven"}
PART_I = (
    _p(OWN),
    _p("§ 1-2 fjerde ledd skal lyde:"), _ledd("Fjerde ledd."),
    _p("§ 5-1 første ledd bokstav e skal lyde:"), _ledd("e) bokstav."),
    _p("§ 5-1 nytt andre ledd skal lyde:"), _ledd("Nytt andre ledd."),
    _p("§ 13-4 første ledd bokstav e skal lyde:"), _ledd("e) ny."),
    _p("§ 13-4 første ledd bokstav f skal lyde:"), _ledd("f) ny."),
    _p("§ 14-16 fjerde ledd skal lyde:"), _ledd("Fjerde ledd ny."),
    _p("Ny § 14-26 skal lyde:"), _future("§14-26", "Periodisk kontroll", "Nemnda kontrollerer."),
)  # fmt: skip


def _law(*clause: str, part_i: tuple[str, ...] = PART_I, extra: str = "") -> Document:
    head = _header(
        LAW, "2026-06-19, Kongen bestemmer", "2026-06-19 12:05", "Lov om endringer", (BV,)
    )
    body = _part("I", *part_i) + extra + _part("II", *(_p(s) for s in clause))
    return _doc(MEMBER, head, body)


def _timings(law: Document, names: dict[str, str] = NAMES) -> list[tuple[str, date | None]]:
    result = interpret(law)
    clauses = nesting(law, result).clauses
    decisions = Decisions(documents=(), short_titles=names)
    timings = resolve_timings(law, clauses, result.operations, decisions)
    timings = dated_units(law, (clauses, result.operations), decisions, timings)
    return [(timings[op.id].status, timings[op.id].effective) for op in result.operations]


STRAKS = ("dated", date(2026, 6, 19))
PENDING = ("pending", None)


def _of(law: Document, names: dict[str, str] = NAMES) -> list[tuple[str, date | None]]:
    """Timings in order: §1-2, §5-1 e, §5-1 new ledd, §13-4 e, §13-4 f, §14-16, §14-26."""
    return _timings(law, names)


def test_the_listed_units_are_dated_and_every_other_operation_keeps_the_default() -> None:
    assert _of(_law(DEFAULT, SPLIT, LISTED, TAIL)) == [
        STRAKS,  # § 1-2 fjerde ledd: § 1-2 is listed whole
        STRAKS,  # § 5-1 første ledd bokstav e: listed
        PENDING,  # § 5-1 nytt andre ledd: not listed
        STRAKS,  # § 13-4 bokstav e: § 13-4 is listed whole
        STRAKS,  # § 13-4 bokstav f
        STRAKS,  # § 14-16 fjerde ledd
        PENDING,  # Ny § 14-26: not listed, delegated
    ]


def test_without_the_reading_every_operation_was_unresolved() -> None:
    law = _law(DEFAULT, SPLIT, LISTED, TAIL)
    result = interpret(law)
    clauses = nesting(law, result).clauses
    timings = resolve_timings(law, clauses, result.operations, Decisions(documents=()))
    assert {t.reason for t in timings.values()} == {"commencement sentence outside the grammar"}


def test_a_name_no_amended_act_declares_reads_nothing() -> None:
    assert {s for s, _ in _of(_law(DEFAULT, LISTED, TAIL), names={})} == {"unresolved"}
    other = {BV: "barnelova"}
    assert {s for s, _ in _of(_law(DEFAULT, LISTED, TAIL), names=other)} == {"unresolved"}


def test_a_listed_unit_no_operation_reaches_reads_nothing() -> None:
    listed = LISTED.replace("§ 14-16", "§ 14-17")
    assert {s for s, _ in _of(_law(DEFAULT, listed, TAIL))} == {"unresolved"}


def test_a_listed_unit_no_operation_reaches_whole_reads_nothing() -> None:
    """§ 5-1 bokstav e listed, but the law rewrites § 5-1 første ledd whole: the listing and
    the law do not match, so nothing is dated from it (as a decision's units must be held)."""
    wider = tuple(
        _p("§ 5-1 første ledd skal lyde:")
        if n == _p("§ 5-1 første ledd bokstav e skal lyde:")
        else n
        for n in PART_I
    )
    assert {s for s, _ in _of(_law(DEFAULT, LISTED, TAIL, part_i=wider))} == {"unresolved"}


def test_an_operation_a_listed_unit_only_partly_reaches_stays_unresolved() -> None:
    """§ 13-4 første ledd bokstav e listed; the law also rewrites § 13-4 første ledd whole."""
    listed = LISTED.replace("§ 13-4", "§ 13-4 første ledd bokstav e")
    part_i = (*PART_I, _p("§ 13-4 første ledd skal lyde:"), _ledd("Heile første ledd."))
    found = _of(_law(DEFAULT, listed, TAIL, part_i=part_i))
    assert found[3] == STRAKS and found[4] == PENDING and found[-1][0] == "unresolved"


@pytest.mark.parametrize(
    "clause",
    [
        LISTED.replace("straks", "1. juli 2026"),
        LISTED.replace("trer i kraft straks", "trer i kraft fra den tiden Kongen bestemmer"),
    ],
)
def test_the_listed_units_take_the_date_the_sentence_states(clause: str) -> None:
    found = _of(_law(DEFAULT, clause, TAIL))
    expected = ("dated", date(2026, 7, 1)) if "juli" in clause else PENDING
    assert found[0] == expected and found[1] == expected and found[2] == PENDING


@pytest.mark.parametrize(
    "clause",
    [
        LISTED.replace("straks.", "straks, med unntak av § 13-4 bokstav f."),
        LISTED.replace("straks", "straks og 1. juli 2027"),
        LISTED.replace("Endringene i barnevernsloven", "Endringene i loven"),
    ],
)
def test_any_other_shape_stays_outside_the_grammar(clause: str) -> None:
    assert {s for s, _ in _of(_law(DEFAULT, clause, TAIL))} == {"unresolved"}


def test_another_failing_sentence_keeps_the_whole_law_unresolved() -> None:
    odd = "Endringene i barnevernsloven § 12-3 trer likevel i kraft 1. januar 2027."
    assert {s for s, _ in _of(_law(DEFAULT, LISTED, odd))} == {"unresolved"}


# --- through the replay --------------------------------------------------------------------


def _replayed(at: date) -> ReplayState:

    four = ("§1-2", "Første. Andre."), ("§5-1", "Anna.")
    base = _act(BV, "lti/2021/nl-20210618-097.xml", *four, in_force="2021-07-01")
    nodes = (
        _p(OWN), _p("§ 1-2 andre punktum skal lyde:"), _ledd("Nytt andre."),
        _p("Ny § 14-26 skal lyde:"), _future("§14-26", "Kontroll", "Nemnda kontrollerer."),
    )  # fmt: skip
    listed = "Endringene i barnevernsloven § 1-2 trer i kraft straks."
    law = _law(DEFAULT, listed, TAIL, part_i=nodes)
    evidence = Evidence(
        act=BV, archives=(), baseline=base, amenders=(law,), decisions=(),
        titles=(ShortTitle(act=BV, name="barnevernsloven"),),
    )  # fmt: skip
    return run.state_at(evidence, run.events_for(evidence), at)


def test_through_the_replay_the_listed_unit_applies_and_the_new_section_is_pending() -> None:
    state = _replayed(date(2026, 11, 6))
    assert state.act_level_problems == ()
    assert [op.split("#")[1] for op in state.applied] == ["0:I:1.0"]
    assert [op.split("#")[1] for op in state.pending] == ["0:I:3.0"]
    section = next(p for p in state.provisions if p.key == "§1-2")
    assert (
        section.problems == ()
        and " ".join(ledd.text for ledd in section.ledd) == "Første. Nytt andre."
    )


def test_before_its_day_the_listed_unit_is_future() -> None:
    state = _replayed(date(2026, 6, 18))
    assert state.act_level_problems == ()
    assert [op.split("#")[1] for op in state.future] == ["0:I:1.0"]


# --- review of 6b19c470: each a case that dated an operation the source does not date -------

WHOLE = "Endringene i barnevernsloven § 1-2 trer i kraft straks."


def test_two_listings_reaching_one_operation_leave_it_unresolved_in_either_order() -> None:
    later = "Endringene i barnevernsloven § 1-2 fjerde ledd trer i kraft 1. juli 2027."
    for clause in ((DEFAULT, WHOLE, later, TAIL), (DEFAULT, later, WHOLE, TAIL)):
        assert _of(_law(*clause))[0][0] == "unresolved"


def test_an_operation_of_no_act_keeps_the_whole_law_unread() -> None:
    loose = _part("III", _p("§ 1-2 femte ledd skal lyde:"), _ledd("Femte."))
    found = _of(_law("Loven trer i kraft 1. januar 2027.", WHOLE, extra=loose))
    assert {s for s, _ in found} == {"unresolved"}


def test_an_amended_act_with_no_known_title_keeps_the_whole_law_unread() -> None:
    other = _part(
        "III", _p("I lov 17. juni 2005 nr. 62 om arbeidsmiljø gjøres følgende endringer:"),
        _p("§ 1-1 skal lyde:"), _ledd("Ny."),
    )  # fmt: skip
    assert {s for s, _ in _of(_law(DEFAULT, LISTED, extra=other))} == {"unresolved"}


@pytest.mark.parametrize(
    "instruction",
    [
        "I § 1-2 skal «barn» erstattes med «born».",
        "I hele loven skal «barneverntjenesten» erstattes med «barnevernstjenesten».",
        "Kapittel 15 oppheves.",
    ],
)
def test_an_unread_or_sectionless_operation_of_the_act_is_never_dated_by_a_listing(
    instruction: str,
) -> None:
    part_i = (_p(OWN), _p(instruction), *PART_I[1:])
    found = _of(_law(DEFAULT, WHOLE, part_i=part_i))
    assert found[0][0] == "unresolved"  # it may fall under § 1-2 or not: no source says


def test_another_clause_failure_keeps_the_whole_law_unread_in_either_order() -> None:
    second = "Loven trer i kraft 1. januar 2027."
    for clause in ((DEFAULT, second, LISTED), (LISTED, DEFAULT, second)):
        assert {s for s, _ in _of(_law(*clause))} == {"unresolved"}


def test_overlapping_listings_with_the_same_timing_date_the_operation() -> None:
    narrower = "Endringene i barnevernsloven § 1-2 fjerde ledd trer i kraft straks."
    for clause in ((DEFAULT, WHOLE, narrower), (DEFAULT, narrower, WHOLE)):
        found = _of(_law(*clause))
        assert found[0] == STRAKS
        assert all(timing == PENDING for timing in found[1:])


def test_listing_and_decision_with_different_dates_leave_the_listed_operation_unresolved() -> None:
    from tests.unit.test_legaltime_baseline import _decision  # noqa: PLC0415

    law = _law(DEFAULT, WHOLE)
    decision = _decision(
        "forskrift/2026-07-01-1",
        "Ikraftsetting av lov 19. juni 2026 nr. 35 om endringer",
        "2026-07-01",
        "Loven trer i kraft 1. juli 2026.",
        "2026-07-01 12:00",
    )
    reading = interpret(law)
    clauses = nesting(law, reading).clauses
    decisions = Decisions(documents=(decision,), short_titles=NAMES)
    original = resolve_timings(law, clauses, reading.operations, decisions)
    timings = dated_units(law, (clauses, reading.operations), decisions, original)
    listed, *others = (timings[op.id] for op in reading.operations)
    assert (listed.status, listed.reason) == (
        "unresolved",
        "the clause and a decision date this operation differently",
    )
    assert all((t.status, t.effective) == ("dated", date(2026, 7, 1)) for t in others)
