"""#1116: a temporary amending law's sunset sentence is read, and owed from the day it names.

``SUNSET`` is verbatim from lov/2022-06-10-35 XI (pinned archive member
``lti/2022/nl-20220610-035.xml``), as is its commencement clause; the payload text is synthetic.
The sentence dates no commencement, so it must not make the law's commencement unreadable; from
its day on, the wording its parts announced is proven no longer.
"""

from datetime import date

import pytest

from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.commencement import Decisions, Event, baseline_timing, resolve_timings
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.lapsed import lapse
from lovspor.legaltime.replay import ReplayState, replay
from lovspor.legaltime.run import _event_record, build_report, events_for, state_at
from lovspor.legaltime.sunset import commencing, lapses, sunset
from tests.unit.test_legaltime_baseline import ACT, _act, _decision

LAW = "lov/2022-06-10-35"
TITLE = "Ikraftsetting av lov 10. juni 2022 nr. 35 om midlertidige endringer i lovverket"
BODY = "Loven trer i kraft 15. juni 2022."
CLAUSE = (
    "Loven gjelder fra den tiden Kongen bestemmer. "
    "Kongen kan sette i kraft de enkelte bestemmelsene til ulik tid."
)
SUNSET = "Del I til X i loven oppheves 1. juli 2023."
END = date(2023, 7, 1)
BEFORE, LAST_DAY = date(2023, 1, 1), date(2023, 6, 30)
INTRO = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"
PART_X = (
    f'<article class="defaultP">{INTRO}</article>'
    '<article class="defaultP">Ny § 2-7 skal lyde:</article>'
    '<article class="futureLegalArticle" data-name="§2-7"><h3 class="futureLegalArticleHeader">'
    '<span class="futureLegalArticleValue">§ 2-7</span>. Midlertidig</h3>'
    '<article class="legalP">Syntetisk.</article></article>'
    '<article class="defaultP">§ 15-7 tredje ledd skal lyde:</article>'
    '<article class="legalP">Syntetisk tre.</article>'
)
LABELS = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX")


def _section(label: str, body: str) -> str:
    return f'<section class="section"><h2>{label}</h2>{body}</section>'


def _law(last: str = SUNSET, labels: tuple[str, ...] = LABELS) -> Document:
    clause = f'<article class="legalP">{CLAUSE}</article><article class="legalP">{last}</article>'
    body = "".join(_section(label, "") for label in labels)
    xml = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd>'
        '<dd class="dateInForce">Kongen bestemmer</dd>'
        '<dd class="dateOfPublication">2022-06-10 14:50</dd>'
        '<dd class="title">Lov om midlertidige endringer i lovverket</dd>'
        f'<dd class="changesToDocuments"><ul><li>{ACT}</li></ul></dd></dl></header><main>'
        f"{body}{_section('X', PART_X)}{_section('XI', clause)}</main></body></html>"
    )
    return parse_document(xml.encode(), "lti/2022/nl-20220610-035.xml")


def _events(law: Document) -> list[Event]:
    reading = interpret(law)
    decision = _decision("forskrift/2022-06-10-994", TITLE, "2022-06-15", BODY, "2022-06-10 14:50")
    decisions = Decisions(documents=(decision,))
    timings = resolve_timings(law, reading.clauses, reading.operations, decisions)
    ends = lapses(law, reading.clauses, reading.operations)
    return [
        Event(
            sequence=i, law=LAW, member=law.member, operation=op, timing=timings[op.id],
            published_at=law.header.published_at, lapses=ends.get(op.id),
        )
        for i, op in enumerate(reading.operations)
    ]  # fmt: skip


def _state(at: date, law: Document | None = None) -> ReplayState:
    events = _events(law or _law())
    base = _act(date_in_force="2022-01-01")
    return lapse(replay(base, baseline_timing(base, ()), events, at), events)


def _status(state: ReplayState) -> dict[str, str]:
    return {p.key: p.status for p in state.provisions}


def test_the_sunset_leaves_the_commencement_readable() -> None:
    events = _events(_law())
    assert [e.operation.address.section for e in events] == ["§2-7", "§15-7"]
    assert {(e.timing.status, e.timing.effective) for e in events} == {("dated", date(2022, 6, 15))}
    assert {e.lapses for e in events} == {END}
    assert {_event_record(e)["lapses"] for e in events} == {"2023-07-01"}


@pytest.mark.parametrize("at", [BEFORE, LAST_DAY])
def test_before_its_day_the_temporary_wording_is_the_act_s(at: date) -> None:
    state = _state(at)
    assert _status(state) == {"§2-1": "replayed", "§2-7": "replayed", "§15-7": "replayed"}
    assert state.act_level_problems == ()


def test_from_its_day_every_section_it_touched_is_unresolved_and_no_other() -> None:
    state = _state(END)
    assert _status(state) == {"§2-1": "replayed", "§2-7": "unresolved", "§15-7": "unresolved"}
    assert state.act_level_problems == ()
    (problem,) = next(p.problems for p in state.provisions if p.key == "§2-7")
    assert problem.endswith("lapsed on 2023-07-01, the text after it is not read")


def test_a_section_the_state_does_not_hold_is_the_act_s_problem() -> None:
    events = [e for e in _events(_law()) if e.operation.address.section == "§2-7"]
    base = _act(date_in_force="2022-01-01")
    bare = replay(base, baseline_timing(base, ()), [], END)
    (problem,) = lapse(bare, events).act_level_problems
    assert "lapsed on 2023-07-01" in problem


def test_an_operation_of_another_part_does_not_lapse() -> None:
    law = _law("Del I til IX i loven oppheves 1. juli 2023.")
    assert {e.lapses for e in _events(law)} == {None}
    assert set(_status(_state(END, law)).values()) == {"replayed"}


def test_two_sunsets_of_one_part_owe_from_the_earlier_day() -> None:
    law = _law()
    clauses = ("Del X i loven oppheves 1. juli 2024.", SUNSET)
    assert set(lapses(law, clauses, interpret(law).operations).values()) == {END}
    assert set(lapses(law, clauses[::-1], interpret(law).operations).values()) == {END}


@pytest.mark.parametrize(
    "sentence",
    [
        "Del I til X i loven oppheves 1. juli 2023, med unntak av del V.",
        "Del I til X i loven oppheves 31. juni 2023.",
        "Del I til X i loven oppheves når Kongen bestemmer.",
        "Loven oppheves når Kongen bestemmer.",
        "Del I til XII i loven oppheves 1. juli 2023.",
        "Del I til XIII i loven oppheves 1. juli 2023.",
        "Del I og XII i loven oppheves 1. juli 2023.",
    ],
)
def test_a_sunset_not_read_whole_leaves_the_law_unresolved(sentence: str) -> None:
    law = _law(sentence)
    assert sunset(law, sentence) == {}
    assert commencing(law, [sentence]) == [sentence]
    assert {e.timing.status for e in _events(law)} == {"unresolved"}


@pytest.mark.parametrize(
    ("sentence", "parts"),
    [
        ("Del II til IV i loven oppheves 1. juli 2023.", {"II", "III", "IV"}),
        ("(2) Del I, II og X i lova her blir oppheva 1. juli 2023.", {"I", "II", "X"}),
        ("Del X i loven oppheves 1. juli 2023.", {"X"}),
    ],
)
def test_the_parts_a_sunset_names(sentence: str, parts: set[str]) -> None:
    assert sunset(_law(), sentence) == dict.fromkeys(parts, END)


def test_report_and_state_at_owe_lapsed_provisions_on_the_sunset_day() -> None:
    decision = _decision("forskrift/2022-06-10-994", TITLE, "2022-06-15", BODY, "2022-06-10 14:50")
    evidence = Evidence(
        act=ACT,
        archives=(),
        baseline=_act(date_in_force="2022-01-01"),
        amenders=(_law(),),
        decisions=(decision,),
    )
    events = events_for(evidence)
    assert {event.lapses for event in events} == {END}
    assert _status(state_at(evidence, events, LAST_DAY))["§2-7"] == "replayed"
    assert _status(state_at(evidence, events, END))["§2-7"] == "unresolved"

    report = build_report(evidence, [END, LAST_DAY], None, [])
    assert {event["lapses"] for event in report["events"]} == {"2023-07-01"}
    assert [state["at"] for state in report["states"]] == ["2023-06-30", "2023-07-01"]
    statuses = [
        {provision["key"]: provision["status"] for provision in state["provisions"]}
        for state in report["states"]
    ]
    assert [status["§2-7"] for status in statuses] == ["replayed", "unresolved"]


def test_lapsed_substitution_owes_each_target_and_missing_target_to_the_act() -> None:
    event = _events(_law())[0]
    operation = event.operation.model_copy(
        update={"kind": "substitute_term", "locations": "§ 2-1, § 15-7 og § 99"}
    )
    event = event.model_copy(update={"operation": operation})
    base = _act(date_in_force="2022-01-01")
    bare = replay(base, baseline_timing(base, ()), [], END)
    result = lapse(bare, [event])

    assert _status(result) == {"§2-1": "unresolved", "§15-7": "unresolved"}
    assert len(result.act_level_problems) == 1
    assert operation.id in result.act_level_problems[0]
    assert all(operation.id in p.problems[-1] for p in result.provisions)
